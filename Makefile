.PHONY: help install run test lint cli-build cli-test bicep

help:
	@echo "Targets:"
	@echo "  install    - Install API dependencies"
	@echo "  run        - Run the API on port 8000"
	@echo "  test       - Run the test suite"
	@echo "  lint       - Run ruff if available"
	@echo "  cli-build  - Build the Go CLI (bin/pmo)"
	@echo "  cli-test   - Run Go CLI tests"
	@echo "  bicep      - Compile the Bicep template (needs bicep CLI)"

install:
	python3 -m pip install -r requirements.txt

run:
	python3 -m uvicorn api.main:app --host 0.0.0.0 --port 8000

test:
	python3 -m pytest -q

lint:
	@if command -v ruff >/dev/null 2>&1; then ruff check api agents tests; else echo "ruff not installed"; fi

cli-build:
	cd cli/pmo && go build -o ../../bin/pmo .

cli-test:
	cd cli/pmo && go test ./...

bicep:
	bicep build infra/bicep/main.bicep --stdout > /dev/null
