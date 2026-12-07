"""Publish the research figures and results from the completed evaluation artifacts."""

import csv
from os.path import relpath
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.figure import Figure

from monsoon.evaluation.ablation import Comparison, display
from monsoon.prediction.data import read_manifest

PALETTE = ("#136f59", "#995323", "#555f94", "#727e61", "#2f7291")
LINE_STYLES = ("-", "--", "-.", ":", "-")
MODEL_NAMES = {
    "climatology": "Climatology",
    "persistence": "Persistence",
    "rf": "Random forest",
    "xgb": "XGBoost",
    "lstm": "LSTM",
}


def plot_files(figure: Figure, output: Path, stem: str) -> None:
    for suffix in ("png", "svg"):
        figure.savefig(output / f"{stem}.{suffix}", dpi=250, facecolor="white")
    plt.close(figure)


def rainfall_figures(report: dict[str, Any], output: Path) -> None:
    selected = report["selected_test_metrics"]
    regions = sorted({row["region"] for row in selected})
    all_rows = report["test_metrics"]
    figure, panels = plt.subplots(
        1, len(regions), figsize=(4.6 * len(regions), 4.0), squeeze=False, layout="constrained"
    )
    for axis, region in zip(panels[0], regions, strict=True):
        for model, color, style in zip(report["candidates"], PALETTE, LINE_STYLES, strict=True):
            rows = sorted(
                (row for row in all_rows if row["region"] == region and row["model"] == model),
                key=lambda row: row["lead"],
            )
            axis.plot(
                [row["lead"] for row in rows],
                [row["mae"] for row in rows],
                color=color,
                linestyle=style,
                marker="o",
                markersize=3,
                label=MODEL_NAMES[model],
            )
        axis.set(
            title=region.replace("-", " ").title(),
            xlabel="Forecast lead (days)",
            ylabel="Mean absolute error (mm/day)",
            xticks=range(1, 8),
        )
        axis.grid(axis="y", alpha=0.2)
    panels[0, -1].legend(frameon=False, fontsize=8)
    figure.suptitle("Held-out rainfall error by model")
    plot_files(figure, output, "rainfall_model_comparison")

    figure, panels = plt.subplots(
        3, len(regions), figsize=(4.6 * len(regions), 8.1), squeeze=False, layout="constrained"
    )
    for (skill, coverage, alerts), region in zip(panels.T, regions, strict=True):
        rows = sorted((row for row in selected if row["region"] == region), key=lambda r: r["lead"])
        days = [row["lead"] for row in rows]
        skill.set(title=region.replace("-", " ").title(), ylabel="MAE skill (%)")
        skill.axhline(0, color="0.6", linewidth=0.8)
        skill_specs = (
            ("skill_vs_climatology", "vs climatology"),
            ("skill_vs_persistence", "vs persistence"),
        )
        for (field, name), color, style in zip(
            skill_specs, PALETTE[:2], LINE_STYLES[:2], strict=True
        ):
            values = [100 * row[field] if row[field] is not None else np.nan for row in rows]
            skill.plot(days, values, marker="o", color=color, linestyle=style, label=name)
        coverage.set(ylabel="Interval coverage (%)", ylim=(0, 103))
        coverage.axhline(80, color="0.5", linestyle="--", label="Nominal 80%")
        coverage.plot(
            days, [100 * row["coverage_80"] for row in rows], marker="o", color=PALETTE[0]
        )
        alerts.set(xlabel="Forecast lead (days)", ylabel="Heavy-rain score (%)", ylim=(0, 103))
        for field, name, color, style in zip(
            ("heavy_pod", "heavy_far", "heavy_csi"),
            ("POD", "FAR", "CSI"),
            PALETTE[:3],
            LINE_STYLES[:3],
            strict=True,
        ):
            values = [100 * row[field] if row[field] is not None else np.nan for row in rows]
            alerts.plot(days, values, marker="o", color=color, linestyle=style, label=name)
        for axis in (skill, coverage, alerts):
            axis.set_xticks(days)
            axis.grid(axis="y", alpha=0.2)
            axis.legend(frameon=False, fontsize=8)
    figure.suptitle("Validation-selected rainfall forecasts on held-out years")
    plot_files(figure, output, "rainfall_skill_coverage_alerts")


