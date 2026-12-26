import unittest

from app.delivery.mcp_mailer import deliver_queued_message, send_via_mcp


class McpDeliveryTests(unittest.TestCase):
    def make_message(self, status: str = "queued") -> dict:
        return {
            "draft_id": "draft-1",
            "lead_id": "lead-1",
            "to": "alex@example.com",
            "subject": "Introduction for Northstar CRM",
            "body": "Hi Alex,\nWould you be open to a conversation?",
            "status": status,
        }

    def test_real_stdio_mcp_dry_run_round_trip(self):
        result = send_via_mcp(
            draft_id="draft-1",
            to="alex@example.com",
            subject="Hello from MCP",
            body="Dry-run check.",
            extra_env={"SEND_MODE": "dry_run"},
        )
        self.assertTrue(result.get("ok"))
        self.assertEqual(result.get("mode"), "dry_run")
        self.assertEqual(result.get("draft_id"), "draft-1")

    def test_dry_run_keeps_message_queued(self):
        msg = self.make_message("queued")
        updates = []

        res = deliver_queued_message(
            "draft-1",
            get_outbox_message=lambda _id: msg,
            mark_outbox_status=lambda did, st: updates.append((did, st)),
            mailer=lambda **kwargs: {"ok": True, "mode": "dry_run"},
        )
        self.assertEqual(res["status"], "queued")
        self.assertEqual(res["mode"], "dry_run")
        self.assertEqual(updates, [])

    def test_live_send_marks_message_sent(self):
        msg = self.make_message("queued")
        updates = []

        res = deliver_queued_message(
            "draft-1",
            get_outbox_message=lambda _id: msg,
            mark_outbox_status=lambda did, st: updates.append((did, st)),
            mailer=lambda **kwargs: {"ok": True, "mode": "smtp"},
        )
        self.assertEqual(res["status"], "sent")
        self.assertEqual(updates, [("draft-1", "sent")])

    def test_already_sent_skips_duplicate_delivery(self):
        msg = self.make_message("sent")
        called = False

        def fake_mailer(**kwargs):
            nonlocal called
            called = True
            return {"ok": True, "mode": "smtp"}

        res = deliver_queued_message(
            "draft-1",
            get_outbox_message=lambda _id: msg,
            mark_outbox_status=lambda did, st: None,
            mailer=fake_mailer,
        )
        self.assertEqual(res["status"], "already_sent")
        self.assertFalse(called)

    def test_failed_send_marks_message_failed(self):
        msg = self.make_message("queued")
        updates = []

        res = deliver_queued_message(
            "draft-1",
            get_outbox_message=lambda _id: msg,
            mark_outbox_status=lambda did, st: updates.append((did, st)),
            mailer=lambda **kwargs: {"ok": False, "mode": "smtp", "error": "Auth failed"},
        )
        self.assertEqual(res["status"], "failed")
        self.assertEqual(updates, [("draft-1", "failed")])

    def test_missing_outbox_row_raises(self):
        with self.assertRaises(ValueError):
            deliver_queued_message(
                "missing",
                get_outbox_message=lambda _id: None,
                mark_outbox_status=lambda did, st: None,
            )


if __name__ == "__main__":
    unittest.main()
