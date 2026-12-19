# Kickoff: AI sales research and outreach assistant

Last updated: 16 December 2026. This document records what we have built and verified so far. For the full eight-phase roadmap, see [plan.md](plan.md).

## What we are building

One Python project grows from a reliable model call into a sales research and outreach system. The intended flow is: research a company, decide whether a lead fits an ideal customer profile (ICP), prepare a message, wait for the owner's approval, and then deliver it. Each phase builds on the previous one and has its own feature commit and pull request.

Today, Phases 1–3 are merged into `main`. Phase 4 is in progress on `phase-4--persistent-state`.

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
| 4. Persistent state | Not committed | Started | PostgreSQL is healthy, two fictional leads are seeded, and `sales.py` now reads them from the database. The agent and remaining records are pending. |
| 5–8 | Not started | Planned | Durable workflow, evaluations and tracing, safe service and deployment, integrated portfolio demo. |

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

**Resume here:** The Phase 4 files are uncommitted. Leads, drafts, and approval decisions now have database storage. `sales.py` still needs to call `record_decision()` after the approval prompt, and queued messages still exist only for the current process. Next, connect the decision store to `sales.py`, then persist the outbox. Store selected lead sets and verify persistence across an application restart.

## Run the current project

The repository uses Python 3.11 or newer and `uv` for dependencies. The existing Windows virtual environment can run the commands below. Set `GROQ_API_KEY` for model calls and `TAVILY_API_KEY` for live research. `GROQ_MODEL` is optional. Keep keys and the database password out of Git.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe main.py "What is an ICP?"
.\.venv\Scripts\python.exe research.py "HubSpot" "What products does it sell?" hubspot.com
.\.venv\Scripts\python.exe sales.py lead-1
.\.venv\Scripts\python.exe agent.py lead-1
docker compose up -d --wait
docker compose ps
```

The `main.py`, `research.py`, and `agent.py` examples use live APIs. Tests use mocks and fixtures. The last full test run on 16 December 2026 completed **32 tests successfully**. Tests do not establish that every live research claim is true or that email has been delivered.

## Remaining roadmap

1. **Finish Phase 4:** Store leads, lead sets, drafts, approvals, and messages in PostgreSQL. Read them back after restarting the app.
2. **Phase 5:** Make the research → qualify → draft → approve → deliver workflow durable, with pause and resume, bounded retries, and duplicate-send protection.
3. **Phase 6:** Build an evaluation set with weak evidence, bad tool arguments, and prompt injection. Add tracing, latency, and cost measurements.
4. **Phase 7:** Add a FastAPI service with owner login, permissions, limits, packaging, CI, and operational alerts.
5. **Phase 8:** Present the complete system through a small dashboard, documentation, test and evaluation results, and sanitized failed runs.

At every stage, the owner remains the person who approves outreach. The assistant guides implementation and checks the result one step at a time.
