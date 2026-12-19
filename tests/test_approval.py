import unittest

from app.sales.approval import review_and_queue


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.draft = {
            "lead_id": "lead-1",
            "to": "alex@example.com",
            "subject": "Introduction for Northstar CRM",
            "body": "Hi Alex,\nWould you be open to a conversation?",
            "status": "draft",
        }
        self.outbox = []

    def test_explicit_approval_queues_message(self):
        result = review_and_queue(
            self.draft, self.outbox, lambda prompt: "APPROVE"
        )

        self.assertEqual(result["status"], "queued")
        self.assertEqual(len(self.outbox), 1)
        self.assertEqual(self.outbox[0]["to"], "alex@example.com")
        self.assertEqual(self.draft["status"], "draft")

    def test_other_response_does_not_queue_message(self):
        result = review_and_queue(
            self.draft, self.outbox, lambda prompt: "yes"
        )

        self.assertEqual(result["status"], "rejected")
        self.assertEqual(self.outbox, [])

    def test_non_draft_is_rejected(self):
        self.draft["status"] = "queued"

        with self.assertRaises(ValueError):
            review_and_queue(
                self.draft, self.outbox, lambda prompt: "APPROVE"
            )

        self.assertEqual(self.outbox, [])


if __name__ == "__main__":
    unittest.main()