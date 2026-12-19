# Developer entry points. SERVICE is a folder under services/, e.g. SERVICE=inventory-service.
PYTHON ?= python3
PY_SERVICES := identity-service inventory-service vault-service procurement-service \
               operations-service communication-service system-search-gateway myeye-service
PACKAGES := common-errors logger telemetry event-bus tenant-auth tenant-db dynamic-config

.PHONY: help setup up down logs install install-packages test test-all test-packages test-frontend \
        migrate contracts check-hardcoding check-memory local-account pgweb pgweb-setup myeye-pgweb myeye-setup myeye-up myeye-down myeye-logs \
        myeye-db-role myeye-admin myeye-check myeye-dashboards myeye-restart myeye-status myeye-isolation-test

help:
	@echo "make setup                       # .env secrets, build, migrate, start, default local login"
	@echo "make local-account               # create/print the default local tenant admin sign-in"
	@echo "make up | down | logs            # compose stack (Podman or Docker; CONTAINER_ENGINE=podman|docker)"
	@echo "make pgweb                       # print the pgweb database UI sign-in (http://localhost:8081)"
	@echo "make check-memory                # warn if Podman/Docker has too little memory (exit 137)"
	@echo "make install SERVICE=<svc>       # editable install of shared packages + service (test extras)"
	@echo "make test SERVICE=<svc>          # pytest with coverage gate for one service"
	@echo "make test-all                    # every service, packages and the frontend"
	@echo "make migrate SERVICE=<svc>       # apply SQL migrations using the service's DATABASE_URL"
	@echo "make contracts                   # regenerate contracts/openapi"
	@echo "make check-hardcoding            # zero-hardcoding scan"
	@echo "make myeye-up                    # myEye monitoring, independent of myStock (console :8008, Grafana :3001)"
	@echo "make myeye-admin                 # print the myEye admin sign-in"
	@echo "make myeye-pgweb                 # print the pgweb sign-in for myEye's database (http://localhost:8082)"
	@echo "make myeye-down / myeye-restart  # stop / restart myEye only (myStock keeps running)"
	@echo "make myeye-check                 # validate Prometheus, Alertmanager, Loki, Alloy, dashboards"

setup:
	./scripts/setup-local.sh

COMPOSE := ./scripts/compose.sh

check-memory:
	./scripts/check-memory.sh

local-account:
	./scripts/create-local-account.sh

up: pgweb-setup
	@./scripts/check-memory.sh
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

# pgweb: web UI for every myStock database (Citus), 127.0.0.1 only, behind a password.
pgweb-setup:
	@./scripts/pgweb-env.sh

pgweb: pgweb-setup
	@grep -E '^PGWEB_(USER|PASSWORD)=' .env
	@echo "pgweb: http://localhost:8081 (pick another database in its database menu)"

logs:
	$(COMPOSE) logs -f --tail=100

install-packages:
	$(PYTHON) -m pip install $(foreach p,$(PACKAGES),-e packages/$(p))

install: install-packages
	@test -n "$(SERVICE)" || (echo "SERVICE is required" && exit 1)
	$(PYTHON) -m pip install -e "services/$(SERVICE)[test]"

test:
	@test -n "$(SERVICE)" || (echo "SERVICE is required" && exit 1)
	cd services/$(SERVICE) && $(PYTHON) -m pytest --cov=app --cov-fail-under=85 -q $(PYTEST_ARGS)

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

# ---- myEye monitoring stack ----
# myEye is its own compose project ("myeye"): these targets never start, stop or recreate myStock.
MYEYE_COMPOSE := $(COMPOSE) -f docker-compose.myeye.yml
# Compose profile = engine: "podman" starts podman-exporter, "docker" starts cAdvisor.
MYEYE_PROFILE := $(or $(CONTAINER_ENGINE),$(if $(shell command -v podman),podman,docker))

myeye-setup:
	./scripts/myeye-env.sh
	./scripts/myeye-network.sh

myeye-up: myeye-setup
	@MIN_ENGINE_MEMORY_MB=8192 ./scripts/check-memory.sh
	$(MYEYE_COMPOSE) --profile $(MYEYE_PROFILE) up -d --build
	@$(MAKE) --no-print-directory myeye-admin

myeye-down:
	$(MYEYE_COMPOSE) --profile $(MYEYE_PROFILE) down

myeye-restart:
	$(MYEYE_COMPOSE) --profile $(MYEYE_PROFILE) restart

myeye-status:
	$(MYEYE_COMPOSE) --profile $(MYEYE_PROFILE) ps

# Live proof on a running stack that myStock survives myEye being stopped, killed or overloaded.
myeye-isolation-test:
	./scripts/myeye-isolation-test.sh

myeye-logs:
	$(MYEYE_COMPOSE) logs -f --tail=100 myeye-service prometheus alertmanager loki alloy grafana

# Database volumes created before myEye existed: create its read-only monitoring role once.
myeye-db-role: myeye-setup
	./scripts/myeye-db-role.sh

myeye-admin:
	@grep -E '^MYEYE_ADMIN_(USERNAME|PASSWORD)=|^GRAFANA_ADMIN_PASSWORD=' .env
	@echo "myEye console: http://localhost:8008   Grafana: http://localhost:3001 (user admin)"

myeye-pgweb: myeye-setup
	@grep -E '^MYEYE_PGWEB_(USER|PASSWORD)=' .env
	@echo "pgweb for the myEye database: http://localhost:8082"

myeye-dashboards:
	$(PYTHON) scripts/myeye-dashboards.py
	$(PYTHON) scripts/myeye-render-k8s.py

myeye-check:
	$(PYTHON) scripts/myeye-isolation-check.py
	$(PYTHON) scripts/myeye-dashboards.py --check
	$(PYTHON) scripts/myeye-render-k8s.py --check
	./scripts/myeye-check.sh
