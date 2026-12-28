PYTHON_VERSION := 3.12
DEFAULT_LOCAL_APP_ROOT := /Users/nithishkumarreddy/Documents/VeriCall
VERICALL_APP_ROOT ?= $(shell if [ -d "./service_a_orchestrator" ]; then pwd; elif [ -d "$(DEFAULT_LOCAL_APP_ROOT)/service_a_orchestrator" ]; then echo "$(DEFAULT_LOCAL_APP_ROOT)"; else pwd; fi)

UV := uv
UV_TOOL_DIR ?= /tmp/uv-tools
PYTEST_ENV := VERICALL_APP_ROOT="$(VERICALL_APP_ROOT)" ADK_EVAL_MODE=true VERICALL_USE_MEMORY_STORE=true VERICALL_SKIP_GCS_UPLOAD=true
RUFF_CMD := $(shell if command -v ruff >/dev/null 2>&1; then echo "ruff"; else echo "UV_TOOL_DIR=$(UV_TOOL_DIR) uvx ruff"; fi)
MYPY_CMD := $(shell if command -v mypy >/dev/null 2>&1; then echo "mypy"; else echo "UV_TOOL_DIR=$(UV_TOOL_DIR) uvx --with pydantic mypy"; fi)

.PHONY: \
	test-shared test-b test-a eval build-frontend verify-datasets seed-showcase test-all \
	check-fixtures lint format-check typecheck audit-rules \
	test-l0 test-l1 test-l2 test-l3 test-l4 test-l5 test-l6 test-l7 run-loop-round \
	coverage harness-self-check install-hooks apply-rulesets

# ---------------------------------------------------------------------------
# Preserved Monorepo Package Targets
# ---------------------------------------------------------------------------

test-shared:
	cd "$(VERICALL_APP_ROOT)/shared" && $(UV) run --python $(PYTHON_VERSION) pytest -v

test-b:
	cd "$(VERICALL_APP_ROOT)/service_b_verifier" && $(UV) run --python $(PYTHON_VERSION) pytest -v

test-a:
	cd "$(VERICALL_APP_ROOT)/service_a_orchestrator" && $(UV) run --python $(PYTHON_VERSION) pytest -v --ignore=tests/evals

eval:
	cd "$(VERICALL_APP_ROOT)/service_a_orchestrator" && ADK_EVAL_MODE=true $(UV) run --python $(PYTHON_VERSION) pytest -v tests/evals/

build-frontend:
	cd "$(VERICALL_APP_ROOT)/frontend" && npm run typecheck && npm run build

verify-datasets:
	$(UV) run --python $(PYTHON_VERSION) --with pypdf --with pydantic python datasets/build_datasets.py --verify

seed-showcase:
	cd "$(VERICALL_APP_ROOT)/service_a_orchestrator" && $(UV) run --python $(PYTHON_VERSION) python -m orchestrator.seed_showcase

test-all: test-shared verify-datasets test-b test-a eval build-frontend

# ---------------------------------------------------------------------------
# CLI Gatekeeper Quality, Fixture & L0-L6 Verification Targets
# ---------------------------------------------------------------------------

check-fixtures: verify-datasets
	$(UV) run --python $(PYTHON_VERSION) --with pypdf --with pydantic python datasets/generate_fixtures.py --check

lint:
	$(RUFF_CMD) check --config ruff.toml tests datasets
	python3 tests/tools/ast_precision_linter.py --root "$(VERICALL_APP_ROOT)"

format-check:
	$(RUFF_CMD) format --config ruff.toml --check tests datasets

typecheck:
	$(MYPY_CMD) --config-file .github/mypy-ci.ini tests datasets

audit-rules:
	python3 tests/tools/audit_design_and_rules.py --root "$(VERICALL_APP_ROOT)"

test-l0:
	$(PYTEST_ENV) $(UV) run --python $(PYTHON_VERSION) --with pytest --with pytest-asyncio --with pypdf --with pydantic --with opentelemetry-api --with opentelemetry-sdk pytest tests/level0_foundation -v

test-l1:
	$(PYTEST_ENV) $(UV) run --project "$(VERICALL_APP_ROOT)/service_b_verifier" --python $(PYTHON_VERSION) pytest tests/level1_verifier -m "not live_gcp" -v

test-l2:
	$(PYTEST_ENV) $(UV) run --project "$(VERICALL_APP_ROOT)/service_a_orchestrator" --python $(PYTHON_VERSION) pytest tests/level2_datasets_and_security -m "not live_gcp" -v

test-l3:
	$(PYTEST_ENV) $(UV) run --project "$(VERICALL_APP_ROOT)/service_a_orchestrator" --python $(PYTHON_VERSION) pytest tests/level3_adk_evals -m "not live_gcp" -v

test-l4:
	$(PYTEST_ENV) $(UV) run --project "$(VERICALL_APP_ROOT)/service_a_orchestrator" --python $(PYTHON_VERSION) pytest tests/level4_streaming_and_live -m "not live_gcp" -v

test-l5: audit-rules
	$(PYTEST_ENV) $(UV) run --project "$(VERICALL_APP_ROOT)/service_a_orchestrator" --python $(PYTHON_VERSION) --with playwright pytest tests/e2e_ui -v

test-l6:
	$(PYTEST_ENV) $(UV) run --project "$(VERICALL_APP_ROOT)/service_a_orchestrator" --python $(PYTHON_VERSION) pytest tests/level6_gcp_perimeter -v

test-l7:
	$(PYTEST_ENV) $(UV) run --project "$(VERICALL_APP_ROOT)/service_a_orchestrator" --python $(PYTHON_VERSION) pytest tests/level7_resilience -m "not live_gcp and not e2e_ui" -v

ROUND ?= 1
TARGET_URL ?= https://gemini-sprints26hyd-1328.web.app

run-loop-round:
	$(UV) run --project "$(VERICALL_APP_ROOT)/service_a_orchestrator" --python $(PYTHON_VERSION) --with playwright python tests/level7_resilience/run_verification_round.py --url "$(TARGET_URL)" --round $(ROUND)

coverage:
	$(PYTEST_ENV) $(UV) run --project "$(VERICALL_APP_ROOT)/service_a_orchestrator" --python $(PYTHON_VERSION) --with pytest-cov pytest shared/tests tests/ -m "not live_gcp and not e2e_ui" --cov=vericall_shared --cov-report=term-missing --cov-fail-under=85 -v

harness-self-check:
	$(RUFF_CMD) check --config ruff.toml tests datasets
	$(RUFF_CMD) format --config ruff.toml --check tests datasets
	$(MYPY_CMD) --config-file .github/mypy-ci.ini tests datasets
	$(MAKE) check-fixtures
	python3 tests/tools/audit_design_and_rules.py --root .
	bash -n .githooks/pre-commit .githooks/commit-msg .githooks/pre-push .github/rulesets/apply_rulesets.sh

install-hooks:
	chmod +x .githooks/pre-commit .githooks/commit-msg .githooks/pre-push
	git config core.hooksPath .githooks
	@echo "Installed VeriCall Git hooks (.githooks/pre-commit, .githooks/commit-msg, .githooks/pre-push)."

apply-rulesets:
	chmod +x .github/rulesets/apply_rulesets.sh
	./.github/rulesets/apply_rulesets.sh
