# Developer entry points. SERVICE is a folder under services/, e.g. SERVICE=inventory-service.
PYTHON ?= python3
PY_SERVICES := identity-service inventory-service vault-service procurement-service \
               operations-service communication-service system-search-gateway
PACKAGES := common-errors logger telemetry event-bus tenant-auth tenant-db dynamic-config

.PHONY: help setup up down logs install install-packages test test-all test-packages test-frontend \
        migrate contracts check-hardcoding local-account

help:
	@echo "make setup                       # .env secrets, build, migrate, start, default local login"
	@echo "make local-account               # create/print the default local tenant admin sign-in"
	@echo "make up | down | logs            # compose stack (Podman or Docker; CONTAINER_ENGINE=podman|docker)"
	@echo "make install SERVICE=<svc>       # editable install of shared packages + service (test extras)"
	@echo "make test SERVICE=<svc>          # pytest with coverage gate for one service"
	@echo "make test-all                    # every service, packages and the frontend"
	@echo "make migrate SERVICE=<svc>       # apply SQL migrations using the service's DATABASE_URL"
	@echo "make contracts                   # regenerate contracts/openapi"
	@echo "make check-hardcoding            # zero-hardcoding scan"

setup:
	./scripts/setup-local.sh

COMPOSE := ./scripts/compose.sh

local-account:
	./scripts/create-local-account.sh

up:
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f --tail=100

install-packages:
	$(PYTHON) -m pip install $(foreach p,$(PACKAGES),-e packages/$(p))

install: install-packages
	@test -n "$(SERVICE)" || (echo "SERVICE is required" && exit 1)
	$(PYTHON) -m pip install -e "services/$(SERVICE)[test]"

test:
	@test -n "$(SERVICE)" || (echo "SERVICE is required" && exit 1)
	cd services/$(SERVICE) && $(PYTHON) -m pytest --cov=app --cov-fail-under=85 -q

test-packages:
	cd packages && $(PYTHON) -m pytest -q

test-frontend:
	cd services/web-frontend && npm ci && npm test

test-all: test-packages test-frontend
	@for s in $(PY_SERVICES); do $(MAKE) --no-print-directory test SERVICE=$$s || exit 1; done

migrate:
	@test -n "$(SERVICE)" || (echo "SERVICE is required" && exit 1)
	$(PYTHON) -m tenant_db.migrate --dir services/$(SERVICE)/migrations

contracts:
	PYTHON=$(PYTHON) ./scripts/generate-contracts.sh

check-hardcoding:
	$(PYTHON) scripts/check-hardcoding.py
