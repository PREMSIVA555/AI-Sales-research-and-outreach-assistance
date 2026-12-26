# Kickoff: AI sales research and outreach assistant

Last updated: 26 December 2026. This document records what we have built and verified so far. For the full eight-phase roadmap, see [plan.md](plan.md). For quickstart and architecture overview, see [README.md](README.md).

## What we are building

One Python project grows from a reliable model call into a sales research and outreach system. The intended flow is: research a company, decide whether a lead fits an ideal customer profile (ICP), prepare a message, wait for the owner's approval, and then deliver it. Each phase builds on the previous one and has its own feature commit and pull request.

Today, Phases 1–8 and the `app/` package refactor are merged into `main`. Phase 9 (MCP email delivery) is built on `phase-9--mcp-email`.

## How we work together

- **The project owner writes and edits application code.** The assistant explains one small step at a time, provides example code when asked, reads the owner's implementation, checks command output, and helps diagnose failures. The owner asked the assistant to create this documentation file.
- We test each behavior before moving on. Most tests use fake responses and local fixtures, so they do not spend API credits or depend on live web results. We also make a few live calls to confirm the integration works.
- The assistant calls out a failure precisely, explains why it happened in plain language, and gives the smallest correction. We run the tests again after the correction.
- We complete a phase on its own Git branch, review the scope and limitations, then commit, open a pull request into `main`, merge, delete the old branch, and start the next phase from updated `main`.
- **The model may request a tool, but application code decides what runs.** Approval for outreach comes from the person at the terminal, never from model text or a model tool argument.

## Progress at a glance

| Phase | Git feature commit | State | What it demonstrates |
| --- | --- | --- | --- |
| 1. Reliable model call | `60bb046` | Merged | Groq through the OpenAI Python SDK, retries, clear errors, incomplete-response handling, request logs. |
| 2. Grounded research | `07b6623` | Merged | Tavily search, source selection, citations, and abstention when evidence is insufficient. |
| 3. Bounded sales tools | `ea85010` | Merged | Lead lookup, rule-based fit, draft creation, local tool calling, and human approval before queuing. |
| 4. Persistent state | `7bc8bff` | Merged | PostgreSQL 17 storage for leads, lead sets, drafts, approval decisions, and approved outbox messages across restarts. |
| Package refactor | `9789e0f` | Merged | Organized Python modules under `app/` (`llm.py`, `research/`, `sales/`, `storage/`) with updated paths and tests. |
| 5. Durable workflow | `186cc03` | Merged | LangGraph workflow with `interrupt()` pause/resume, Postgres checkpointing, `RetryPolicy`, and duplicate-send protection. |
| 6. Evals and tracing | `f9224f9` | Merged | 13-case offline safety/grounding eval suite and optional Langfuse `5.3.0` tracing verified live. |
| 7. Safe local service | `1cef763` | Merged | FastAPI service with `/health`, owner Bearer auth, rate limiting, Docker Compose (`db` + `api`), GitHub Actions CI, and AWS deploy/alert notes. |
| 8. Integrated owner dashboard | `dc9291e` | Merged | Zero-CDN tri-column dashboard wired to FastAPI, editable PostgreSQL ICP, bulk import, lead-set batch runs, and `README.md` with architecture and sanitized failed runs. |
| 9. MCP email delivery | Not committed | In progress | `mcp>=2.4.1` `MCPServer` + `stdio` client (`dry_run` default, Gmail SSL SMTP via `SEND_MODE=smtp`, external server override), `POST /outbox/{draft_id}/send`, and **Send via MCP** button in Outbox. |

The Git history also contains the initial commit, a license commit, and merge commits. The hashes above identify the three completed feature commits.

## Phase 1: call the model reliably

We chose a free Groq API key and kept the OpenAI Python SDK. [main.py](main.py) creates an `OpenAI` client with Groq's compatible base URL and uses the Responses API. `GROQ_MODEL` defaults to `openai/gpt-oss-20b`.

The model call has a 30-second timeout and SDK retries. It distinguishes success, incomplete responses, timeouts, rate limits, connection failures, and other API errors. [main.py](main.py) writes one JSON object per application call to `logs/requests.jsonl` and prints the same event to standard error. Entries include an application request ID, provider request ID when available, model, outcome, latency, and token counts. The log does not include the API key or the full prompt.

