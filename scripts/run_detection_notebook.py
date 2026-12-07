"""Execute the detection notebook and store its figures beside a completed run."""

import argparse
import asyncio
import os
import sys
from pathlib import Path

import nbformat
from nbclient import NotebookClient


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="Run directory containing metrics.json")
    args = parser.parse_args()
    run = args.run.resolve()
    if not (run / "metrics.json").is_file():
        parser.error("Use a completed directory under reports/detection.")
    os.environ["MONSOON_DETECTION_RUN"] = str(run)
    root = Path(__file__).resolve().parents[1]
    source = root / "notebooks/monsoon_detection.ipynb"
    notebook = nbformat.read(source, as_version=4)
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    NotebookClient(notebook, timeout=120, kernel_name="python3").execute(cwd=str(root))
    output = run / "monsoon_detection.executed.ipynb"
    nbformat.write(notebook, output)
    print(f"Executed notebook: {output}")


if __name__ == "__main__":
    main()
