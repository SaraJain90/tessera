.PHONY: migrate web up down seed test lint fmt compare crawl drive-users google-login notion-install notion-login notion-access crawl-notion demo-load demo-member admin eval ask api worker

up:            ## start Postgres, Redis, API and worker
	docker compose up -d --build

down:
	docker compose down

seed:          ## load the Aditi / Rahul / Zoya test workspace
	cd backend && uv run python -m tessera.dev.seed

test:          ## stops the worker, which would claim the queue tests' events
	-docker compose stop worker
	cd backend && uv run pytest -v

lint:
	cd backend && uv run ruff check . && uv run ruff format --check .

fmt:
	cd backend && uv run ruff format . && uv run ruff check --fix .

drive-users:   ## add Drive test users: make drive-users EMAILS="a@gmail.com b@gmail.com"
	cd backend && uv run python -m tessera.dev.drive_users $(EMAILS)

compare:       ## search as every Drive user: make compare Q="who is the title sponsor"
	cd backend && uv run python -m tessera.dev.compare_users "$(Q)"

crawl:         ## index the connected Drive into the Drive workspace tenant
	cd backend && uv run python -m tessera.dev.crawl_drive

notion-install: ## connect the admin's Notion pages for the crawl, run once
	cd backend && uv run python -m tessera.dev.notion_install

notion-login:  ## connect one member's Notion MCP to check their access, run once per member
	cd backend && uv run python -m tessera.dev.notion_login

notion-access: ## show which connected member can open each installed page, with fetch latency
	cd backend && uv run python -m tessera.dev.notion_access

crawl-notion:  ## index the installed Notion pages, granted to members whose MCP fetch opened them
	cd backend && uv run python -m tessera.dev.crawl_notion

demo-load:     ## index the Kubernetes community docs into the demo tenant (decision 0010), about an hour
	cd backend && uv run python -m tessera.dev.demo_community

demo-member:   ## let a Google account sign in to the demo community: make demo-member EMAIL=you@gmail.com
	cd backend && uv run python -m tessera.dev.demo_member $(EMAIL)

admin:         ## make a member an admin of their community: make admin EMAIL=you@gmail.com TENANT=<id>
	cd backend && uv run python -m tessera.dev.make_admin $(EMAIL) $(TENANT)

eval:          ## recall@10 on the golden set as the demo eval user: make eval MODE=keyword|vector|hybrid|rerank-small|rerank-large
	cd backend && uv run python -m tessera.dev.eval_golden $(or $(MODE),hybrid)

ask:           ## stream a Groq reply with timing: make ask Q="hello". No Q lists the models
	cd backend && uv run python -m tessera.dev.ask $(Q)

google-login:  ## save the Drive admin's refresh token to backend/.env
	cd backend && uv run python -m tessera.dev.google_login

api:           ## run the API locally with reload
	cd backend && uv run uvicorn tessera.api.main:app --reload

web:           ## run the Next.js UI on localhost:3000, proxying /api to the API
	cd web && npm run dev

migrate:       ## apply one migration to the running database: make migrate F=003_sessions.sql
	docker compose exec -T postgres psql -U tessera -d tessera -v ON_ERROR_STOP=1 \
		-f /docker-entrypoint-initdb.d/$(F)

worker:
	cd backend && uv run python -m tessera.worker.main