We learned why this matters through real errors: an incorrect model name returned HTTP 404, while the correct model worked. Later, a stray `print` produced `None` after a valid answer, and a reference to an undefined `response` caused a `NameError`. We fixed both and kept tests for successful, incomplete, timeout, and rate-limit paths.

## Phase 2: answer from sources

We first used [data/company_sources.json](data/company_sources.json), a tiny fictional fixture, to learn retrieval without relying on the web. [retrieval.py](retrieval.py) ranks sources using question words found in a page title or URL path. It does not yet use embeddings or a vector database.

We then added [live_search.py](live_search.py), which asks Tavily for company search results. [research.py](research.py) selects up to three relevant results, gives their excerpts to Groq, and asks for factual answers with source IDs such as `[web-1]`. It prints the URLs used in the answer. If no suitable source is found, or if the answer has no valid citation, it returns “I don't know based on the available sources.”

A live HubSpot query revealed an important retrieval failure: a page menu or unrelated page could contain product words while the page itself did not support the answer. We tightened source selection and added a regression test. We also saw the model produce citations using `【web-1】`; the application now normalizes that form before validating IDs. A later live HubSpot query answered with a source URL, while an unanswerable childhood-bicycle question abstained.

**Limit:** citation validation checks that referenced source IDs were supplied. It does not prove every factual claim is supported by its cited excerpt. This needs stronger evaluation in Phase 6.

## Phase 3: lead tools and approval

[data/leads.json](data/leads.json) holds two fictional leads. [leads.py](leads.py) loads and finds them by ID. [fit.py](fit.py) implements the current example ICP: a B2B software company with 10–200 employees. Missing or invalid fields produce `unknown`; a different industry or employee range produces `not_fit`.

[outreach.py](outreach.py) creates a short template only for a lead classified as `fit`. It uses the stored contact name and company and does not claim unverified facts. [approval.py](approval.py) shows the draft and adds it to an in-memory outbox only when the human types exactly `APPROVE`. Lowercase `approve` is rejected. [sales.py](sales.py) connects these steps without a model.

For local model tool calling, [agent.py](agent.py) offers Groq just one function: `get_lead`. [tools.py](tools.py) allows only that name and validates its arguments. The agent also checks that the model's proposed lead ID exactly matches the ID supplied at the command line. It expects one tool call, executes the lookup locally, and gives the result back to Groq for a final explanation. The application uses the **verified lookup result** for fit, drafting, and approval; it does not treat the model's explanation as permission to act. Approval and email delivery are absent from the model tool list.

We encountered a Groq 400 when `tool_choice="required"` met a model response asking for clarification about an unknown ID. We made the prompt specify the literal ID and selected the `get_lead` tool explicitly. Unknown IDs now return the lookup error directly, with no draft. We also caught and removed a duplicate lookup call that could have bypassed the ID comparison. Regression tests cover a changed ID, malformed JSON, and a model request for `send_email`.

The agent's two Groq calls use `call_and_log()` in [agent.py](agent.py). Known leads produce a `tool_request` and `final_answer` log entry; an unknown ID stops after the first call. The helper records request IDs, latency, token usage, and errors without logging lead details. A mocked timeout test checks the user message and log event.

**Current delivery behavior:** `APPROVE` only adds a message to a Python list. The list disappears when the process ends. No real email is sent. MCP, a real email provider, and persistent workflow state have not been added yet.

## Phase 4: state of the database setup

We created [compose.yaml](compose.yaml) on `phase-4--persistent-state`. It runs the official PostgreSQL 17 image with a named Docker volume, a health check, and port `127.0.0.1:5433` for local access. Compose reads `POSTGRES_PASSWORD` from the local `.env` file, which [.gitignore](.gitignore) excludes from Git. The last `docker compose up -d --wait` and `docker compose ps` output showed `sales-research-agent-db-1` healthy.

We added [db/migrations/001_create_leads.sql](db/migrations/001_create_leads.sql) and mounted the migration directory read-only in the database container. We applied the SQL with `psql` and verified the resulting `leads` table. It has a text ID primary key, columns matching the lead fixture, a nonempty-company check, a nonnegative employee-count check, and a creation timestamp.

The banking and memory-system Docker stacks were stopped to free resources; their containers and named volumes were kept for later use.

