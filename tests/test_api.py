import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.main import create_app


class ApiTests(unittest.TestCase):
    def make_client(self, *, db_ok: bool = True, rate_limit: int = 30) -> TestClient:
        app = create_app(
            check_db=lambda: db_ok,
            list_outbox=lambda: [{"draft_id": "d-1", "status": "queued"}],
            start_workflow=lambda lead_id, question: {
                "thread_id": "t-123",
                "status": "awaiting_approval",
                "approval": {"lead_id": lead_id, "question": question},
            },
            resume_workflow=lambda thread_id, decision: {
                "thread_id": thread_id,
                "status": "queued" if decision == "APPROVE" else "rejected",
            },
            rate_limit_per_minute=rate_limit,
        )
        return TestClient(app)

    def test_health_ok_and_db_down(self):
        self.assertEqual(self.make_client(db_ok=True).get("/health").status_code, 200)
        self.assertEqual(self.make_client(db_ok=False).get("/health").status_code, 503)

    def test_missing_owner_key_returns_503(self):
        with patch.dict(os.environ, {}, clear=True):
            res = self.make_client().get(
                "/outbox", headers={"Authorization": "Bearer any"}
            )
        self.assertEqual(res.status_code, 503)

    def test_missing_or_wrong_token_returns_401(self):
        with patch.dict(os.environ, {"OWNER_API_KEY": "secret-123"}):
            client = self.make_client()
            self.assertEqual(client.get("/outbox").status_code, 401)
            self.assertEqual(
                client.get("/outbox", headers={"Authorization": "Bearer wrong"}).status_code,
                401,
            )

    def test_start_resume_and_outbox_with_valid_token(self):
        headers = {"Authorization": "Bearer secret-123"}
        with patch.dict(os.environ, {"OWNER_API_KEY": "secret-123"}):
            client = self.make_client()

            started = client.post(
                "/workflows/start",
                json={"lead_id": "lead-1", "question": "What does it sell?"},
                headers=headers,
            )
            self.assertEqual(started.status_code, 200)
            self.assertEqual(started.json()["status"], "awaiting_approval")

            resumed = client.post(
                "/workflows/t-123/resume",
                json={"decision": "APPROVE"},
                headers=headers,
            )
            self.assertEqual(resumed.status_code, 200)
            self.assertEqual(resumed.json()["status"], "queued")

            outbox = client.get("/outbox", headers=headers)
            self.assertEqual(outbox.status_code, 200)
            self.assertEqual(len(outbox.json()["messages"]), 1)

    def test_rate_limit_returns_429(self):
        headers = {"Authorization": "Bearer secret-123"}
        with patch.dict(os.environ, {"OWNER_API_KEY": "secret-123"}):
            client = self.make_client(rate_limit=2)
            self.assertEqual(client.get("/outbox", headers=headers).status_code, 200)
            self.assertEqual(client.get("/outbox", headers=headers).status_code, 200)
            self.assertEqual(client.get("/outbox", headers=headers).status_code, 429)


if __name__ == "__main__":
    unittest.main()