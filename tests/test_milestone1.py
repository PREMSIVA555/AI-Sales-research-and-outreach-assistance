import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from openai import APITimeoutError, RateLimitError

from app import llm
from app.api.main import create_app
from app.storage.activity_store import _sanitize_details
from app.workflow.run import record_workflow_result


class Milestone1LlmTests(unittest.TestCase):
    def setUp(self) -> None:
        llm.clear_client_cache()
        self.addCleanup(llm.clear_client_cache)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        file_patch = patch.object(llm, "__file__", str(self.folder / "app" / "llm.py"))
        env_patch = patch.dict(os.environ, {"GROQ_API_KEY": "test-only", "GROQ_MODEL": "openai/gpt-oss-20b"})
        client_patch = patch.object(llm, "OpenAI")
        for p in (file_patch, env_patch):
            p.start()
            self.addCleanup(p.stop)
        self.client_mock = client_patch.start()
        self.addCleanup(client_patch.stop)
        self.create = self.client_mock.return_value.responses.create

    def _read_last_log(self) -> dict:
        log_file = self.folder / "logs" / "requests.jsonl"
        lines = log_file.read_text(encoding="utf-8").strip().splitlines()
        return json.loads(lines[-1])

    def test_missing_api_key_raises_config_error(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(llm.LLMConfigError):
                llm.ask_model("Hello")

    def test_typed_errors_and_client_reuse_and_cost_log(self) -> None:
        self.create.return_value = SimpleNamespace(
            _request_id="req_1",
            status="completed",
            output_text="Grounded result",
            usage=SimpleNamespace(input_tokens=1000, output_tokens=500),
        )
        with redirect_stderr(io.StringIO()):
            out1 = llm.ask_model(
                "Q1",
                trace_context={"thread_id": "t-1", "node_name": "research", "lead_id": "lead-1"},
            )
            out2 = llm.ask_model("Q2")

        self.assertEqual(out1, "Grounded result")
        self.assertEqual(out2, "Grounded result")
        self.assertEqual(self.client_mock.call_count, 1)

        log_lines = (self.folder / "logs" / "requests.jsonl").read_text(encoding="utf-8").strip().splitlines()
        first = json.loads(log_lines[0])
        self.assertEqual(first["thread_id"], "t-1")
        self.assertEqual(first["node_name"], "research")
        self.assertEqual(first["estimated_cost_usd"], 0.00035)

        req = httpx.Request("POST", "https://api.groq.com/openai/v1/responses")
        self.create.side_effect = APITimeoutError(request=req)
        with redirect_stderr(io.StringIO()), self.assertRaises(llm.LLMTimeoutError):
            llm.ask_model("Q3")
        self.assertEqual(self._read_last_log()["outcome"], "timeout")

        resp = httpx.Response(429, request=req, headers={"x-request-id": "req_429"})
        self.create.side_effect = RateLimitError("Too many requests", response=resp, body=None)
        with redirect_stderr(io.StringIO()), self.assertRaises(llm.LLMRateLimitError):
            llm.ask_model("Q4")
        self.assertEqual(self._read_last_log()["outcome"], "rate_limit")

        self.create.side_effect = None
        self.create.return_value = SimpleNamespace(
            _request_id="req_inc",
            status="incomplete",
            output_text="Cut off",
            usage=None,
        )
        with redirect_stderr(io.StringIO()), self.assertRaises(llm.LLMIncompleteError):
            llm.ask_model("Q5")
        self.assertEqual(self._read_last_log()["outcome"], "incomplete")


class Milestone1ApiAndActivityTests(unittest.TestCase):
    def test_sanitize_details_strips_secrets(self) -> None:
        cleaned = _sanitize_details(
            {
                "status": "failed",
                "api_key": "sk-123",
                "SMTP_PASSWORD": "pw",
                "authorization": "Bearer x",
                "error": "Connection timed out",
            }
        )
        self.assertEqual(cleaned, {"status": "failed", "error": "Connection timed out"})

    def test_record_workflow_result_tracks_pause_and_failure(self) -> None:
        interrupt_val = SimpleNamespace(value={"draft_id": "d-1"})
        with (
            patch("app.workflow.run.safe_upsert_workflow_run") as upsert,
            patch("app.workflow.run.safe_record_activity") as activity,
        ):
            record_workflow_result(
                "t-1",
                "lead-1",
                {"__interrupt__": [interrupt_val], "research_summary": "Hiring AI engineers."},
                question="Are they hiring AI?",
                source="cli",
            )
            upsert.assert_called_once()
            self.assertEqual(upsert.call_args.args[2], "awaiting_approval")
            self.assertEqual(activity.call_args.args[0], "run_paused")

        with (
            patch("app.workflow.run.safe_upsert_workflow_run") as upsert,
            patch("app.workflow.run.safe_record_activity") as activity,
        ):
            record_workflow_result(
                "t-2",
                "lead-2",
                {"status": "not_found", "error": "Unknown lead ID: lead-2"},
                source="api",
            )
            self.assertEqual(upsert.call_args.args[2], "not_found")
            self.assertEqual(activity.call_args.args[0], "run_failed")
            self.assertEqual(activity.call_args.kwargs["level"], "error")

    def test_run_detail_activity_icp_description_and_llm_error_mapping(self) -> None:
        recorded: list[dict] = []

        def log_activity(event_type: str, message: str, **kwargs) -> dict:
            entry = {"event_type": event_type, "message": message, **kwargs}
            recorded.append(entry)
            return entry

        def save_icp(industry: str, min_emp: int, max_emp: int, description: str | None = None) -> dict:
            return {
                "industry": industry,
                "min_employees": min_emp,
                "max_employees": max_emp,
                "description": description or "",
            }

        def start_workflow(lead_id: str, question: str | None) -> dict:
            if lead_id == "timeout":
                raise llm.LLMTimeoutError("Provider timed out.")
            if lead_id == "limit":
                raise llm.LLMRateLimitError("Rate limit hit.")
            if lead_id == "provider":
                raise llm.LLMProviderError("HTTP 500.")
            return {"thread_id": "t-ok", "status": "awaiting_approval"}

        app = create_app(
            get_run=lambda tid: {"thread_id": tid, "status": "awaiting_approval"} if tid == "t-1" else None,
            list_thread_events=lambda tid: [{"id": 1, "thread_id": tid, "event_type": "run_paused", "level": "info"}],
            list_activity=lambda limit=100, level=None, thread_id=None, lead_id=None: (
                (_ for _ in ()).throw(ValueError("invalid level"))
                if level == "bogus"
                else [{"id": 1, "level": level or "info", "event_type": "run_started"}]
            ),
            log_activity=log_activity,
            save_icp=save_icp,
            start_workflow=start_workflow,
            edit_draft=lambda draft_id, subject, body: {"id": draft_id, "subject": subject, "body": body},
            resume_workflow=lambda tid, decision: {"thread_id": tid, "status": "queued"},
        )
        client = TestClient(app)
        headers = {"Authorization": "Bearer secret-123"}

        with patch.dict(os.environ, {"OWNER_API_KEY": "secret-123"}):
            ok = client.get("/runs/t-1", headers=headers)
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(len(ok.json()["events"]), 1)

            self.assertEqual(client.get("/runs/missing", headers=headers).status_code, 404)

            act = client.get("/activity?level=error", headers=headers)
            self.assertEqual(act.status_code, 200)
            self.assertEqual(act.json()["events"][0]["level"], "error")
            self.assertEqual(client.get("/activity?level=bogus", headers=headers).status_code, 422)

            icp = client.put(
                "/icp",
                json={
                    "industry": "B2B software",
                    "min_employees": 200,
                    "max_employees": 5000,
                    "description": "CEOs and CTOs at companies hiring AI engineers.",
                },
                headers=headers,
            )
            self.assertEqual(icp.status_code, 200)
            self.assertEqual(icp.json()["icp"]["description"], "CEOs and CTOs at companies hiring AI engineers.")

            self.assertEqual(client.post("/workflows/start", json={"lead_id": "timeout"}, headers=headers).status_code, 504)
            self.assertEqual(client.post("/workflows/start", json={"lead_id": "limit"}, headers=headers).status_code, 429)
            self.assertEqual(client.post("/workflows/start", json={"lead_id": "provider"}, headers=headers).status_code, 502)

            client.patch("/drafts/d-1", json={"subject": "Hi", "body": "Body"}, headers=headers)
            client.post("/workflows/t-1/resume", json={"decision": "APPROVE"}, headers=headers)

        event_types = [e["event_type"] for e in recorded]
        self.assertIn("icp_updated", event_types)
        self.assertIn("draft_edited", event_types)
        self.assertIn("approval_approved", event_types)


if __name__ == "__main__":
    unittest.main()
