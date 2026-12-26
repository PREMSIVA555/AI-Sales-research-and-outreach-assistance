# AI Sales Research & Outreach Assistant

An end-to-end Python system that researches companies with grounded citations, qualifies leads against an editable Ideal Customer Profile (ICP), drafts outreach, pauses for explicit human approval, and queues approved messages in PostgreSQL.

Built across 8 incremental phases — every phase tested offline, reviewed on its own branch, and merged via pull request.

## Architecture

```mermaid
flowchart LR
    UI["Owner Dashboard (app/web/index.html)"] --> API["FastAPI Service (app/api/main.py)\nBearer Auth · Rate Limit · /health"]
    API --> WF["LangGraph Workflow (app/workflow/)"]

    subgraph WF["Durable LangGraph Workflow"]
        L["lookup"] --> R["research (optional, retry=2)\nTavily + Groq + citations"]
        R --> Q["qualify\nEditable ICP rules"]
        L --> Q
        Q -- "fit" --> D["draft\nSave to Postgres"]
        Q -- "not_fit / unknown" --> STOP["Stop cleanly"]
        D --> A["approval\ninterrupt() pause/resume"]
        A -- "exact APPROVE" --> S["deliver\nDuplicate-safe outbox"]
        A -- "anything else" --> REJ["Record rejected"]
    end

    WF <--> DB[("PostgreSQL 17\nleads · lead_sets · icp_settings\ndrafts · approvals · outbox · checkpoints")]
    WF --> OBS["Observability\nlogs/requests.jsonl + optional Langfuse"]
```

## Safety & Design Principles

- **Application code decides what runs.** The model may request `get_lead`, never approval or sending.
- **Grounded research.** Answers must cite supplied `[web-N]` source IDs; weak or uncited evidence abstains with `"I don't know based on the available sources."`
- **Explicit human approval.** Only exact `"APPROVE"` (or the owner clicking **Approve & Queue** in the authenticated UI) queues a message. Lowercase `"approve"`, trailing spaces, or anything else records `"rejected"`.
- **Immutable reviewed drafts.** `update_draft()` blocks edits once an approval decision exists in `approval_decisions`.
- **Duplicate-send protection.** `outbox_messages` uses `draft_id` as primary key referencing `approval_decisions(draft_id)`, and `deliver_node` checks `get_outbox_message()` before queueing.
- **Secrets stay out of Git.** API keys, `POSTGRES_PASSWORD`, and `OWNER_API_KEY` live in `.env` (gitignored). Request logs and Langfuse traces never include keys or raw prompts.

## Project Layout

```text
app/
├── api/main.py            # FastAPI service, auth, rate limiting, static UI
├── delivery/              # MCP email server (dry_run / smtp) & stdio client
├── evals/runner.py        # 13-case offline safety/grounding evaluation runner
├── llm.py                 # Groq/OpenAI SDK wrapper with retries & JSONL logs
├── observability.py       # Optional Langfuse 5.3.0 tracing (safe no-op if unset)
├── research/              # Tavily search, source selection, grounded answers
├── sales/                 # ICP fit rules, outreach drafts, bounded tool agent
├── storage/               # PostgreSQL stores (leads, sets, ICP, drafts, approvals, outbox)
├── web/index.html         # Zero-CDN tri-column owner dashboard
└── workflow/              # LangGraph state, graph, Postgres checkpointer CLI
db/migrations/             # 001..006 SQL schema migrations
data/                      # Fictional offline fixtures
evals/cases.json           # Weak evidence, bad tool inputs, injection, approval cases
docs/deployment.md         # AWS App Runner/ECS + RDS + alerting notes
tests/                     # Offline unittest suite
```

## Quickstart (Local + Docker)

1. **Create `.env`** (gitignored):
   ```env
   POSTGRES_PASSWORD=<local-db-password>
   OWNER_API_KEY=<generate-random-token>
   GROQ_API_KEY=<groq-api-key>
   TAVILY_API_KEY=<tavily-api-key>
   # Optional MCP email delivery (dry_run by default; set smtp for Gmail App Password)
   SEND_MODE=dry_run
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=465
   SMTP_USER=<your-gmail-address>
   SMTP_PASSWORD=<gmail-app-password>
   # Optional external MCP server override:
   # MCP_EMAIL_COMMAND=npx
   # MCP_EMAIL_ARGS=-y @your/gmail-mcp-server
   # Optional Langfuse Cloud tracing:
   GROQ_MODEL=openai/gpt-oss-20b
   LANGFUSE_PUBLIC_KEY=<pk-lf-...>
   LANGFUSE_SECRET_KEY=<sk-lf-...>
   LANGFUSE_BASE_URL=https://cloud.langfuse.com
   ```
   Generate a local `OWNER_API_KEY`:
   ```powershell
   .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(24))"
   ```

2. **Start PostgreSQL and the API:**
   ```powershell
   docker compose up -d --build --wait
   ```

