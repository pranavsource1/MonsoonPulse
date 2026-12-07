PYTHON ?= python
ifeq ($(OS),Windows_NT)
VENV_PYTHON = .venv/Scripts/python.exe
else
VENV_PYTHON = .venv/bin/python
endif
ARGS ?=

.PHONY: setup data features detect train evaluate kb serve demo lint test
setup:
	$(PYTHON) -m venv .venv
	$(VENV_PYTHON) -m pip install -r requirements.txt
	$(VENV_PYTHON) -m pip install --no-build-isolation --no-deps -e .

data:
	$(VENV_PYTHON) -m monsoon data --download $(ARGS)

features:
	$(VENV_PYTHON) -m monsoon features $(ARGS)

detect:
	$(VENV_PYTHON) -m monsoon detect $(ARGS)

train:
	$(VENV_PYTHON) -m monsoon train $(ARGS)

evaluate:
	$(VENV_PYTHON) -m monsoon evaluate $(ARGS)

kb:
	$(VENV_PYTHON) -m monsoon kb build $(ARGS)

serve:
	$(VENV_PYTHON) -m monsoon serve $(ARGS)

demo:
	$(VENV_PYTHON) -m monsoon schedule --once --date 2021-08-01
	$(VENV_PYTHON) -m monsoon serve $(ARGS)

lint:
	$(VENV_PYTHON) -m ruff check .
	$(VENV_PYTHON) -m black --check src tests scripts
	$(VENV_PYTHON) -m mypy

test:
	$(VENV_PYTHON) -m pytest --cov=monsoon --cov-report=term-missing --cov-fail-under=80
