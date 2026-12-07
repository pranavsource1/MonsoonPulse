# Windows Local Verification Check

Verified on Windows (`D:\MInor Project`) using Python 3.12.16 (`.venv\Scripts\python.exe`) and Node.js (`frontend/`).

## Backend Tests (`pytest`)
- `tests/test_evaluation.py` + `tests/test_detection.py`: **10 passed** (`10.35s`)
- `tests/test_data.py` + `tests/test_prediction.py` + `tests/test_advisory.py`: **30 passed, 1 skipped** (`test_pinned_local_encoder_and_faiss`, `11.21s`)
- `tests/test_agents.py`: **14 passed** (`8.97s`)
- `tests/test_api.py`: **10 passed** (`9.32s`)
- **Total:** **64 passed, 1 skipped** across all 7 test modules.

## Static Analysis & Formatting
- `.venv\Scripts\python.exe -m ruff check .`: **All checks passed!**
- `.venv\Scripts\python.exe -m black --check --workers 1 src tests scripts`: **70 files would be left unchanged.**
- `.venv\Scripts\python.exe -m mypy`: **Success: no issues found in 59 source files**

## Frontend (`frontend/`)
- `npm.cmd test` (Vitest): **2 test files passed (8 tests)** (`5.63s`)
- `npm.cmd run build` (`tsc --noEmit && vite build`): **built cleanly** (`6.15s`)

## CLI & Container Notes
- `.venv\Scripts\python.exe -m monsoon --help`: exited `0`, lists all subcommands (`data`, `features`, `detect`, `train`, `evaluate`, `forecast`, `kb`, `advisory`, `agent`, `audit`, `schedule`, `graph`, `serve`).
- `docker compose config --quiet`: not executed on this host because `docker` is not installed in PATH.
