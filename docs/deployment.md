# Deployment & Alerting Guide (AWS Path)

The project currently runs locally via Docker Compose (`db` + `api`).

## Local run
1. Ensure `.env` defines `POSTGRES_PASSWORD`, `OWNER_API_KEY`, `GROQ_API_KEY`, and optionally `TAVILY_API_KEY`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`.
2. Start services: `docker compose up -d --build --wait`
3. Verify health: `curl http://127.0.0.1:8000/health`

## Later AWS deployment
- **Compute:** Run the `Dockerfile` on AWS App Runner or ECS Fargate behind an HTTPS load balancer.
- **Database:** Replace the local PostgreSQL container with Amazon RDS for PostgreSQL 17 (private subnet, automated backups, encrypted storage).
- **Secrets:** Store `POSTGRES_PASSWORD`, `OWNER_API_KEY`, `GROQ_API_KEY`, `TAVILY_API_KEY`, and Langfuse keys in AWS Secrets Manager (never in the image or repo).
- **Migrations:** Run SQL files in `db/migrations/` as a one-off deploy task before shifting traffic.

## Health & error alerts
- **Liveness / readiness:** Monitor `GET /health` every 30–60s (returns `503` if PostgreSQL is unreachable).
- **Operational alerts:**
  - Alert on 3 consecutive `/health` failures or elevated HTTP `5xx` / `429` rates (CloudWatch Alarms).
  - Track LLM failure rates (`timeout`, `rate_limit`, `api_error`) and latency spikes via Langfuse traces and `logs/requests.jsonl`.