def phase_figure(report: dict[str, Any], output: Path) -> bool:
    regions = [(region, row) for region, row in report["regions"].items() if row["hybrid"]]
    if not regions:
        return False
    figure, axes = plt.subplots(
        1, len(regions), figsize=(4.5 * len(regions), 4.25), squeeze=False, layout="constrained"
    )
    for axis, (region, data) in zip(axes[0], regions, strict=True):
        matrix = np.asarray(data["hybrid"]["confusion_matrix"])
        largest = max(int(matrix.max()), 1)
        axis.imshow(matrix, cmap="Greens", vmin=0, vmax=largest, interpolation="nearest")
        names = [label.replace("_", " ").title() for label in data["phase_labels"]]
        axis.set_xticks(range(len(names)), labels=names, rotation=35, ha="right")
        axis.set_yticks(range(len(names)), labels=names)
        axis.set(
            title=region.replace("-", " ").title(),
            xlabel="Detected phase",
            ylabel="Reference phase",
        )
        for (row, column), value in np.ndenumerate(matrix):
            axis.text(
                column,
                row,
                str(value),
                ha="center",
                va="center",
                color="white" if value > largest / 2 else "#203c34",
                fontsize=8,
            )
    figure.suptitle("Hybrid detector confusion matrices (days)")
    plot_files(figure, output, "phase_confusion")
    return True


def onset_figure(path: Path, output: Path) -> bool:
    with path.open(encoding="utf-8-sig", newline="") as file:
        pairs = [
            (int(row["year"]), float(row["error_days"]))
            for row in csv.DictReader(file)
            if row["region"] == "kerala" and row["split"] == "test" and row["error_days"]
        ]
    if not pairs:
        return False
    years, errors = zip(*sorted(pairs), strict=True)
    figure, axis = plt.subplots(figsize=(6, 3.5), layout="constrained")
    axis.bar(
        list(years), list(errors), color=[PALETTE[int(item > 0)] for item in errors], width=0.55
    )
    axis.axhline(0, color="0.25", linewidth=0.9)
    axis.set(
        title="Kerala onset timing against official IMD dates",
        xlabel="Held-out year",
        ylabel="Detected minus IMD date (days)",
        xticks=list(years),
    )
    axis.grid(axis="y", alpha=0.2)
    plot_files(figure, output, "kerala_onset_timing")
    return True


def ablation_figure(report: Comparison, output: Path) -> None:
    rows = [row for row in report.rows if row.latency_ms is not None]
    if not rows:
        return
    figure, axis = plt.subplots(figsize=(6.8, 3.25), layout="constrained")
    names = [row.variant.replace("_", " ").capitalize() for row in rows]
    values = [row.latency_ms or 0.0 for row in rows]
    bars = axis.barh(names, values, color=PALETTE[: len(rows)])
    axis.bar_label(bars, fmt="%.0f", padding=4)
    axis.set(title="Historical-case ablation runtime", xlabel="Median wall-clock latency (ms)")
    axis.set_xlim(0, max(values) * 1.18)
    axis.invert_yaxis()
    plot_files(figure, output, "ablation_latency")


def relative_link(path: Path, output: Path) -> str:
    return Path(relpath(path.resolve(), output.resolve())).as_posix()