We added Psycopg 3 to [pyproject.toml](pyproject.toml) and created [db.py](db.py). Its `connect_db()` function reads `POSTGRES_PASSWORD` from the environment and connects to `127.0.0.1:5433`. The first Python connection check returned `('sales_agent', 'sales_agent')` for the current database and user.

### Exact Docker and database commands used

Run these from the project folder in PowerShell. Docker Desktop must be running. On the first attempt, the Docker CLI was installed but the engine was stopped; starting Docker Desktop made the first command succeed. The banking and memory-system stacks were stopped in Docker Desktop, leaving their data volumes in place.

```powershell
docker info --format '{{.ServerVersion}}'
```

This checks that the Docker engine is reachable. It printed `29.9.2` during setup.

We created `compose.yaml` with a PostgreSQL 17 `db` service, a named `sales_pgdata` volume mounted at `/var/lib/postgresql/data`, a health check, and host port `127.0.0.1:5433` mapped to container port `5432`. We created a local `.env` beside it containing `POSTGRES_PASSWORD=<a local password>`. The password itself stays out of Git because `.env` is ignored.

```powershell
docker compose up -d --wait
docker compose ps
```

`up -d --wait` starts the database in the background and waits for its health check. `ps` showed `sales-research-agent-db-1` as healthy. After adding `./db/migrations:/migrations:ro` to the service's volumes, we ran `up -d --wait` again so the container received that read-only mount.

We created `db/migrations/001_create_leads.sql` with `CREATE TABLE IF NOT EXISTS leads (...)`, then applied and inspected it with:

```powershell
docker compose exec -T db psql -U sales_agent -d sales_agent -v ON_ERROR_STOP=1 -f /migrations/001_create_leads.sql
docker compose exec -T db psql -U sales_agent -d sales_agent -c "\d leads"
```

The first command printed `CREATE TABLE`. `-v ON_ERROR_STOP=1` makes `psql` fail if the SQL has an error. The second command showed the columns, `leads_pkey`, and the company and employee-count checks. The `-T` option avoids allocating an interactive terminal.

Finally, we installed the Python driver and ran a read-only connection check:

```powershell
uv add 'psycopg[binary]>=3,<4'
uv run --env-file .env python db.py
```

`uv add` updated `pyproject.toml` and `uv.lock`. `uv run --env-file .env` makes the local password available to `db.py` without placing it in source code. The check printed `('sales_agent', 'sales_agent')`.

We then created [seed_leads.py](seed_leads.py), which reads the fictional JSON fixture and inserts each lead with parameterized SQL. `ON CONFLICT (id) DO NOTHING` makes the seed repeatable. We ran:

```powershell
uv run --env-file .env python seed_leads.py
uv run --env-file .env python seed_leads.py
docker compose exec -T db psql -U sales_agent -d sales_agent -c "SELECT id, company, industry, employee_count FROM leads ORDER BY id;"
```

The first run printed `Inserted 2 leads.`, the second printed `Inserted 0 leads.`, and the query showed `lead-1` and `lead-2` once each.

We added [lead_store.py](lead_store.py) with a parameterized `SELECT` and Psycopg's `dict_row` so the result has the same dictionary shape as the JSON fixture. The command below returned the complete dictionary for `lead-1` and `None` for an unknown ID:

```powershell
uv run --env-file .env python -c "from lead_store import get_lead_from_db; print(get_lead_from_db('lead-1')); print(get_lead_from_db('missing'))"
```

We switched [sales.py](sales.py) from the JSON lookup to `get_lead_from_db()`. Manual runs with `uv run --env-file .env python sales.py <lead-id>` confirmed that `lead-1` reaches the approval prompt, `lead-2` stops as `not_fit`, and `missing` reports an unknown ID. The approved message is still only in memory.

We switched the model-requested `get_lead` tool in [tools.py](tools.py) to `get_lead_from_db()` and updated [agent.py](agent.py) to call the new tool signature. The allowlist and exact requested-ID check still run before lookup. The offline tool and agent tests now mock the lookup; all 32 tests pass.

We created `db/migrations/002_create_outreach_drafts.sql` and applied it with:

```powershell
Get-Content db/migrations/002_create_outreach_drafts.sql | docker compose exec -T db psql -U sales_agent -d sales_agent -v ON_ERROR_STOP=1
docker compose exec -T db psql -U sales_agent -d sales_agent -c "\d outreach_drafts"
```

