PYTHON ?= python3

.PHONY: setup dev test lint e2e e2e-csp golden-dev docker-build docker-up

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

e2e:              ## browser tests at 360px and 1280px (mocked API)
	cd frontend && npm run e2e

e2e-csp:          ## build the app, serve it from the API, and prove its Content-Security-Policy in a real browser
	cd frontend && npm run e2e:csp

golden-dev:       ## seed the DEV golden set (ml/golden-dev) from the dataset's held-out test split. Use with GOLDEN_DIR=ml/golden-dev
	$(PYTHON) scripts/seed_dev_golden.py

docker-build:
	docker build -t dental-screening .

docker-up:        ## needs a .env (copy .env.example) with ALLOWED_ORIGINS and ALLOWED_HOSTS set for your site
	docker compose up --build
