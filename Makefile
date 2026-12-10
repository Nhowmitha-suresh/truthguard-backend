.PHONY: help run-backend run-frontend test test-frontend test-e2e lint docker-up

help:
	@echo "TruthGuard Make Targets:"
	@echo "  make run-backend    Start FastAPI development server"
	@echo "  make run-frontend   Start React + Vite development server"
	@echo "  make test           Run full backend test suite (Stages 0-8)"
	@echo "  make test-frontend  Run frontend TypeScript, build, and Vitest unit tests"
	@echo "  make test-e2e       Run Playwright end-to-end tests"
	@echo "  make lint           Run ruff linter"
	@echo "  make docker-up      Build and start full-stack Docker Compose deployment"

run-backend:
	cd backend && uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

run-frontend:
	cd frontend && npm run dev

test:
	cd backend && pytest tests -v

test-frontend:
	cd frontend && npm run typecheck && npm test && npm run build

test-e2e:
	cd frontend && npm run test:e2e

lint:
	cd backend && ruff check app tests

docker-up:
	docker compose up --build -d
