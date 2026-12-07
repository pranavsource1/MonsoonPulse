"""Multi-horizon PyTorch LSTM trained with pinball and exceedance losses."""

from dataclasses import dataclass

import numpy as np
import torch
from torch import Tensor, nn
from torch.nn.functional import binary_cross_entropy_with_logits

from monsoon.prediction.baselines import Prediction
from monsoon.prediction.config import HEAVY_MM, LEADS, QUANTILES, LSTMSettings
from monsoon.prediction.data import Samples


class RainfallLSTM(nn.Module):
    def __init__(self, inputs: int, hidden: int) -> None:
        super().__init__()
        self.recurrent = nn.LSTM(inputs, hidden, batch_first=True)
        self.output = nn.Linear(hidden, len(LEADS) * 4)

    def forward(self, x: Tensor) -> tuple[Tensor, Tensor]:
        _, (hidden, _) = self.recurrent(x)
        values = self.output(hidden[-1]).reshape(-1, len(LEADS), 4)
        return torch.sort(values[..., :3], dim=-1).values, values[..., 3]


def pinball_loss(prediction: Tensor, actual: Tensor) -> Tensor:
    tau = torch.as_tensor(QUANTILES, dtype=prediction.dtype, device=prediction.device)
    error = actual[..., None] - prediction
    return torch.maximum(tau * error, (tau - 1) * error).mean()


@dataclass
class Recurrent:
    network: RainfallLSTM
    batch_size: int

    @classmethod
    def fit(cls, samples: Samples, cfg: LSTMSettings, seed: int, threads: int) -> "Recurrent":
        torch.manual_seed(seed)
        torch.set_num_threads(threads)
        torch.use_deterministic_algorithms(True)
        rng = np.random.default_rng(seed)
        model = RainfallLSTM(samples.features.shape[-1], cfg.hidden)
        optimizer = torch.optim.Adam(model.parameters(), lr=cfg.learning_rate)
        amounts = torch.from_numpy(np.log1p(samples.actual))
        events = torch.from_numpy((samples.actual >= HEAVY_MM).astype(np.float32))
        for _ in range(cfg.epochs):
            order = rng.permutation(len(samples.rows))
            for start in range(0, len(order), cfg.batch_size):
                batch = order[start : start + cfg.batch_size]
                x = torch.from_numpy(samples.sequences(batch))
                optimizer.zero_grad(set_to_none=True)
                quantiles, logits = model(x)
                loss = pinball_loss(quantiles, amounts[batch])
                loss += 0.3 * binary_cross_entropy_with_logits(logits, events[batch])
                loss.backward()
                optimizer.step()
        model.eval()
        return cls(model, cfg.batch_size)

    def predict(self, samples: Samples) -> Prediction:
        intervals, probabilities = [], []
        with torch.inference_mode():
            for start in range(0, len(samples.rows), self.batch_size):
                batch = np.arange(start, min(start + self.batch_size, len(samples.rows)))
                quantiles, logits = self.network(torch.from_numpy(samples.sequences(batch)))
                intervals.append(torch.expm1(quantiles.clamp_min(0)).numpy())
                probabilities.append(torch.sigmoid(logits).numpy())
        return Prediction.from_quantiles(np.concatenate(intervals), np.concatenate(probabilities))