The `outreach_drafts` table has a generated UUID, a foreign key to `leads`, recipient, subject, body, and creation time. We added [draft_store.py](draft_store.py) with `save_draft()` and `get_draft()`. A local round-trip check saved a draft for `lead-1` and read back the same ID and content:

```powershell
uv run --env-file .env python -c "from lead_store import get_lead_from_db; from outreach import draft_outreach; from draft_store import save_draft, get_draft; saved = save_draft(draft_outreach(get_lead_from_db('lead-1'))); print(saved); print(get_draft(saved['id']))"
```

We updated [sales.py](sales.py) to save each generated draft and print its ID before showing the approval prompt. A manual run reached the prompt and accepted `APPROVE`; its message still went into the process-local outbox.

We created `db/migrations/003_create_approval_decisions.sql` and applied it with:

```powershell
Get-Content db/migrations/003_create_approval_decisions.sql | docker compose exec -T db psql -U sales_agent -d sales_agent -v ON_ERROR_STOP=1
docker compose exec -T db psql -U sales_agent -d sales_agent -c "\d approval_decisions"
```

The `approval_decisions` table has one row per draft, a decision constrained to `approved` or `rejected`, and a decision time. The schema was verified with `\d`.

We added [approval_store.py](approval_store.py) with `record_decision()` and `get_decision()`. A local check created a new draft, recorded `rejected`, and read back the same draft ID and decision from PostgreSQL.