def results_text(
    rain: dict[str, Any],
    phases: dict[str, Any],
    data: Path,
    prediction_run: Path,
    phase_run: Path,
    output: Path,
    figures: list[tuple[str, str]],
    ablation: Comparison | None,
    ablation_file: Path,
    latency_file: Path,
) -> str:
    first, last = rain["test_years"]
    lines = [
        "# Pilot evaluation results",
        "",
        f"Forecast registry **{rain['run_id']}**. Held-out rainfall scores cover "
        f"**{first}–{last}** in calendar months {', '.join(map(str, rain['score_months']))}.",
        "",
        "| State | Lead (days) | Selection | MAE (mm/day) | RMSE (mm/day) | R² | "
        "80% interval coverage | Heavy-rain POD |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    selected = rain["selected_test_metrics"]
    for row in selected:
        if row["lead"] not in {1, 7}:
            continue
        pod = display(row["heavy_pod"], 3)
        lines.append(
            f"| {row['region'].title()} | {row['lead']} | {MODEL_NAMES[row['model']]} | "
            f"{row['mae']:.3f} | {row['rmse']:.3f} | {display(row['r2'], 3)} | "
            f"{row['coverage_80']:.1%} | {pod} |"
        )
    lines += [
        "",
        "POD is probability of detection among observed heavy-rain district-days. "
        "The full table includes false-alarm ratio, critical success index, Brier score, "
        "and year-specific MAE in JSON.",
        f"[Forecast metrics]({relative_link(prediction_run / 'metrics.md', output)}) · "
        f"[Metric JSON]({relative_link(prediction_run / 'metrics.json', output)}) · "
        f"[Data manifest]({relative_link(data / 'manifest.json', output)})",
        "",
        "## Phase detection",
        "",
        "| Scope | Daily reference | Onset pairs | Onset MAE (days) |",
        "| --- | --- | ---: | ---: |",
    ]
    for name, row in phases["regions"].items():
        lines.append(
            f"| {name.title()} | {row['source_for_phase_metrics']} | "
            f"{row['test_onset_matches_available']} of {row['test_onset_reference_years']} | "
            f"{display(row['test_onset_mae_days'])} |"
        )
    lines += [
        "",
        "Rule-derived labels share input and logic with the detector. Independently dated "
        "onset pairs provide a separate check on Kerala timing.",
        f"[Detection results]({relative_link(phase_run / 'metrics.md', output)}) · "
        f"[Onset comparison CSV]({relative_link(phase_run / 'onset_comparison.csv', output)})",
        "",
    ]
    if ablation:
        lines += [
            "## Advisory ablation",
            "",
            f"Compared the verified workflow, direct predictor and the tool-free language model "
            f"on {len(ablation.cases)} IMD-confirmed cases.",
            f"[Case-by-case results]({relative_link(ablation_file, output)})",
            "",
        ]
    if latency_file.is_file():
        latency = read_manifest(latency_file.parent, latency_file.name)
        dashboard = {
            name: row["p95_ms"]
            for name, row in latency["endpoints"].items()
            if name != "chat_first_token"
        }
        slowest = max(dashboard, key=lambda name: dashboard[name])
        first_token = latency["endpoints"]["chat_first_token"]["p95_ms"]
        benchmark = relative_link(latency_file.with_suffix(".md"), output)
        lines += [
            "## API latency",
            "",
            f"In the saved historical benchmark, {slowest} was the slowest dashboard endpoint "
            f"at {dashboard[slowest]:.1f} ms p95. Chat first-token p95 was {first_token:.1f} ms.",
            f"[Benchmark protocol and results]({benchmark})",
            "",
        ]
    lines += ["## Figures", ""]
    for stem, caption in figures:
        lines += [f"- {caption} [PNG]({stem}.png) · [SVG]({stem}.svg)"]
    return "\n".join([*lines, ""])


def publish_research(
    data_run: Path,
    phase_run: Path,
    prediction_run: Path,
    output: Path,
    ablation: Comparison | None,
    ablation_file: Path,
    latency_file: Path,
) -> None:
    plt.switch_backend("Agg")
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 9,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "svg.fonttype": "none",
        }
    )
    rain = read_manifest(prediction_run, "metrics.json")
    phases = read_manifest(phase_run, "metrics.json")
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as directory:
        stage = Path(directory)
        rainfall_figures(rain, stage)
        figures = [
            (
                "rainfall_model_comparison",
                "Held-out daily rainfall MAE by candidate model and lead.",
            ),
            (
                "rainfall_skill_coverage_alerts",
                "Skill versus baselines, empirical 80% interval "
                "coverage, and heavy-rain alert scores for the validation-selected models.",
            ),
        ]
        if phase_figure(phases, stage):
            figures.append(("phase_confusion", "Hybrid phase counts against the archived labels."))
        if onset_figure(phase_run / "onset_comparison.csv", stage):
            figures.append(("kerala_onset_timing", "Signed Kerala onset error against IMD dates."))
        if ablation and any(row.latency_ms is not None for row in ablation.rows):
            ablation_figure(ablation, stage)
            figures.append(("ablation_latency", "Median wall-clock latency on archived cases."))
        lines = results_text(
            rain,
            phases,
            data_run,
            prediction_run,
            phase_run,
            output,
            figures,
            ablation,
            ablation_file,
            latency_file,
        )
        for artifact in stage.iterdir():
            artifact.replace(output / artifact.name)
        report = stage / "results.md"
        report.write_text(lines, encoding="utf-8")
        report.replace(output / report.name)
