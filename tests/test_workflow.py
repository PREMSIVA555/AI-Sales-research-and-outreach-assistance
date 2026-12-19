import unittest

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.workflow.graph import build_graph


FIT_LEAD = {
    "id": "lead-1",
    "company": "Northstar CRM",
    "contact_name": "Alex Example",
    "contact_email": "alex@example.com",
    "industry": "B2B software",
    "employee_count": 35,
}
NON_FIT_LEAD = {
    "id": "lead-2",
    "company": "Harbor Retail",
    "contact_name": "Sam Example",
    "contact_email": "sam@example.com",
    "industry": "Retail",
    "employee_count": 500,
}


class WorkflowTests(unittest.TestCase):
    def make_graph(self, pre_queued: dict | None = None):
        leads = {"lead-1": FIT_LEAD, "lead-2": NON_FIT_LEAD}
        self.drafts = {}
        self.decisions = {}
        self.outbox = {}
        self.queue_calls = 0

        if pre_queued is not None:
            self.outbox[pre_queued["draft_id"]] = pre_queued

        def save_draft(draft: dict) -> dict:
            saved = {**draft, "id": "draft-1"}
            self.drafts[saved["id"]] = saved
            return saved

        def record_decision(draft_id: str, decision: str) -> dict:
            row = {"draft_id": draft_id, "decision": decision}
            self.decisions[draft_id] = row
            return row

        def queue_message(draft_id: str) -> dict:
            self.queue_calls += 1
            draft = self.drafts[draft_id]
            row = {
                "draft_id": draft_id,
                "lead_id": draft["lead_id"],
                "to": draft["to"],
                "subject": draft["subject"],
                "body": draft["body"],
                "status": "queued",
            }
            self.outbox[draft_id] = row
            return row

        return build_graph(
            checkpointer=MemorySaver(),
            get_lead=leads.get,
            save_draft=save_draft,
            record_decision=record_decision,
            get_outbox_message=self.outbox.get,
            queue_message=queue_message,
        )

    def test_unknown_lead_stops_without_draft(self):
        graph = self.make_graph()
        result = graph.invoke(
            {"lead_id": "missing"},
            {"configurable": {"thread_id": "t-missing"}},
        )
        self.assertEqual(result["status"], "not_found")
        self.assertEqual(self.drafts, {})

    def test_non_fit_lead_stops_without_draft(self):
        graph = self.make_graph()
        result = graph.invoke(
            {"lead_id": "lead-2"},
            {"configurable": {"thread_id": "t-non-fit"}},
        )
        self.assertEqual(result["status"], "not_fit")
        self.assertEqual(self.drafts, {})

    def test_fit_lead_pauses_then_approve_queues_message(self):
        graph = self.make_graph()
        config = {"configurable": {"thread_id": "t-approve"}}

        paused = graph.invoke({"lead_id": "lead-1"}, config)
        self.assertIn("__interrupt__", paused)
        self.assertEqual(self.decisions, {})
        self.assertEqual(self.outbox, {})

        done = graph.invoke(Command(resume="APPROVE"), config)
        self.assertEqual(done["status"], "queued")
        self.assertEqual(self.decisions["draft-1"]["decision"], "approved")
        self.assertEqual(self.queue_calls, 1)

    def test_lowercase_approve_is_rejected_and_not_queued(self):
        graph = self.make_graph()
        config = {"configurable": {"thread_id": "t-reject"}}

        paused = graph.invoke({"lead_id": "lead-1"}, config)
        self.assertIn("__interrupt__", paused)

        done = graph.invoke(Command(resume="approve"), config)
        self.assertEqual(done["status"], "rejected")
        self.assertEqual(self.decisions["draft-1"]["decision"], "rejected")
        self.assertEqual(self.outbox, {})

    def test_deliver_skips_duplicate_send(self):
        existing = {
            "draft_id": "draft-1",
            "lead_id": "lead-1",
            "to": "alex@example.com",
            "subject": "Introduction for Northstar CRM",
            "body": "Hi Alex",
            "status": "queued",
        }
        graph = self.make_graph(pre_queued=existing)
        config = {"configurable": {"thread_id": "t-dup"}}

        graph.invoke({"lead_id": "lead-1"}, config)
        done = graph.invoke(Command(resume="APPROVE"), config)

        self.assertEqual(done["status"], "already_queued")
        self.assertEqual(self.queue_calls, 0)


    def test_research_retries_once_then_continues(self):
        attempts = 0

        def flaky_research(company: str, question: str) -> str:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise ConnectionError("temporary glitch")
            return f"{company} sells B2B software [web-1]."

        leads = {"lead-1": FIT_LEAD}
        graph = build_graph(
            checkpointer=MemorySaver(),
            get_lead=leads.get,
            research=flaky_research,
            save_draft=lambda d: {**d, "id": "draft-1"},
            record_decision=lambda did, dec: {"draft_id": did, "decision": dec},
            get_outbox_message=lambda did: None,
            queue_message=lambda did: {"draft_id": did, "status": "queued"},
        )
        result = graph.invoke(
            {"lead_id": "lead-1", "question": "What does it sell?"},
            {"configurable": {"thread_id": "t-research"}},
        )

        self.assertEqual(attempts, 2)
        self.assertIn("__interrupt__", result)    


if __name__ == "__main__":
    unittest.main()