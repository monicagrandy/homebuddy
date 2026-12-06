# HomeBuddy

HomeBuddy is expanding into a shared household workspace. Milestone 1 adds
household invitations, shared lists, and todos under `/v1`, with a standalone
server that requires no AI credentials:

```bash
uvicorn backend.core_api:app --reload
```

See [the household core guide](docs/household-core.md) for setup, API behavior,
collaboration rules, and the relationship to the existing document server.
The existing `backend.api:app` also serves these new routes alongside documents/RAG.

Milestone 2 adds a native SwiftUI app for Mac and iPhone. See
[the Apple app guide](apple/README.md) to build the Mac app, configure sign-in,
and open the iPhone project in Xcode.

HomeBuddy is a Streamlit + FastAPI household assistant built around a LangGraph
workflow. It answers grounded questions from uploaded documents, routes hazardous
queries to a safety flow, drafts follow-up cases and tasks, and can suggest local
contractors through SerpAPI's Yelp Search API.

homebuddy.chat is now a **public demo**: visitors ask the agent about a few public appliance manuals without signing in, and the page says the mobile app is coming soon. The signed-in Streamlit web app (`app.py`) is switched off but kept; see "Web demo" below.

## Current stack

- Static demo page (`deploy/site`) for the website
- `Streamlit` frontend (signed-in web app, switched off)
- `FastAPI` backend
- `LangGraph` orchestration
- `OpenAI` models + embeddings
- `Postgres + pgvector` for document chunks and conversation history
- `SQLModel / SQLAlchemy` for app data
- `Amazon Cognito` for authentication

## Agent flow

1. `input_guardrail` sanitizes the request.
2. `orchestrator` routes to one or more specialists:
   - `troubleshooting_agent`
   - `safety_risk_agent`
   - `coverage_and_warranty_agent`
   - `home_operations_agent`
3. Specialist agents produce grounded answers and/or workflow drafts.
4. `synthesizer` merges multi-agent responses when needed.
5. `final_output_guardrail_node` checks the final response before it is returned.

## Core features

- Document upload, indexing, and deletion
- Manual-first troubleshooting with retrieval
- Coverage and warranty lookup by document type
- Deterministic safety assessment before LLM formatting
- Contractor suggestions, case drafts, and task drafts
- Cognito sign-in flow
- Conversation memory stored in Postgres
- LangSmith tracing and eval scaffolding

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Local setup

### 1. Create `.env`

Copy `.env.example` to `.env` and fill in the values you actually need for local development.

Minimum useful local values:

- `OPENAI_API_KEY`
- `DATABASE_URL`
- `VECTOR_STORE_PROVIDER=pgvector`
- `COGNITO_APP_CLIENT_ID`
- `COGNITO_ISSUER`
- `COGNITO_JWKS_URL`
- `COGNITO_DOMAIN`
- `COGNITO_REDIRECT_URI`
- `COGNITO_LOGOUT_REDIRECT_URI`
- `COGNITO_ALLOWED_GROUPS` if you want beta-only access enforced locally or in a deployed environment
- `PRESIDIO_SPACY_MODEL` if you want to override the default `en_core_web_sm`
- `WARM_RUNTIME_ON_STARTUP=true` to preload heavy runtime components before the first user query

Common optional values:

- `TAVILY_API_KEY`
- `SERPAPI_API_KEY`
- `CONTRACTOR_SEARCH_PROVIDER`
- `CONTRACTOR_SEARCH_MONTHLY_LIMIT`
- LangSmith values if you want tracing or hosted eval runs

### 2. Start Postgres with pgvector

HomeBuddy now assumes a Postgres-backed local environment.

Example local connection string:

```bash
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/home_buddy
```

The backend applies database migrations (Alembic, in `alembic/versions/`) every time it starts, so a fresh database needs no manual setup. When you change a model in `backend/models.py`, add a migration:

```bash
alembic revision --autogenerate -m "describe the change"
alembic upgrade head
alembic check   # fails if the database and the models disagree
```

### 3. Start the backend and frontend

Run these in separate terminals:

```bash
uvicorn backend.api:app --reload
streamlit run app.py
```

The app should come up at:

- Streamlit UI: `http://localhost:8501`
- FastAPI backend: `http://localhost:8000`

## Web demo

The website is `deploy/site/index.html`, a static page that calls two public backend routes: `GET /demo/documents` and `POST /demo/query/stream`. They answer only from the demo household's manuals, need no sign-in, save nothing, and are limited per visitor IP and per day (`DEMO_*` in `.env.example`).

To try it locally:

```bash
python scripts/load_demo_documents.py --create-household --apply   # prints the household id
# add DEMO_HOUSEHOLD_ID=<id> to .env, then restart uvicorn
```

With `ENVIRONMENT=development` (the default) the backend serves the page itself at `http://localhost:8000/site/`. In production, Caddy serves it (`deploy/Caddyfile`).

