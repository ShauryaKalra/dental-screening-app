PYTHON ?= python3

.PHONY: setup dev test lint

setup:            ## install backend and frontend dependencies
	$(PYTHON) -m pip install -r backend/requirements-dev.txt
	cd frontend && npm install

dev:              ## run API (:8000) and web app (:5173) together
	./run.sh

test:             ## backend and frontend tests, plus the production build
	cd backend && $(PYTHON) -m pytest -q
	cd frontend && npm test && npm run build

lint:
	ruff check ml backend
	cd frontend && npm run typecheck
