import os
import threading
import time
from collections.abc import Callable

from app.delivery.mcp_mailer import deliver_queued_message as default_deliver
from app.storage.activity_store import safe_record_activity as default_log_activity
from app.storage.outbox_store import (
    get_next_queued_outbox_message as default_get_next_queued,
)


class OutboxWorker:
    """Sequential FIFO background sender for approved outbox messages."""

    def __init__(
        self,
        *,
        get_next_queued: Callable[[], dict | None] = default_get_next_queued,
        deliver: Callable[[str], dict] = default_deliver,
        log_activity: Callable[..., dict | None] = default_log_activity,
        interval_sec: float | None = None,
        max_consecutive_failures: int | None = None,
    ) -> None:
        self._get_next_queued = get_next_queued
        self._deliver = deliver
        self._log_activity = log_activity
        self._interval_sec = (
            interval_sec
            if interval_sec is not None
            else float(os.getenv("OUTBOX_SEND_INTERVAL_SEC", "3"))
        )
        self._max_failures = (
            max_consecutive_failures
            if max_consecutive_failures is not None
            else int(os.getenv("OUTBOX_MAX_CONSECUTIVE_FAILURES", "3"))
        )
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._paused = False
        self._pause_reason: str | None = None
        self._consecutive_failures = 0
        self._sending_draft_id: str | None = None
        self._last_result: dict | None = None

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="outbox-fifo-worker",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)

    def pause(self, reason: str = "Paused manually.") -> dict:
        with self._lock:
            self._paused = True
            self._pause_reason = reason
        self._log_activity("outbox_paused", f"Auto-send paused: {reason}", level="warn")
        return self.get_status()

    def resume(self) -> dict:
        with self._lock:
            self._paused = False
            self._pause_reason = None
            self._consecutive_failures = 0
        self._log_activity("outbox_resumed", "Auto-send resumed.")
        return self.get_status()

    def get_status(self) -> dict:
        with self._lock:
            return {
                "running": bool(self._thread is not None and self._thread.is_alive()),
                "paused": self._paused,
                "pause_reason": self._pause_reason,
                "mode": os.getenv("SEND_MODE", "dry_run").strip().lower(),
                "interval_sec": self._interval_sec,
                "consecutive_failures": self._consecutive_failures,
                "max_consecutive_failures": self._max_failures,
                "sending_draft_id": self._sending_draft_id,
                "last_result": self._last_result,
            }

    def process_one(self) -> dict | None:
        with self._lock:
            if self._paused:
                return None

        message = self._get_next_queued()
        if message is None:
            return None

        draft_id = message["draft_id"]
        with self._lock:
            self._sending_draft_id = draft_id

        try:
            result = self._deliver(draft_id)
        except Exception as error:
            result = {
                "draft_id": draft_id,
                "status": "failed",
                "error": f"{type(error).__name__}: {error}",
            }
        finally:
            with self._lock:
                self._sending_draft_id = None
                self._last_result = result

        status = result.get("status")
        if status == "failed":
            with self._lock:
                self._consecutive_failures += 1
                trip = self._consecutive_failures >= self._max_failures
                if trip:
                    self._paused = True
                    self._pause_reason = (
                        f"Auto-paused after {self._consecutive_failures} consecutive failures."
                    )
            self._log_activity(
                "email_failed",
                f"Auto-send failed for {message.get('to', draft_id)}: {result.get('error', 'unknown error')}",
                level="error",
                draft_id=draft_id,
                lead_id=message.get("lead_id"),
                details=result,
            )
            if trip:
                self._log_activity(
                    "outbox_paused_circuit_breaker",
                    self._pause_reason or "Auto-send paused by circuit breaker.",
                    level="error",
                    draft_id=draft_id,
                )
        else:
            with self._lock:
                self._consecutive_failures = 0
            event_type = "email_dry_run" if status == "dry_run" else "email_sent"
            msg = (
                f"Dry-run checked email to {message.get('to', draft_id)} (no live email sent)."
                if status == "dry_run"
                else f"Email sent to {message.get('to', draft_id)}."
            )
            self._log_activity(
                event_type,
                msg,
                draft_id=draft_id,
                lead_id=message.get("lead_id"),
                details=result,
            )

        return result

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                processed = self.process_one()
            except Exception as error:
                self._log_activity(
                    "outbox_worker_error",
                    f"Outbox worker error: {type(error).__name__}: {error}",
                    level="error",
                )
                processed = None
            wait_sec = self._interval_sec if processed is not None else max(self._interval_sec, 2.0)
            self._stop_event.wait(timeout=wait_sec)
            # Keep loop responsive while checking stop_event.
            time.sleep(0)