To bring back the signed-in Streamlit app on the server, start it with `docker compose -f docker-compose.aws.yml --profile web-app up -d` and point the Caddyfile back at `frontend:8501`. Locally, `streamlit run app.py` still works as before.

## Local verification checklist

After startup, you should be able to verify:

1. The backend starts without Postgres or pgvector errors.
2. The Streamlit app loads successfully.
3. You can upload and index a document.
4. You can ask at least one troubleshooting question and get an answer.
5. You can delete a saved document and confirm it disappears from the UI.

## Environment reference

Important environment variables used by the app:

- `DATABASE_URL`
- `OPENAI_API_KEY`
- `OPENAI_MODEL`
- `OPENAI_WORKFLOW_MODEL`
- `TESTING_OPENAI_MODEL`
- `OPENAI_MAX_RETRIES`
- `VECTOR_STORE_PROVIDER`
- `COGNITO_ISSUER`
- `COGNITO_JWKS_URL`
- `COGNITO_APP_CLIENT_ID`
- `COGNITO_APP_CLIENT_SECRET`
- `COGNITO_DOMAIN`
- `COGNITO_REDIRECT_URI`
- `COGNITO_LOGOUT_REDIRECT_URI`
- `COGNITO_ALLOWED_GROUPS`
- `HOME_OPERATIONS_ENABLED`
- `SERPAPI_API_KEY`
- `CONTRACTOR_SEARCH_PROVIDER`
- `CONTRACTOR_SEARCH_MONTHLY_LIMIT`
- `LANGSMITH_API_KEY`
- `LANGSMITH_PROJECT`

Notes:

- The code currently reads `COGNITO_APP_CLIENT_ID`, not `COGNITO_CLIENT_ID`.
- Set `COGNITO_ALLOWED_GROUPS` to a comma-separated list like `beta_testers,beta_admins` to require Cognito group membership before a signed-in user can enter the app.
- `HOME_OPERATIONS_ENABLED=false` is the beta-safe default. When disabled, contractor lookup, case drafting, reminder/task drafting, and similar home-operations requests are politely declined and the app reminds the user that it currently supports document-related questions only.
- Contractor lookup now uses SerpAPI's Yelp Search API and the backend enforces a per-user monthly cap via `CONTRACTOR_SEARCH_MONTHLY_LIMIT` (default `10`).
- `CONTRACTOR_SEARCH_PROVIDER=mock` returns deterministic fake contractor results and is what pytest and the eval runner now use by default so they never spend a real SerpAPI call.
- The app and evals both require OpenAI credentials.
- `OPENAI_MODEL` is the higher-capability model used for safety, troubleshooting, and coverage answers.
- `OPENAI_WORKFLOW_MODEL` is the higher-throughput model used for routing fallbacks, workflow drafting, and multi-agent synthesis. It defaults to `gpt-4o-mini`.
- `TESTING_OPENAI_MODEL` is eval-only and does not affect live user traffic.
- LangSmith behavior depends on your local env and API key configuration.

## Tests and evals

Run pytest:

```bash
pytest -q
```

The Postgres migration tests are skipped unless you point them at a server whose user can create databases:

```bash
PG_TEST_URL=postgresql+psycopg://postgres:postgres@localhost:5432/postgres pytest -q tests/test_migrations.py
```

### API contract for the native apps

`contracts/openapi.json` and `contracts/fixtures/` (recorded responses and streamed answers) are what the Android app's tests check against. `tests/contract` fails when the API no longer matches them. After an intended API change, regenerate and commit them:

```bash
python scripts/export_contract.py
```

The script refuses changes that would break apps already installed, such as a removed route or field, unless you pass `--allow-breaking`.

Run all local eval suites:

```bash
python tests/run_evals.py
```

Run one suite:

```bash
python tests/run_evals.py routing
python tests/run_evals.py safety
python tests/run_evals.py grounding
python tests/run_evals.py workflow
python tests/run_evals.py correctness
```

Optional judge-based evals:

```bash
ENABLE_LLM_JUDGE_EVALS=true python tests/run_evals.py grounding
```

## Load testing

HomeBuddy now includes an automated Locust harness under
[`loadtests/`](./loadtests/README.md).

Recommended approach:

- Load test the authenticated backend API first, not the Cognito hosted UI.
- Use real beta-user bearer tokens in `loadtests/users.json`.
- Run the harness headlessly so it returns a pass/fail exit code.
- On Lightsail, run the load tester inside the Compose network so it can reach
  the private `backend` service without exposing a new public port.

Quick local example:

```bash
pip install -r requirements-loadtest.txt
cp loadtests/users.example.json loadtests/users.json
locust -f loadtests/locustfile.py --headless --host http://localhost:8000 --users 3 --spawn-rate 1 --run-time 2m --stop-timeout 30s
```

## AWS deployment

For the lowest-cost AWS starter path, see [docs/aws-lightsail-deploy.md](docs/aws-lightsail-deploy.md).
