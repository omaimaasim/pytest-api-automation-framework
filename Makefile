# Short commands for daily use. Override ENV / MARKERS / WORKERS on the command line,
# e.g.  make test ENV=local MARKERS="smoke and fake_api" WORKERS=4
ENV ?= local
WORKERS ?= auto
MARKERS ?=
PYTEST = uv run pytest
MARK_ARG = $(if $(MARKERS),-m "$(MARKERS)",)

.PHONY: install lint format typecheck unit test smoke regression report serve-report docker-test clean

install:            ## install all dependencies (pinned by uv.lock) and git hooks
	uv sync --frozen
	uv run pre-commit install

lint:               ## ruff lint + format check
	uv run ruff check .
	uv run ruff format --check .

format:             ## auto-fix lint and formatting
	uv run ruff check --fix .
	uv run ruff format .

typecheck:          ## mypy strict
	uv run mypy

unit:               ## framework self-tests only (no network)
	$(PYTEST) -m unit -n $(WORKERS)

test:               ## run tests (optionally filtered by MARKERS) with coverage
	ENV=$(ENV) $(PYTEST) $(MARK_ARG) -n $(WORKERS) --cov --cov-report=term --cov-report=xml

smoke:              ## smoke suite
	ENV=$(ENV) $(PYTEST) -m "smoke and not quarantine" -n $(WORKERS)

regression:         ## full regression (quarantined tests excluded)
	ENV=$(ENV) $(PYTEST) -m "not quarantine" -n $(WORKERS) --cov --cov-report=term --cov-fail-under=90

report:             ## build the Allure HTML report from the last run
	allure generate reports/allure-results -o reports/allure-report --clean

serve-report:       ## open the Allure report in a browser
	allure serve reports/allure-results

docker-test:        ## run the suite inside Docker, same as CI
	docker compose -f docker/docker-compose.yml run --rm tests

clean:
	rm -rf reports .pytest_cache .mypy_cache .ruff_cache .coverage coverage.xml htmlcov
