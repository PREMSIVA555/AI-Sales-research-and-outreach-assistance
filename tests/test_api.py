import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.main import create_app


class ApiTests(unittest.TestCase):
    def make_client(self, *, db_ok: bool = True, rate_limit: int = 30) -> TestClient:
        self.icp = {"industry": "B2B software", "min_employees": 10, "max_employees": 200}
        self.leads = [{"id": "lead-1", "company": "Northstar CRM", "industry": "B2B software", "employee_count": 35}]
        self.lead_sets = [{"id": "set-1", "name": "December batch", "lead_ids": ["lead-1", "lead-2"]}]

        def save_icp(industry: str, min_emp: int, max_emp: int) -> dict:
            self.icp = {"industry": industry, "min_employees": min_emp, "max_employees": max_emp}
            return self.icp

        def add_lead(lead: dict) -> dict:
            self.leads.append(lead)
            return lead

        def bulk_add_leads(leads: list[dict]) -> dict:
            existing = {item["id"] for item in self.leads}
            inserted = 0
            for lead in leads:
                if lead["id"] not in existing:
                    self.leads.append(lead)
                    existing.add(lead["id"])
                    inserted += 1
            return {"inserted": inserted, "skipped": len(leads) - inserted, "total": len(leads)}

        def create_lead_set(name: str, lead_ids: list[str]) -> dict:
            created = {"id": "set-2", "name": name, "lead_ids": lead_ids}
            self.lead_sets.append(created)
            return created

        app = create_app(
            check_db=lambda: db_ok,
            list_outbox=lambda: [{"draft_id": "d-1", "status": "queued"}],
            deliver_message=lambda draft_id: (
                (_ for _ in ()).throw(ValueError("Outbox message not found."))
                if draft_id == "missing"
                else {"draft_id": draft_id, "status": "queued", "mode": "dry_run"}
            ),
            list_leads=lambda: self.leads,
            add_lead=add_lead,
            bulk_add_leads=bulk_add_leads,
            edit_draft=lambda draft_id, subject, body: (
                None if draft_id == "locked" else {"id": draft_id, "subject": subject, "body": body, "status": "draft"}
            ),
            list_runs=lambda: [{"draft_id": "d-1", "lead_id": "lead-1", "company": "Northstar CRM"}],
            get_icp=lambda: self.icp,
            save_icp=save_icp,
            list_lead_sets=lambda: self.lead_sets,
            create_lead_set=create_lead_set,
            get_lead_set=lambda set_id: next((s for s in self.lead_sets if s["id"] == set_id), None),
            start_workflow=lambda lead_id, question: {
                "thread_id": f"t-{lead_id}",
                "status": "awaiting_approval" if lead_id == "lead-1" else "not_fit",
                "approval": {"lead_id": lead_id, "question": question} if lead_id == "lead-1" else None,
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

    def test_dashboard_serves_html(self):
        res = self.make_client().get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Outreach Studio", res.text)

    def test_leads_drafts_and_runs_endpoints(self):
        headers = {"Authorization": "Bearer secret-123"}
        with patch.dict(os.environ, {"OWNER_API_KEY": "secret-123"}):
            client = self.make_client()

            leads = client.get("/leads", headers=headers)
            self.assertEqual(leads.status_code, 200)
            self.assertEqual(len(leads.json()["leads"]), 1)

            created = client.post(
                "/leads",
                json={"id": "lead-3", "company": "Acme Cloud", "industry": "B2B software", "employee_count": 40},
                headers=headers,
            )
            self.assertEqual(created.status_code, 201)
            self.assertEqual(len(client.get("/leads", headers=headers).json()["leads"]), 2)

            edited = client.patch(
                "/drafts/d-1",
                json={"subject": "Updated", "body": "Edited body"},
                headers=headers,
            )
            self.assertEqual(edited.status_code, 200)
            self.assertEqual(edited.json()["draft"]["subject"], "Updated")

            locked = client.patch(
                "/drafts/locked",
                json={"subject": "Nope", "body": "Locked"},
                headers=headers,
            )
            self.assertEqual(locked.status_code, 409)

            runs = client.get("/runs", headers=headers)
            self.assertEqual(runs.status_code, 200)
            self.assertEqual(len(runs.json()["runs"]), 1)

    def test_icp_get_update_and_validation(self):
        headers = {"Authorization": "Bearer secret-123"}
        with patch.dict(os.environ, {"OWNER_API_KEY": "secret-123"}):
            client = self.make_client()

            self.assertEqual(client.get("/icp", headers=headers).json()["icp"]["industry"], "B2B software")

            updated = client.put(
                "/icp",
                json={"industry": "Retail", "min_employees": 100, "max_employees": 1000},
                headers=headers,
            )
            self.assertEqual(updated.status_code, 200)
            self.assertEqual(updated.json()["icp"]["industry"], "Retail")

            bad = client.put(
                "/icp",
                json={"industry": "Retail", "min_employees": 500, "max_employees": 100},
                headers=headers,
            )
            self.assertEqual(bad.status_code, 422)

    def test_lead_sets_and_batch_run(self):
        headers = {"Authorization": "Bearer secret-123"}
        with patch.dict(os.environ, {"OWNER_API_KEY": "secret-123"}):
            client = self.make_client()

            sets = client.get("/lead-sets", headers=headers)
            self.assertEqual(sets.status_code, 200)
            self.assertEqual(len(sets.json()["lead_sets"]), 1)

            created = client.post(
                "/lead-sets",
                json={"name": "Q1 batch", "lead_ids": ["lead-1"]},
                headers=headers,
            )
            self.assertEqual(created.status_code, 201)

            batch = client.post("/lead-sets/set-1/run", json={}, headers=headers)
            self.assertEqual(batch.status_code, 200)
            statuses = [r["status"] for r in batch.json()["results"]]
            self.assertEqual(statuses, ["awaiting_approval", "not_fit"])

            missing = client.post("/lead-sets/missing/run", json={}, headers=headers)
            self.assertEqual(missing.status_code, 404)

    def test_bulk_leads_import_skips_duplicates(self):
        headers = {"Authorization": "Bearer secret-123"}
        with patch.dict(os.environ, {"OWNER_API_KEY": "secret-123"}):
            client = self.make_client()
            res = client.post(
                "/leads/bulk",
                json={
                    "leads": [
                        {"id": "lead-1", "company": "Northstar CRM"},
                        {"id": "lead-3", "company": "Acme Cloud", "industry": "B2B software", "employee_count": 40},
                    ]
                },
                headers=headers,
            )
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json(), {"inserted": 1, "skipped": 1, "total": 2})
            self.assertEqual(len(client.get("/leads", headers=headers).json()["leads"]), 2)

    def test_outbox_send_endpoint(self):
        headers = {"Authorization": "Bearer secret-123"}
        with patch.dict(os.environ, {"OWNER_API_KEY": "secret-123"}):
            client = self.make_client()
            ok = client.post("/outbox/d-1/send", headers=headers)
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(ok.json()["mode"], "dry_run")

            missing = client.post("/outbox/missing/send", headers=headers)
            self.assertEqual(missing.status_code, 404)


if __name__ == "__main__":
    unittest.main()