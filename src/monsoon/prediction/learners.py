"""Direct Random Forest and XGBoost models for seven daily lead times."""

from dataclasses import dataclass
from typing import Protocol

import numpy as np
from sklearn.ensemble import RandomForestRegressor
from xgboost import XGBClassifier, XGBRegressor

from monsoon.prediction.baselines import Prediction
from monsoon.prediction.config import HEAVY_MM, LEADS, QUANTILES, RFSettings, XGBSettings
from monsoon.prediction.data import Samples


class Learner(Protocol):
    def predict(self, samples: Samples) -> Prediction: ...


@dataclass
class Forest:
    estimator: RandomForestRegressor

    @classmethod
    def fit(cls, samples: Samples, cfg: RFSettings, seed: int, threads: int) -> "Forest":
        rain = samples.actual
        y = np.column_stack((np.log1p(rain), rain >= HEAVY_MM))
        model = RandomForestRegressor(
            n_estimators=cfg.trees,
            max_depth=cfg.max_depth,
            min_samples_leaf=cfg.min_leaf,
            max_features=0.70,
            max_samples=0.7,
            random_state=seed,
            n_jobs=threads,
        )
        model.fit(samples.features[samples.rows], y)
        return cls(model)

    def predict(self, samples: Samples) -> Prediction:
        intervals, probabilities = [], []
        horizon = len(LEADS)
        for start in range(0, len(samples.rows), 4096):
            x = samples.features[samples.rows[start : start + 4096]]
            draws = np.stack([tree.predict(x) for tree in self.estimator.estimators_])
            quantiles = np.quantile(draws[..., :horizon], QUANTILES, axis=0).transpose(1, 2, 0)
            intervals.append(np.expm1(quantiles))
            probabilities.append(draws[..., horizon:].mean(axis=0))
        return Prediction.from_quantiles(np.concatenate(intervals), np.concatenate(probabilities))


@dataclass
class Boosting:
    rainfall: list[XGBRegressor]
    events: list[XGBClassifier | float]

    @classmethod
    def fit(
        cls, samples: Samples, cfg: XGBSettings, seed: int, threads: int, *, events: bool
    ) -> "Boosting":
        rainfall: list[XGBRegressor] = []
        classifiers: list[XGBClassifier | float] = []
        common = {
            "tree_method": "hist",
            "max_bin": 96,
            "n_estimators": cfg.trees,
            "max_depth": cfg.max_depth,
            "learning_rate": cfg.learning_rate,
            "n_jobs": threads,
            "random_state": seed,
            "subsample": 0.85,
        }
        x = samples.features[samples.rows]
        for i in range(len(LEADS)):
            rain = samples.actual[:, i]
            model = XGBRegressor(objective="reg:quantileerror", quantile_alpha=QUANTILES, **common)
            model.fit(x, np.log1p(rain))
            rainfall.append(model)
            target = (rain >= HEAVY_MM).astype(int)
            if events and target.min() < target.max():
                classifier = XGBClassifier(objective="binary:logistic", **common)
                classifier.fit(x, target)
                classifiers.append(classifier)
            else:
                classifiers.append(float(target.mean()))
        return cls(rainfall, classifiers)

    def predict(self, samples: Samples) -> Prediction:
        x = samples.features[samples.rows]
        quantiles = np.expm1(np.stack([model.predict(x) for model in self.rainfall], axis=1))
        probabilities = np.column_stack(
            [
                np.full(len(x), model) if isinstance(model, float) else model.predict_proba(x)[:, 1]
                for model in self.events
            ]
        )
        return Prediction.from_quantiles(quantiles, probabilities)
