import asyncio
import json
import os
import shlex
import sys
from collections.abc import Callable

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.storage.outbox_store import (
    get_outbox_message as default_get_outbox_message,
    mark_outbox_status as default_mark_outbox_status,
)

_PASSTHROUGH_ENV = (
    "PATH",
    "SYSTEMROOT",
    "WINDIR",
    "PATHEXT",
    "PYTHONUTF8",
    "SEND_MODE",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USER",
    "SMTP_PASSWORD",
    "SMTP_FROM",
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "POSTGRES_PASSWORD",
)


def _server_params(
    command: str | None = None,
    args: list[str] | None = None,
    extra_env: dict[str, str] | None = None,
) -> StdioServerParameters:
    resolved_command = command or os.getenv("MCP_EMAIL_COMMAND") or sys.executable
    if args is not None:
        resolved_args = args
    elif os.getenv("MCP_EMAIL_ARGS"):
        resolved_args = shlex.split(os.getenv("MCP_EMAIL_ARGS", ""))
    else:
        resolved_args = ["-m", "app.delivery.email_mcp_server"]

    env = {key: os.environ[key] for key in _PASSTHROUGH_ENV if key in os.environ}
    if extra_env:
        env.update(extra_env)

    return StdioServerParameters(
        command=resolved_command,
        args=resolved_args,
        env=env,
    )


def _extract_tool_payload(result) -> dict:
    if getattr(result, "isError", False):
        texts = [getattr(item, "text", "") for item in getattr(result, "content", [])]
        return {
            "ok": False,
            "error": " ".join(t for t in texts if t) or "MCP tool returned an error.",
        }

    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        return structured

    content = getattr(result, "content", []) or []
    for item in content:
        text = getattr(item, "text", None)
        if not text:
            continue
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return {"ok": True, "raw": text}

    return {"ok": False, "error": "Empty MCP tool response."}


async def _call_send_email_async(
    draft_id: str,
    *,
    command: str | None = None,
    args: list[str] | None = None,
    extra_env: dict[str, str] | None = None,
) -> dict:
    params = _server_params(command=command, args=args, extra_env=extra_env)
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool("send_email", {"draft_id": draft_id})
            return _extract_tool_payload(result)


def send_via_mcp(
    draft_id: str,
    *,
    command: str | None = None,
    args: list[str] | None = None,
    extra_env: dict[str, str] | None = None,
) -> dict:
    return asyncio.run(
        _call_send_email_async(
            draft_id,
            command=command,
            args=args,
            extra_env=extra_env,
        )
    )


def _safe_mark_status(
    mark_fn: Callable[..., dict | None],
    draft_id: str,
    status: str,
    *,
    last_error: str | None = None,
    delivery_mode: str | None = None,
) -> None:
    try:
        mark_fn(draft_id, status, last_error=last_error, delivery_mode=delivery_mode)
    except TypeError:
        mark_fn(draft_id, status)


def deliver_queued_message(
    draft_id: str,
    *,
    get_outbox_message: Callable[[str], dict | None] = default_get_outbox_message,
    mark_outbox_status: Callable[..., dict | None] = default_mark_outbox_status,
    mailer: Callable[..., dict] = send_via_mcp,
) -> dict:
    message = get_outbox_message(draft_id)
    if message is None:
        raise ValueError("Outbox message not found.")

    if message["status"] == "sent":
        return {"draft_id": draft_id, "status": "already_sent", "mode": "none"}

    if message["status"] == "dry_run":
        return {"draft_id": draft_id, "status": "dry_run", "mode": "dry_run"}

    if message["status"] not in {"queued", "failed"}:
        raise ValueError(f"Cannot deliver message with status: {message['status']}")

    try:
        result = mailer(draft_id=message["draft_id"])
    except Exception as error:
        err_text = f"{type(error).__name__}: {error}"
        _safe_mark_status(mark_outbox_status, draft_id, "failed", last_error=err_text)
        return {
            "draft_id": draft_id,
            "status": "failed",
            "error": err_text,
        }

    if not result.get("ok"):
        err_text = result.get("error", "MCP delivery failed.")
        _safe_mark_status(
            mark_outbox_status,
            draft_id,
            "failed",
            last_error=err_text,
            delivery_mode=result.get("mode"),
        )
        return {
            "draft_id": draft_id,
            "status": "failed",
            "mode": result.get("mode"),
            "error": err_text,
        }

    mode = result.get("mode", "dry_run")
    if mode == "dry_run":
        _safe_mark_status(
            mark_outbox_status,
            draft_id,
            "dry_run",
            last_error=None,
            delivery_mode="dry_run",
        )
        return {
            "draft_id": draft_id,
            "status": "dry_run",
            "mode": "dry_run",
            "message": "Dry-run verified via MCP (no live email sent). Set SEND_MODE=smtp for live sending.",
        }

    if result.get("status") == "already_sent":
        return {"draft_id": draft_id, "status": "already_sent", "mode": "none"}

    _safe_mark_status(
        mark_outbox_status,
        draft_id,
        "sent",
        last_error=None,
        delivery_mode=mode,
    )
    return {
        "draft_id": draft_id,
        "status": "sent",
        "mode": mode,
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m app.delivery.mcp_mailer <draft-id>")
    print(json.dumps(deliver_queued_message(sys.argv[1]), indent=2))
