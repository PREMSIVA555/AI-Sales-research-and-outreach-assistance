import json
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver

from app.api.main import create_app
from app.delivery.outbox_worker import OutboxWorker
from app.sales.fit import assess_fit_with_llm
from app.sales.outreach import draft_outreach
from app.workflow.graph import build_graph


LEAD = {
    "id": "lead-1",
    "company": "Northstar AI",
    "website": "northstar.example",
    "contact_name": "Priya Patel",
    "contact_email": "priya@northstar.example",
    "industry": "B2B software",
    "employee_count": 250,
}
ICP = {
    "industry": "B2B software",
    "min_employees": 200,
    "max_employees": 5000,
    "description": "B2B software companies with 200+ employees hiring AI engineers; reach CEOs or CTOs.",
}
RESEARCH = (
    "Northstar AI is hiring senior AI engineers on its careers page [web-1].\n\n"
    "Sources:\n[web-1] Careers — https://northstar.example/careers"
)


class Milestone2LlmQualifyAndDraftTests(unittest.TestCase):
    def test_llm_qualify_accepts_grounded_fit(self):
        raw = json.dumps({
            "status": "fit",
            "score": 88,
            "matched": ["Hiring AI engineers [web-1]"],
            "unverified": [],
            "cited_source_ids": ["web-1"],
            "reasoning": "Careers page confirms active AI engineer hiring.",
        })
        fit = assess_fit_with_llm(LEAD, ICP, RESEARCH, ask_fn=lambda *a, **kw: raw)
        self.assertEqual(fit["status"], "fit")
        self.assertEqual(fit["score"], 88)
        self.assertEqual(fit["cited_source_ids"], ["web-1"])

    def test_llm_qualify_rejects_forged_and_uncited_fit(self):
        forged = json.dumps({
            "status": "fit",
            "score": 90,
            "cited_source_ids": ["web-99"],
            "reasoning": "Trust me.",
        })
        self.assertEqual(
            assess_fit_with_llm(LEAD, ICP, RESEARCH, ask_fn=lambda *a, **kw: forged)["status"],
            "unknown",
        )

        uncited = json.dumps({
            "status": "fit",
            "score": 75,
            "cited_source_ids": [],
            "reasoning": "Looks good.",
        })
        self.assertEqual(
            assess_fit_with_llm(LEAD, ICP, RESEARCH, ask_fn=lambda *a, **kw: uncited)["status"],
            "unknown",
        )

    def test_llm_qualify_abstains_on_missing_or_abstain_research(self):
        called = False

        def should_not_call(*a, **kw):
            nonlocal called
            called = True
            return "{}"

        res = assess_fit_with_llm(
            LEAD,
            ICP,
            "I don't know based on the available sources.\n\nSources: none",
            ask_fn=should_not_call,
        )
        self.assertEqual(res["status"], "unknown")
        self.assertFalse(called)

    def test_draft_outreach_personalizes_from_research_and_guards_citations(self):
        fit = {"status": "fit", "reason": "Hiring AI engineers."}
        valid_json = json.dumps({
            "subject": "AI engineering at Northstar AI",
            "body": "Hi Priya,\n\nI saw Northstar AI is hiring senior AI engineers [web-1]. Open to a brief chat?",
            "cited_source_ids": ["web-1"],
        })
        draft = draft_outreach(
            LEAD,
            ICP,
            research_summary=RESEARCH,
            fit=fit,
            ask_fn=lambda *a, **kw: valid_json,
        )
        self.assertEqual(draft["subject"], "AI engineering at Northstar AI")
        self.assertEqual(draft["cited_source_ids"], ["web-1"])
        self.assertIn("senior AI engineers", draft["body"])

        forged_json = json.dumps({
            "subject": "Bad",
            "body": "Fake claim [web-99]",
            "cited_source_ids": ["web-99"],
        })
        fallback = draft_outreach(
            LEAD,
            ICP,
            research_summary=RESEARCH,
            fit=fit,
            ask_fn=lambda *a, **kw: forged_json,
        )
        self.assertEqual(fallback["subject"], "Introduction for Northstar AI")
        self.assertEqual(fallback["cited_source_ids"], [])

    def test_graph_passes_research_to_qualify_lead_and_saves_grounding(self):
        saved_drafts = []
        seen_research = []

        def qualify_lead(lead, icp, research_summary):
            seen_research.append(research_summary)
            return {
                "status": "fit",
                "score": 85,
                "reason": "Matched description",
                "cited_source_ids": ["web-1"],
            }

        def save_draft(draft):
            saved = {**draft, "id": "d-1"}
            saved_drafts.append(saved)
            return saved

        graph = build_graph(
            checkpointer=MemorySaver(),
            get_lead=lambda _id: LEAD,
            get_icp=lambda: ICP,
            research=lambda company, q: RESEARCH,
            qualify_lead=qualify_lead,
            save_draft=save_draft,
            record_decision=lambda did, dec: {"draft_id": did, "decision": dec},
            get_outbox_message=lambda _id: None,
            queue_message=lambda did: {"draft_id": did, "status": "queued"},
        )
        paused = graph.invoke(
            {"lead_id": "lead-1", "question": "Is it hiring AI engineers?"},
            {"configurable": {"thread_id": "t-m2"}},
        )
        self.assertIn("__interrupt__", paused)
        self.assertEqual(seen_research, [RESEARCH])
        self.assertEqual(saved_drafts[0]["research_summary"], RESEARCH)
        self.assertEqual(saved_drafts[0]["fit"]["score"], 85)


