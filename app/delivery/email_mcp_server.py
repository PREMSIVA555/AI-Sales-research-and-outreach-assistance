import os
import smtplib
from email.message import EmailMessage

from mcp.server import MCPServer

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


@server.tool()
def send_email(draft_id: str, to: str, subject: str, body: str) -> dict:
    """Send an approved outreach email (dry_run by default; smtp when SEND_MODE=smtp)."""
    if not draft_id.strip() or not to.strip() or not subject.strip() or not body.strip():
        return {"ok": False, "error": "draft_id, to, subject, and body are required."}

    mode = os.getenv("SEND_MODE", "dry_run").strip().lower()
    if mode == "dry_run":
        return {"ok": True, "mode": "dry_run", "draft_id": draft_id, "to": to}

    if mode != "smtp":
        return {"ok": False, "error": f"Unsupported SEND_MODE: {mode}"}

    try:
        _send_via_smtp(to, subject, body)
        return {"ok": True, "mode": "smtp", "draft_id": draft_id, "to": to}
    except Exception as error:
        return {"ok": False, "mode": "smtp", "error": f"{type(error).__name__}: {error}"}


if __name__ == "__main__":
    server.run(transport="stdio")
