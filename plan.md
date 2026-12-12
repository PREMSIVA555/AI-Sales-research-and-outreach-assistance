# Eight-stage sales research and outreach agent

## How we will build it

We will build one Python project together, one stage at a time. I will show complete, explained examples; you will decide when to implement each step. We will review and test each stage before its Git commit. The first version runs on your computer. AWS deployment comes later.

| Commit | Stage | Done when |
| --- | --- | --- |
| 1 | Model call | An OpenAI research assistant handles timeouts, rate limits, cut-off answers, and retries, with a request log that shows what happened. |
| 2 | Grounded research | It searches company information, cites sources, and says "I don't know" when evidence is insufficient. Start with text search; add PostgreSQL vector search only if needed. |
| 3 | Bounded tools | It looks up leads, checks fit, drafts outreach, and sends only after explicit approval. Code validates every proposed action. |
| 4 | Persistent state | PostgreSQL remembers leads, selected sets, drafts, approvals, and messages across restarts. |
| 5 | Durable workflow | LangGraph runs research -> qualify -> draft -> approval -> send, resumes after interruption, and prevents duplicate sends. |
| 6 | Evals and tracing | Tests cover weak information, bad tool inputs, and prompt injection. Langfuse traces show failures, speed, and cost. |
| 7 | Safe local service | FastAPI adds owner login, permissions, and limits. Docker Compose runs it locally; GitHub Actions checks changes; health and error alerts are configured. Document a later AWS deployment. |
| 8 | Integrated portfolio demo | A small dashboard lets the owner enter companies, inspect evidence, edit drafts, approve sends, and review run history. The repo includes architecture, tests, eval results, and sanitized failed traces. |

## Start with commit 1: model call

1. Set up the Python project and a command-line entry point.
2. Make one OpenAI SDK call for a research question and display the answer.
3. Add bounded retries for timeouts and rate limits, and detect incomplete responses.
4. Log a request ID, outcome, latency, token usage, and errors without logging secrets.
5. Test the success and failure paths with mocked responses, then run one live call when an API key is available.
6. Review the result together before making the first commit.

## Working defaults

- Use an editable ideal customer profile in later stages.
- Use offline fixtures for repeatable demos and tests. Live research will use a configurable web search API.
- Keep email in a local outbox until Gmail OAuth is configured; every send still requires approval.
- Start with a single owner account. Expand to multiple users only when needed.
- Run locally first and prepare an AWS deployment path later.
