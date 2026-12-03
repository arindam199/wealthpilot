.PHONY: setup build-ui test run serve clean

PYTHON ?= python3

setup:
	$(PYTHON) -m venv .venv
	.venv/bin/pip install --no-cache-dir -r requirements.txt
	cd dashboard && npm ci && npm run build

build-ui:
	cd dashboard && npm run build

test:
	pytest -v

run:
	pytest -q
	$(PYTHON) -m src.main simulate --days 504

serve:
	uvicorn src.main:app --host 127.0.0.1 --port 8000

clean:
	rm -rf wealthpilot.db* output .pytest_cache .hypothesis
