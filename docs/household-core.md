# Household collaboration — milestone 1

HomeBuddy now has an online household/list API independent of the AI workflow.
People sign in separately with Cognito and share data through household memberships.
The core server supports concurrent signed-in users; it does not implement switching
between multiple saved identities on one device.

## Run locally

Use the existing virtual environment, or install the smaller core-only dependencies:

```sh
python -m venv .venv-core
source .venv-core/bin/activate
pip install -r requirements-core.txt
uvicorn backend.core_api:app --reload
```

Configure `DATABASE_URL`, `COGNITO_APP_CLIENT_ID`, `COGNITO_ISSUER`, and
`COGNITO_JWKS_URL` in `.env`. Configure `COGNITO_MOBILE_APP_CLIENT_IDS` for public
native clients using Cognito authorization code + PKCE. `COGNITO_ALLOWED_GROUPS`
continues to gate beta access. Every invited user must also pass that beta gate.
No OpenAI credentials, AI warmup, or ingestion workers are used by this server.
`WARM_RUNTIME_ON_STARTUP` is intentionally irrelevant to the core entry point.

The default database is Postgres with pgvector. The schema remains shared with
documents/RAG, so a fresh Postgres instance needs the vector extension available
and a migration user permitted to create it. Startup runs the existing Alembic
chain plus `0007_household_collaboration`. For isolated local tests you can set
`DATABASE_URL=sqlite:////absolute/path/to/new-core.db`; Postgres is the deployment
target. Use a new scratch database rather than an old unmanaged SQLite database.
Back up an existing database before applying migrations.

`/health` and, in development, `/docs` are available. Production uses the existing
`ENVIRONMENT=production` and `ALLOWED_HOSTS` settings. API authentication remains
mandatory in development as well as production.

## Existing document server

`uvicorn backend.api:app --reload` serves both the existing routes and the new
`/v1` routes. Use this entry point to retain uploads, redaction, indexing,
retrieval, and existing chat behavior while trying lists against the same database.
Its existing AI configuration and warmup requirements still apply.

The standalone core server intentionally does not expose document/chat routes.
It creates no second copy of household data. It can share Postgres with the existing
server. Milestone 3 adds private household-scoped agent connections, MCP and HTTP
tool adapters, and verified redacted document retrieval. See
[agent connections](agent-connections.md) for the current deployment and Muse setup.

Document redaction and chunking are preserved. Ingestion now refuses to index when
redaction returns an error or malformed output. This protects new indexing; it does
not retroactively repair previously indexed content. Original uploaded files are
still stored under the existing document storage/encryption policy.

## Deploy to Lightsail

The server and Apple app changes are on `main`. This update adds
the shared-household API to the existing `backend.api:app`; the deployment keeps
the current Postgres database, document files, redaction, and retrieval pipeline.
There is no local-login server or password bypass to deploy.

Before updating, take an instance snapshot or a database backup. From your existing
server checkout, the following backs up Postgres without printing credentials:

```sh
umask 077
mkdir -p backups
backup_file="backups/homebuddy-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker compose -f docker-compose.aws.yml exec -T db \
  sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$backup_file"
test -s "$backup_file"
```

Update the checkout and rebuild the existing backend. Preserve `.env` and any
server-specific configuration; inspect local changes if Git refuses to switch
or pull rather than discarding them.

```sh
git fetch origin
git switch main
git pull --ff-only origin main
docker compose -f docker-compose.aws.yml run --rm --no-deps caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
docker compose -f docker-compose.aws.yml up -d --no-deps --force-recreate caddy
docker compose -f docker-compose.aws.yml up -d --build backend
docker compose -f docker-compose.aws.yml ps backend
docker compose -f docker-compose.aws.yml logs --tail=100 backend
docker compose -f docker-compose.aws.yml exec backend alembic current
```

Startup applies migrations through `0007_household_collaboration`, including its
`0006_message_request_identity` dependency. Keep the database and its migration
history; do not drop tables or use `docker compose down -v` for this update.
The backend needs no new Python dependencies beyond `requirements-lock.txt`.

The Apple app uses `https://api.homebuddy.chat`, the existing public mobile client
`q04326o6uiab7tlkoqtq68knb`, and callback `homebuddy://auth/callback`. Ensure the
client is present in the server's `COGNITO_MOBILE_APP_CLIENT_IDS` while retaining
any other IDs already there. It uses the existing Cognito user pool and beta
group configuration; no client secret belongs in the native app. If you set
`ALLOWED_HOSTS` explicitly in `.env`, retain `homebuddy.chat` as well as
`api.homebuddy.chat` and `backend`, as part of the existing host allowlist. The
Caddy configuration replaces the public website and its demo with a maintenance
response (HTTP 503), while retaining the native API route. Recreate Caddy as shown
above so its file mount sees the configuration fetched by Git. No DNS changes are
needed; keep the existing root and API records.

After startup, check the public endpoints:

```sh
curl -fsS https://api.homebuddy.chat/health
curl -s -o /dev/null -w '%{http_code}\n' https://api.homebuddy.chat/v1/households
curl -s -o /dev/null -w '%{http_code}\n' https://api.homebuddy.chat/docs
```