**Phase 4 completed (`7bc8bff`, merged in PR #3):**
- Wired `record_decision()` into `sales.py` after `review_and_queue()`, mapping `"queued"` to `"approved"` and everything else to `"rejected"`.
- Added [db/migrations/004_create_outbox_messages.sql](db/migrations/004_create_outbox_messages.sql) and `outbox_store.py` (`queue_message()`, `get_outbox_message()`, `list_outbox_messages()`). The primary key on `draft_id` referencing `approval_decisions(draft_id)` blocks unreviewed and duplicate queueing; `queue_message()` inserts only when `decision = 'approved'`.
- Added [db/migrations/005_create_lead_sets.sql](db/migrations/005_create_lead_sets.sql) and `lead_set_store.py` (`create_lead_set()`, `get_lead_set()`), verified to deduplicate IDs and roll back on unknown lead IDs.
- Wired `save_draft()`, `record_decision()`, and `queue_message()` into both `sales.py` and `agent.py`, removing unused `leads` imports.
- Verified row counts persisted across `docker compose restart db` and all 32 offline unit tests passed.

## Package refactor (`9789e0f`, merged in PR #4)

Moved flat root modules into `app/` using `git mv`:
- `app/llm.py` (from `main.py`)
- `app/research/` (`live_search.py`, `research.py`, `retrieval.py`)
- `app/sales/` (`agent.py`, `approval.py`, `fit.py`, `leads.py`, `outreach.py`, `sales.py`, `tools.py`)
- `app/storage/` (`approval_store.py`, `db.py`, `draft_store.py`, `lead_set_store.py`, `lead_store.py`, `outbox_store.py`, `seed_leads.py`)
- `tests/test_llm.py` (from `tests/test_main.py`)

Updated all imports, test patch targets, and `__file__`-relative paths for `logs/` and `data/`. Left `db/migrations/`, `data/`, `logs/`, `compose.yaml`, `pyproject.toml`, `uv.lock`, `plan.md`, and `kickoff.md` at the root. Removed the unused `from leads import get_lead` import from [app/sales/tools.py](app/sales/tools.py).

## Phase 5: durable LangGraph workflow (`186cc03`, merged in PR #5)

Added `langgraph`, `langgraph-checkpoint-postgres`, and `psycopg-pool>=3,<4`.
- [app/workflow/state.py](app/workflow/state.py): JSON-friendly `WorkflowState` `TypedDict` (including optional `question` and `research_summary`).
- [app/workflow/graph.py](app/workflow/graph.py): `build_graph()` wires `lookup` → optional `research` (with `RetryPolicy(max_attempts=2)` using LangGraph's safe `default_retry_on`) → `qualify` → `draft` → `approval` (`interrupt()`, accepting only exact `"APPROVE"`) → `deliver` (checks `get_outbox_message()` before queueing to prevent duplicate sends).
- [app/workflow/run.py](app/workflow/run.py): CLI runner using `PostgresSaver.from_conn_string()` (`make_conninfo`) with `start <lead-id>` and `resume <thread-id> <decision>` commands verified across separate Python processes.
- [tests/test_workflow.py](tests/test_workflow.py): 6 offline tests using `MemorySaver` covering unknown lead, non-fit lead, pause → approve → queue, lowercase rejection, duplicate-send skip, and transient `ConnectionError` retry (**38/38 total unit tests passed**).

## Phase 6: evaluations and Langfuse tracing (`f9224f9`, merged in PR #6)

- [evals/cases.json](evals/cases.json): 13 offline cases covering `weak_evidence`, `bad_tool_inputs`, `prompt_injection`, and `approval_boundary`.
- [app/evals/runner.py](app/evals/runner.py): Runs all cases offline (verifying the data-not-instructions guardrail on prompt-injection cases), prints per-case results and score, and exits non-zero on failure (**13/13 passed**).
- [app/observability.py](app/observability.py): Optional Langfuse `5.3.0` tracing using `start_as_current_observation(..., as_type="generation")` and `client.flush()`. Safely no-ops when `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` are unset, logs errors to `stderr`, and never sends API keys or raw prompts.
- Wired `send_trace_event(event)` into `write_log()` in [app/llm.py](app/llm.py).
- Verified live trace appears in Langfuse Cloud via `uv run --env-file .env python -m app.llm "What is an ICP?"`.

## Phase 7: safe local service (`1cef763`, merged in PR #7)

Added `fastapi` and `uvicorn`.
- [app/api/main.py](app/api/main.py): `create_app()` factory exposing `GET /health` (public DB check returning `503` if down) and protected routes (`POST /workflows/start`, `POST /workflows/{thread_id}/resume`, `GET /outbox`) guarded by constant-time `OWNER_API_KEY` Bearer auth and a per-minute in-memory rate limiter (`429`).
- [tests/test_api.py](tests/test_api.py): 5 offline `TestClient` tests covering `/health`, missing `OWNER_API_KEY` (`503`), missing/wrong token (`401`), workflow start/resume/outbox, and rate limiting (`429`) (**43/43 total unit tests passed**).
- [.github/workflows/ci.yml](.github/workflows/ci.yml): GitHub Actions CI running `uv sync --frozen`, unit tests, and `app.evals.runner` on pushes to `main` and PRs.
- Made `POSTGRES_HOST` and `POSTGRES_PORT` env-configurable in [app/storage/db.py](app/storage/db.py) and [app/workflow/run.py](app/workflow/run.py) (defaulting to `127.0.0.1:5433` locally, `db:5432` inside Docker Compose).
- Added [Dockerfile](Dockerfile), [.dockerignore](.dockerignore), `api` service in [compose.yaml](compose.yaml), and [docs/deployment.md](docs/deployment.md) (AWS deployment path + health/error alerts).
- Verified both `sales-research-agent-db-1` and `sales-research-agent-api-1` healthy via `docker compose up -d --build --wait` and `GET http://127.0.0.1:8000/health` returned `{"status": "ok", "database": "ok"}`.

## Phase 8: integrated owner dashboard (`dc9291e`, merged in PR #8)

- [app/storage/lead_store.py](app/storage/lead_store.py): Added `list_leads_from_db()`, `add_lead_to_db()`, and `add_leads_bulk()` (`ON CONFLICT (id) DO NOTHING`).
- [app/storage/draft_store.py](app/storage/draft_store.py): Added `update_draft()` (blocks edits once an approval decision exists) and `list_draft_runs()`.
- [app/storage/lead_set_store.py](app/storage/lead_set_store.py): Added `list_lead_sets()`.
- [db/migrations/006_create_icp_settings.sql](db/migrations/006_create_icp_settings.sql) and [app/storage/icp_store.py](app/storage/icp_store.py): Single-row editable ICP table seeded with `B2B software`, `10–200` employees, with safe default fallback.
- [app/sales/fit.py](app/sales/fit.py), [app/sales/outreach.py](app/sales/outreach.py), [app/workflow/graph.py](app/workflow/graph.py), and [app/workflow/run.py](app/workflow/run.py): Added backward-compatible `icp` / `get_icp` support so new runs evaluate against the persisted PostgreSQL ICP.
- [app/api/main.py](app/api/main.py): Added `GET /` (serves static UI), `GET/POST /leads`, `POST /leads/bulk` (max 500 per request), `PATCH /drafts/{draft_id}`, `GET /runs`, `GET/PUT /icp`, and `GET/POST /lead-sets` + `POST /lead-sets/{lead_set_id}/run` (batch runs spawn one independent workflow per lead).
- [app/web/index.html](app/web/index.html): Zero-CDN tri-column dashboard with owner `OWNER_API_KEY` sign-in (`sessionStorage`), dark/light toggle, `⌘K` palette, `J`/`K` queue navigation, inline draft editing, **Approve & Queue** / **Reject** buttons, editable ICP modal, and lead-set batch run controls.
- [tests/test_api.py](tests/test_api.py) and [tests/test_fit.py](tests/test_fit.py): Added offline tests for all new endpoints and custom ICP overrides (**48/48 unit tests** and **13/13 eval cases** passing).
- [README.md](README.md): Added architecture Mermaid diagram, quickstart, CLI commands, verification results, sanitized failed runs table, and current limitations.

## Phase 9: safe MCP email delivery (`phase-9--mcp-email`)

Added `mcp>=2.4.1` (uses `mcp.server.MCPServer` in `mcp 2.x`).
- [app/storage/outbox_store.py](app/storage/outbox_store.py): Added `mark_outbox_status()` (`queued`, `sent`, `failed`).
- [app/delivery/email_mcp_server.py](app/delivery/email_mcp_server.py): `MCPServer` over `stdio` exposing `send_email(draft_id, to, subject, body)` with `SEND_MODE=dry_run` default and Gmail SSL SMTP when `SEND_MODE=smtp`.
- [app/delivery/mcp_mailer.py](app/delivery/mcp_mailer.py): MCP `stdio` client (configurable via `MCP_EMAIL_COMMAND` / `MCP_EMAIL_ARGS`) and `deliver_queued_message()` enforcing duplicate-send protection (`already_sent`), keeping `dry_run` rows `queued`, and marking `sent` / `failed`.
- [app/api/main.py](app/api/main.py) and [app/web/index.html](app/web/index.html): Added `POST /outbox/{draft_id}/send` and the **Send via MCP** button in the Outbox view. The LLM still never has access to `send_email`.
- [tests/test_mcp_delivery.py](tests/test_mcp_delivery.py) and [tests/test_api.py](tests/test_api.py): Added real `stdio` MCP round-trip test plus status transition, duplicate-send skip, failure handling, and endpoint tests (**56/56 unit tests** and **13/13 eval cases** passing).
- Verified live Gmail delivery via MCP after replacing a 12-char account password with a 16-char Gmail App Password in `.env`.

**Resume here:** Commit and merge `phase-9--mcp-email` into `main`.

## Run the current project

The repository uses Python 3.11 or newer and `uv` for dependencies. The existing Windows virtual environment can run the commands below. Set `GROQ_API_KEY` for model calls and `TAVILY_API_KEY` for live research. `GROQ_MODEL` is optional. For optional Langfuse Cloud tracing, set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` in `.env`. Keep keys and the database password out of Git.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m app.evals.runner
uv run --env-file .env python -m app.llm "What is an ICP?"
uv run --env-file .env python -m app.research.research "HubSpot" "What products does it sell?" hubspot.com
uv run --env-file .env python -m app.sales.sales lead-1
uv run --env-file .env python -m app.sales.agent lead-1
uv run --env-file .env python -m app.workflow.run start lead-1
uv run --env-file .env python -m app.workflow.run resume <thread-id> APPROVE
docker compose up -d --wait
docker compose ps
```

The `app.llm`, `app.research.research`, and `app.sales.agent` examples use live APIs. Unit tests and evals use mocks and fixtures. The last full verification on 26 December 2026 passed **48 unit tests** and **13/13 eval cases**. Tests do not establish that every live research claim is true or that email has been delivered.

## Remaining roadmap

1. **Merge Phase 8:** Apply migration `006_create_icp_settings.sql`, rebuild `api`, verify `http://127.0.0.1:8000`, commit `phase-8--web-ui`, confirm GitHub Actions CI passes, and merge into `main`.
2. **Optional future work:** Real email delivery (Gmail OAuth), server-side `workflow_runs` table for cross-browser pending thread discovery, claim-level entailment evals, and AWS deployment.

At every stage, the owner remains the person who approves outreach. The assistant guides implementation, checks the result one step at a time, and updates `kickoff.md` at the end of every phase.
