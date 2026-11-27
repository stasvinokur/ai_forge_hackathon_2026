.DEFAULT_GOAL := dev
.PHONY: mocks mocks-stop mocks-test check-mock-materials backend frontend dev up down logs searxng lint test check-llm materials manuals index-pages index-chunks index-embeddings index prices search eval-retrieval eval-agent eval-heldout-retrieval eval-heldout-agent

UV_RUN = uv run --no-env-file
BACKEND_RUN = $(UV_RUN) --locked
MOCK_RUN = $(UV_RUN) --no-project --python 3.14 --with-requirements ../deploy/mocks/requirements.lock

# Проверяем, что процесс из PID-файла держит открытым лог этой заглушки.
define mock_services
command -v lsof >/dev/null || { echo 'Для управления заглушками нужен lsof' >&2; exit 1; }; \
mock_is_running() { \
	[ -n "$$pid" ] && lsof -a -p "$$pid" -d 1 -t "$$log_file" 2>/dev/null | grep -Fxq "$$pid"; \
}; \
for service in ml:8001 toir:8002; do \
	name=$${service%:*}; port=$${service#*:}; \
	pid_file=var/mock-$$name.pid; log_file=var/mock-$$name.log; pid=; \
	if [ -f "$$pid_file" ]; then read -r pid < "$$pid_file" || :; fi; \
	case "$$pid" in ''|*[!0-9]*) pid=;; esac; \
	if ! mock_is_running; then pid=; fi;
endef

check-mock-materials:
	@test -f mocks/data/vehicles.json && test -f mocks/data/fault_types.json \
		&& test -f mocks/mock_ml/app.py && test -f mocks/mock_toir/app.py \
		|| { echo 'Загрузите материалы: make materials' >&2; exit 1; }

mocks: check-mock-materials
	@mkdir -p var
	@set -e; started=; \
	trap 'for started_pid in $$started; do kill "$$started_pid" 2>/dev/null || :; done' EXIT; \
	$(mock_services) \
		url="http://127.0.0.1:$$port/health"; \
		if [ -z "$$pid" ]; then \
			if curl -s --max-time 1 -o /dev/null "$$url"; then \
				echo "mock-$$name: порт $$port уже занят" >&2; exit 1; \
			fi; \
			(cd mocks && exec env PYTHONDONTWRITEBYTECODE=1 nohup $(MOCK_RUN) uvicorn mock_$$name.app:app --port "$$port") \
				</dev/null >"$$log_file" 2>&1 & \
			pid=$$!; started="$$started $$pid"; \
			echo "$$pid" > "$$pid_file"; \
		fi; \
		attempt=0; \
		until curl -fsS --max-time 1 -o /dev/null "$$url" 2>/dev/null; do \
			attempt=$$((attempt + 1)); \
			if ! kill -0 "$$pid" 2>/dev/null || [ "$$attempt" -ge 60 ]; then \
				echo "mock-$$name: ошибка запуска, см. $$log_file" >&2; exit 1; \
			fi; \
			sleep 1; \
		done; \
		echo "mock-$$name: доступен на порту $$port"; \
	done; \
	trap - EXIT

mocks-stop:
	@result=0; $(mock_services) \
		if [ -n "$$pid" ]; then \
			kill "$$pid" 2>/dev/null || :; \
			attempt=0; \
			while mock_is_running; do \
				attempt=$$((attempt + 1)); \
				if [ "$$attempt" -ge 10 ]; then \
					echo "mock-$$name: не удалось остановить процесс $$pid" >&2; result=1; continue 2; \
				fi; \
				sleep 1; \
			done; \
			echo "mock-$$name: остановлен"; \
		fi; \
		rm -f "$$pid_file" || result=1; \
	done; exit "$$result"

mocks-test: check-mock-materials
	@test -f mocks/tests/test_mocks.py || { echo 'Загрузите материалы: make materials' >&2; exit 1; }
	cd mocks && PYTHONDONTWRITEBYTECODE=1 $(MOCK_RUN) python -m pytest -q -p no:cacheprovider

backend:
	cd backend && MECHANIC_DEV_MODE=true $(BACKEND_RUN) uvicorn mechanic.bootstrap:app --port 8000 --reload

frontend:
	cd frontend && pnpm dev

dev: mocks
	$(MAKE) -j2 backend frontend

# Проверяем готовность фронтенда отдельно от необязательного поиска.
up:
	docker compose up -d --build frontend
	docker compose up -d --no-deps --wait frontend

down:
	docker compose --profile '*' down

logs:
	docker compose --profile '*' logs -f

searxng:
	docker compose up -d searxng

lint:
	cd backend && $(BACKEND_RUN) ruff check . && $(BACKEND_RUN) pyright && $(BACKEND_RUN) lint-imports
	cd frontend && pnpm run lint && pnpm run typecheck

test:
	cd backend && $(BACKEND_RUN) pytest
	cd frontend && pnpm run test

check-llm:
	cd backend && $(BACKEND_RUN) python ../scripts/check_llm.py

materials:
	cd backend && $(BACKEND_RUN) python ../scripts/fetch_manuals.py

manuals:
	cd backend && $(BACKEND_RUN) python ../scripts/fetch_manuals.py --only manuals

index-pages: manuals
	cd backend && $(BACKEND_RUN) python ../scripts/build_index.py pages

index-chunks:
	cd backend && $(BACKEND_RUN) python ../scripts/build_index.py chunks

index-embeddings:
	cd backend && $(BACKEND_RUN) python ../scripts/build_index.py embeddings

index:
	$(MAKE) index-pages
	$(MAKE) index-chunks
	$(MAKE) index-embeddings

prices:
	cd backend && $(BACKEND_RUN) python ../scripts/build_price_index.py

search:
	cd backend && $(BACKEND_RUN) mechanic-search --engine "$(ENGINE)" "$(Q)"

eval-retrieval:
	cd backend && $(BACKEND_RUN) python ../eval/run_eval.py --mode retrieval

eval-agent:
	cd backend && $(if $(MODEL),LLM_MODEL="$(MODEL)") $(BACKEND_RUN) python -u ../eval/run_eval.py --mode agent $(if $(PHASE),--phase "$(PHASE)")

eval-heldout-retrieval:
	cd backend && $(BACKEND_RUN) python ../eval/run_eval.py --set heldout --mode retrieval

eval-heldout-agent:
	cd backend && $(if $(MODEL),LLM_MODEL="$(MODEL)") $(BACKEND_RUN) python -u ../eval/run_eval.py --set heldout --mode agent $(if $(PHASE),--phase "$(PHASE)")