Without a token, the household endpoint should return **401** (the route exists
and requires sign-in), and production `/docs` should return **404**. Then sign in
in the Apple app, create a household/list, and upload/read a test PDF. Do not
roll back by deleting the database: retain the backup and use a planned code and
migration rollback if deployment fails.

### Resetting Cognito accounts

A Cognito reset is separate from a schema migration. Recreated accounts have new
subjects and cannot automatically access households or documents owned by their
old subjects, even when their email is unchanged. Keep Cognito users if you need
their existing data. If starting with fresh test accounts, re-create them in
Cognito and grant the configured beta group; aliases are ordinary separate
accounts. Do not drop only `users`, which is referenced by memberships and other
data. A complete test-data reset is optional and should be deliberate and backed
up; this deployment does not perform one.

## API

All routes below have the `/v1` prefix. Requests except bootstrap require
`Authorization: Bearer <Cognito access token>`. Native clients obtain their own
Cognito tokens with PKCE, then send the matched ID/access token pair to bootstrap.
An ID token cannot be used as the bearer token.

| Method | Path | Behavior |
| --- | --- | --- |
| POST | `/auth/bootstrap` | Validate ID token and its access-token hash, create/update profile |
| GET | `/auth/me` | Read bootstrapped profile |
| DELETE | `/me` | Delete local account data and Cognito identity when configured; retryable |
| GET, POST | `/households` | List memberships or create a household as owner |
| GET | `/households/{h}/members` | Read household members |
| PATCH | `/households/{h}/members/{u}` | Owner sets `role` to `owner` or `member` |
| DELETE | `/households/{h}/members/{u}` | Owner removes someone; members may leave themselves |
| GET, POST | `/households/{h}/invitations` | Owner inspects invitations or invites an email |
| DELETE | `/households/{h}/invitations/{i}` | Owner revokes an invitation |
| POST | `/invitations/accept` | Accept using `{"token":"..."}` and a verified profile email |
| GET, POST | `/households/{h}/lists` | Read lists or create with `{"name":"Shopping"}` |
| GET, PATCH, DELETE | `/households/{h}/lists/{l}` | Read, rename, or delete a list and all its items |
| GET, POST | `/households/{h}/lists/{l}/items` | Read items or create a todo |
| GET, PATCH, DELETE | `/households/{h}/lists/{l}/items/{i}` | Read, change, complete/reopen, or delete an item |

List and item collections accept `limit` (1–200, default 100) and `offset` (default
0), ordered by ID. Item collections also accept `completed=true|false`.

Invitation tokens expire after seven days. Only SHA-256 hashes are stored; the
raw token appears only in the creation response. Owners share it themselves—there
is no email sending service yet. Reissuing revokes previous pending invitations
for that recipient. Acceptance requires the matching verified email captured at
bootstrap, a currently authorized inviter, and a pending, unexpired token. Existing
profiles must bootstrap again to record email verification. Legacy invitations
without expiry cannot be accepted by the new API.

Members can edit all household lists and todos. Owners alone manage invitations
and other members. A final owner cannot leave or demote themselves until they
promote someone else. Account deletion promotes the earliest remaining member if
necessary; shared content survives, attribution to the deleted user becomes null,
and their assignments are cleared. A sole-member household is deleted with its
contents. Removing a member clears assignments and revokes invitations they issued.
Membership checks also govern access to the existing household document routes.

## Writes and collaboration

A todo contains a title, optional notes, optional due date (calendar date), optional
assignee (a current member), completion state/time, creator/updater, timestamps,
and an integer `version`. Lists also carry attribution, timestamps, and a version.
These are latest-change fields, not a full activity history.

PATCH requests require the version read by the client:

```json
{"version": 1, "completed": true}
```

Only supplied fields change. Explicit null clears notes, due date, or assignee;
it cannot clear title or completion. Reopen with `completed:false`. List renames
use `{"version":1,"name":"Weekend jobs"}`. DELETE requires `?version=1`.
Stale versions return 409; refresh before retrying. No writes are queued offline.
Create requests are not idempotent: after an ambiguous network failure, refresh
before creating again. A list's version tracks its name, not child-item edits.

Postgres household row locks serialize collaboration writes against membership
changes and list deletion. Item updates/deletes also use conditional SQL version
checks. Household-scoped queries and a composite list/household foreign key prevent
items being attached to another household's list. Unknown or inaccessible resources
return 404; insufficient owner privileges return 403; invalid inputs return 422.
Services live in `backend/core/service.py`, separate from the HTTP adapter for reuse
by the private MCP/HTTP agent adapters. Legacy `/tasks` and maintenance task data are unchanged.

## Verification

```sh
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests
```

The plugin flag avoids unrelated auto-loaded plugins binding local sockets. Core
tests use real migrations, SQLite foreign key enforcement, signed Cognito-shaped
tokens, two-user sharing, version conflicts, invitation/revocation checks, and
account deletion. A subprocess blocks AI imports and blanks model credentials,
then boots the standalone app and completes a todo. Document tests verify no chunks
are written after failed redaction. Postgres migration tests require `PG_TEST_URL`
pointing to a disposable test server whose user can create databases.
