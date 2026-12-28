PYTHON_VERSION := 3.12

.PHONY: test-shared test-b test-a eval build-frontend verify-datasets seed-showcase test-all

test-shared:
	cd shared && uv run --python $(PYTHON_VERSION) pytest -v

test-b:
	cd service_b_verifier && uv run --python $(PYTHON_VERSION) pytest -v

test-a:
	cd service_a_orchestrator && uv run --python $(PYTHON_VERSION) pytest -v --ignore=tests/evals

eval:
	cd service_a_orchestrator && ADK_EVAL_MODE=true uv run --python $(PYTHON_VERSION) pytest -v tests/evals/

build-frontend:
	cd frontend && npm run typecheck && npm run build

verify-datasets:
	uv run --python $(PYTHON_VERSION) python datasets/build_datasets.py --verify

seed-showcase:
	cd service_a_orchestrator && uv run --python $(PYTHON_VERSION) python -m orchestrator.seed_showcase

test-all: test-shared verify-datasets test-b test-a eval build-frontend
