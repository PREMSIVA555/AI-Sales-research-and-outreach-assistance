import os
import smtplib
from collections.abc import Callable
from email.message import EmailMessage

from mcp.server import MCPServer
from psycopg.rows import dict_row

from app.storage.db import connect_db

server = MCPServer("sales-email-mcp")


def _send_via_smtp(to: str, subject: str, body: str) -> None:
    host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    port = int(os.getenv("SMTP_PORT", "465"))
    user = os.getenv("SMTP_USER")
    password = os.getenv("SMTP_PASSWORD")
    sender = os.getenv("SMTP_FROM") or user

    if not user or not password:
        raise RuntimeError("Set SMTP_USER and SMTP_PASSWORD before sending live email.")

    message = EmailMessage()
    message["From"] = sender
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    with smtplib.SMTP_SSL(host, port, timeout=15) as smtp:
        smtp.login(user, password)
        smtp.send_message(message)


def _claim_approved_message(draft_id: str) -> tuple[dict | None, str | None]:
    """Verify approval in Postgres and atomically claim an outbox message for delivery."""
    if not os.getenv("POSTGRES_PASSWORD"):
        raise RuntimeError("POSTGRES_PASSWORD is not configured for MCP server.")
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE outbox_messages o
                SET status = 'sending',
                    attempts = o.attempts + 1,
                    updated_at = now()
                FROM approval_decisions a
                WHERE o.draft_id = %s::uuid
                  AND a.draft_id = o.draft_id
                  AND a.decision = 'approved'
                  AND o.status IN ('queued', 'failed')
                RETURNING o.draft_id::text AS draft_id,
                          o.recipient AS "to",
                          o.subject,
                          o.body
                """,
                (draft_id,),
            )
            claimed = cursor.fetchone()
            if claimed is not None:
                return claimed, None

            cursor.execute(
                """
                SELECT o.status, a.decision
                FROM outbox_messages o
                LEFT JOIN approval_decisions a ON a.draft_id = o.draft_id
                WHERE o.draft_id = %s::uuid
                """,
                (draft_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None, "missing"
            if row["decision"] != "approved":
                return None, "not_approved"
            return None, row["status"]


def _finalize_message(
    draft_id: str,
    status: str,
    *,
    delivery_mode: str,
    last_error: str | None = None,
) -> None:
    with connect_db() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE outbox_messages
                SET status = %s,
                    delivery_mode = %s,
                    last_error = %s,
                    sent_at = CASE WHEN %s = 'sent' THEN now() ELSE sent_at END,
                    updated_at = now()
                WHERE draft_id = %s::uuid
                """,
                (status, delivery_mode, last_error, status, draft_id),
            )


def execute_send_email(
    draft_id: str,
    *,
    claim_fn: Callable[[str], tuple[dict | None, str | None]] = _claim_approved_message,
    finalize_fn: Callable[..., None] = _finalize_message,
    smtp_fn: Callable[[str, str, str], None] = _send_via_smtp,
    mode: str | None = None,
) -> dict:
    clean_id = (draft_id or "").strip()
    if not clean_id:
        return {"ok": False, "error": "draft_id is required."}

    resolved_mode = (mode if mode is not None else os.getenv("SEND_MODE", "dry_run")).strip().lower()
    if resolved_mode not in {"dry_run", "smtp"}:
        return {"ok": False, "error": f"Unsupported SEND_MODE: {resolved_mode}"}

    try:
        claimed, reason = claim_fn(clean_id)
    except Exception as error:
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}

    if claimed is None:
        if reason in {"sent", "dry_run"}:
            return {
                "ok": True,
                "mode": "none" if reason == "sent" else "dry_run",
                "status": "already_sent" if reason == "sent" else "dry_run",
                "draft_id": clean_id,
            }
        if reason == "sending":
            return {"ok": False, "error": "Message is already being sent."}
        if reason == "not_approved":
            return {"ok": False, "error": "Draft is not explicitly approved."}
        return {"ok": False, "error": "Approved outbox message not found."}

    if resolved_mode == "dry_run":
        finalize_fn(clean_id, "dry_run", delivery_mode="dry_run", last_error=None)
        return {
            "ok": True,
            "mode": "dry_run",
            "status": "dry_run",
            "draft_id": claimed["draft_id"],
            "to": claimed["to"],
        }

    try:
        smtp_fn(claimed["to"], claimed["subject"], claimed["body"])
    except Exception as error:
        err_text = f"{type(error).__name__}: {error}"
        finalize_fn(clean_id, "failed", delivery_mode="smtp", last_error=err_text)
        return {"ok": False, "mode": "smtp", "status": "failed", "error": err_text}

    finalize_fn(clean_id, "sent", delivery_mode="smtp", last_error=None)
    return {
        "ok": True,
        "mode": "smtp",
        "status": "sent",
        "draft_id": claimed["draft_id"],
        "to": claimed["to"],
    }


@server.tool()
def send_email(draft_id: str) -> dict:
    """Verify approval in Postgres, load the canonical draft, and deliver it."""
    return execute_send_email(draft_id)


if __name__ == "__main__":
    server.run(transport="stdio")
