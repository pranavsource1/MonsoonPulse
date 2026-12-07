"""Regression checks for claim counting and artifact-based reporting."""

from datetime import date

from monsoon.data.pipeline import write_json
from monsoon.detection.rules import Phase
from monsoon.evaluation.ablation import SINGLE, Measure, aggregate, text_consistent
from monsoon.evaluation.reporting import publish_research
from monsoon.rag.contracts import Fact
from monsoon.rag.guards import numbers_grounded, numeric_claim_checks


def test_claim_counts_preserve_valid_units_and_missing_denominators():
    issue = date(2024, 7, 28)
    facts = [
        Fact(
            name="median",
            value=5.4,
            unit="mm",
            source_tool="rainfall_forecast",
            tool_call_id="fixture",
        )
    ]
    text = "On 2024-07-28, 5.4–99 mm, and three extra items."
    claims = numeric_claim_checks(text, facts, [issue])
    assert claims == [True, True, False, False]
    assert not numbers_grounded(text, facts, [issue])
    row = Measure(
        case_id="case",
        variant=SINGLE,
        outcome="RESPONSE",
        latency_ms=2000,
        numeric_supported=sum(claims),
        numeric_claims=len(claims),
        consistent=False,
    )
    report = aggregate("fixture", [], [row], baseline=True, reviewer=None)
    assert report.rows[2].numeric_faithfulness == 0.5
    assert report.rows[2].citation_validity is None
    assert report.rows[2].actionability is None
    assert report.rows[2].internal_consistency == 0.0
    assert report.rows[0].latency_ms is None


def test_free_text_distinguishes_rainfall_amount_from_heavy_rain_probability():
    assert not text_consistent("Heavy-rain risk: 1.5-2.5 mm.", False, False, Phase.NORMAL)
    assert text_consistent(
        "Heavy-rain risk: 0.7%. Median rainfall: 5.4 mm.", False, False, Phase.NORMAL
    )
    assert not text_consistent("The monsoon phase was break.", False, False, Phase.NORMAL)


def test_research_bundle_uses_frozen_metrics_and_publishes_figures(tmp_path):
    for folder in ("data", "phase", "prediction"):
        (tmp_path / folder).mkdir()
    data, phase, prediction = (tmp_path / name for name in ("data", "phase", "prediction"))
    write_json(data / "manifest.json", {"fixture": True})
    test_row = {
        "region": "kerala",
        "model": "lstm",
        "lead": 1,
        "mae": 2.34,
        "rmse": 4.56,
        "r2": 0.25,
        "coverage_80": 0.77,
        "skill_vs_climatology": 0.1,
        "skill_vs_persistence": 0.2,
        "heavy_pod": 0.3,
        "heavy_far": 0.4,
        "heavy_csi": 0.2,
    }
    write_json(
        prediction / "metrics.json",
        {
            "run_id": "fixture",
            "test_years": [2020, 2021],
            "score_months": [6],
            "candidates": ["climatology", "persistence", "rf", "xgb", "lstm"],
            "test_metrics": [test_row],
            "selected_test_metrics": [test_row],
        },
    )
    write_json(
        phase / "metrics.json",
        {
            "regions": {
                "kerala": {
                    "phase_labels": ["normal"],
                    "hybrid": {"confusion_matrix": [[12]]},
                    "source_for_phase_metrics": "fixture",
                    "test_onset_matches_available": 1,
                    "test_onset_reference_years": 1,
                    "test_onset_mae_days": 2,
                }
            }
        },
    )
    (phase / "onset_comparison.csv").write_text(
        "region,year,split,error_days\nkerala,2020,test,-2\n", encoding="utf-8"
    )
    out = tmp_path / "research"
    publish_research(
        data, phase, prediction, out, None, tmp_path / "ablation.md", tmp_path / "api.json"
    )
    text = (out / "results.md").read_text(encoding="utf-8")
    assert "| Kerala | 1 | LSTM | 2.340 | 4.560 | 0.250 | 77.0% | 0.300 |" in text
    assert "phase_confusion.svg" in text
    assert (out / "kerala_onset_timing.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