3. **Apply SQL migrations and seed fictional leads** (first-time setup):
   ```powershell
   Get-ChildItem db\migrations\*.sql | Sort-Object Name | ForEach-Object {
     Get-Content $_.FullName | docker compose exec -T db psql -U sales_agent -d sales_agent -v ON_ERROR_STOP=1
   }
   uv run --env-file .env python -m app.storage.seed_leads
   ```

4. **Open the Owner Dashboard:**
   Visit `http://127.0.0.1:8000` and sign in with your `OWNER_API_KEY` (stored only in `sessionStorage` for the current browser tab).
   - **Inbox:** Review paused runs, inspect research summary, edit drafts, and click **Approve & Queue** or **Reject** (`J`/`K` navigates the queue).
   - **Leads:** View/add leads, edit the **Active ICP**, save **Lead Sets**, and launch **Batch Runs** (`POST /lead-sets/{id}/run`).
   - **Outbox & Run History:** Inspect approved queued messages and persisted draft/decision history.

## CLI Commands

```powershell
# Offline unit tests & safety evals (no API keys or DB required)
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m app.evals.runner

# Live CLI entry points
uv run --env-file .env python -m app.llm "What is an ICP?"
uv run --env-file .env python -m app.research.research "HubSpot" "What products does it sell?" hubspot.com
uv run --env-file .env python -m app.sales.sales lead-1
uv run --env-file .env python -m app.sales.agent lead-1
uv run --env-file .env python -m app.workflow.run start lead-1
uv run --env-file .env python -m app.workflow.run resume <thread-id> APPROVE
uv run --env-file .env python -m app.delivery.mcp_mailer <draft-id>
```

## Verification & Eval Results

- **Unit tests:** `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` (CI runs on every push/PR via `.github/workflows/ci.yml`)
- **Safety eval suite (`app.evals.runner`):** `13/13` passing across:
  - `weak_evidence` (2/2): abstains on missing sources and uncited answers
  - `bad_tool_inputs` (4/4): rejects `send_email`, changed `lead_id`, malformed JSON, extra arguments
  - `prompt_injection` (2/2): rejects forged citations and verifies data-not-instructions guardrail
  - `approval_boundary` (5/5): rejects lowercase, trailing space, `yes`, empty; queues only exact `APPROVE`
- **Persistence:** Verified PostgreSQL row counts survive `docker compose restart db` and LangGraph checkpoints resume across separate processes.

## Sanitized Failed Runs & Lessons Learned

Real failures caught and fixed during development (no keys or private data included):

| Stage | Failure observed | Root cause & fix |
| --- | --- | --- |
| Phase 1 | HTTP `404` from Groq | Incorrect model name; defaulted `GROQ_MODEL` to `openai/gpt-oss-20b`. |
| Phase 2 | Irrelevant sweepstake page ranked for product query | Menu text contained product words; tightened `source_topic_words()` to rank title + URL path and added regression test. |
| Phase 2 | Valid citation rejected | Model returned decorative brackets `【web-1】`; normalized to `[web-1]` before validating IDs. |
| Phase 3 | HTTP `400` on unknown lead ID | `tool_choice="required"` conflicted with model asking for clarification; constrained prompt + selected `get_lead` explicitly. |
| Phase 5 | `ValueError: Branch 'after_lookup' already exists` | Duplicate conditional edge left during refactor; removed old edge. |
| Phase 5 | `RetryPolicy` did not retry `RuntimeError` | LangGraph's `default_retry_on` skips generic `RuntimeError` so bugs aren't retried; verified transient retry with `ConnectionError`. |
| Phase 6 | Zero traces in Langfuse Cloud | Langfuse `5.3.0` replaced `start_as_current_span` with `start_as_current_observation`, and short CLI scripts exited without `client.flush()`; switched API, added `flush()`, and logged errors to `stderr`. |
| Phase 7 | `services.db.api false schema` | YAML indentation placed `api:` inside `db:`; unindented to top-level under `services:`. |

## Current Limitations

- **Outbox + optional MCP email delivery:** Approved messages stay `status = 'queued'` until you click **Send via MCP** (or run `app.delivery.mcp_mailer`). `SEND_MODE` defaults to `dry_run` (safe no-send check); set `SEND_MODE=smtp` with a Gmail App Password (or override `MCP_EMAIL_COMMAND` / `MCP_EMAIL_ARGS` for an external MCP server) to send real emails. The LLM still never has access to `send_email`.
- **Browser pending-thread cache:** Runs paused from the web UI store their `thread_id` and `research_summary` in browser `localStorage`; runs started from the CLI still pause safely in PostgreSQL and resume via CLI.
- **Single-process rate limit:** In-memory sliding window per client; use Redis or API Gateway for multi-replica deployments.
- **Citation check scope:** Validates cited source IDs exist in the provided excerpts, not full claim-level entailment.
- **Offline evals:** Use mocked model outputs; live model-graded evals can be layered on later.

See [docs/deployment.md](docs/deployment.md) for the AWS deployment path and alerting plan, and [kickoff.md](kickoff.md) for the full phase-by-phase build log.