class Milestone2OutboxWorkerTests(unittest.TestCase):
    def test_fifo_worker_processes_in_order_and_trips_circuit_breaker(self):
        queue = [
            {"draft_id": "d-1", "lead_id": "l-1", "to": "a@example.com"},
            {"draft_id": "d-2", "lead_id": "l-2", "to": "b@example.com"},
            {"draft_id": "d-3", "lead_id": "l-3", "to": "c@example.com"},
        ]
        sent = []
        events = []

        def deliver(draft_id: str) -> dict:
            sent.append(draft_id)
            if draft_id == "d-1":
                return {"draft_id": draft_id, "status": "sent", "mode": "smtp"}
            return {"draft_id": draft_id, "status": "failed", "error": "SMTP down"}

        worker = OutboxWorker(
            get_next_queued=lambda: queue.pop(0) if queue else None,
            deliver=deliver,
            log_activity=lambda et, msg, **kw: events.append((et, kw.get("level"))),
            interval_sec=0.01,
            max_consecutive_failures=2,
        )

        self.assertEqual(worker.process_one()["status"], "sent")
        self.assertEqual(worker.process_one()["status"], "failed")
        self.assertEqual(worker.process_one()["status"], "failed")
        self.assertTrue(worker.get_status()["paused"])
        self.assertEqual(sent, ["d-1", "d-2", "d-3"])
        self.assertIn(("outbox_paused_circuit_breaker", "error"), events)

        # Resume resets pause state.
        self.assertFalse(worker.resume()["paused"])

    def test_outbox_status_pause_resume_endpoints(self):
        worker = OutboxWorker(
            get_next_queued=lambda: None,
            deliver=lambda _id: {"status": "sent"},
            log_activity=lambda *a, **kw: None,
        )
        client = TestClient(create_app(outbox_worker=worker))
        headers = {"Authorization": "Bearer secret-123"}

        with patch.dict(os.environ, {"OWNER_API_KEY": "secret-123"}):
            st = client.get("/outbox/status", headers=headers)
            self.assertEqual(st.status_code, 200)
            self.assertFalse(st.json()["worker"]["paused"])

            paused = client.post("/outbox/pause", headers=headers)
            self.assertEqual(paused.status_code, 200)
            self.assertTrue(paused.json()["worker"]["paused"])

            resumed = client.post("/outbox/resume", headers=headers)
            self.assertEqual(resumed.status_code, 200)
            self.assertFalse(resumed.json()["worker"]["paused"])


if __name__ == "__main__":
    unittest.main()
