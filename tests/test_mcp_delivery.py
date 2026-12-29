import unittest

from app.delivery.email_mcp_server import execute_send_email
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

    def test_real_stdio_mcp_rejects_without_approved_db_row(self):
        result = send_via_mcp(
            draft_id="unapproved-draft",
            extra_env={"SEND_MODE": "dry_run", "POSTGRES_PASSWORD": ""},
        )
        self.assertFalse(result.get("ok"))
        self.assertIn("error", result)

    def test_mcp_server_verifies_approval_and_loads_canonical_draft(self):
        finalized = []
        sent_args = []

        def fake_claim(draft_id: str):
            return {
                "draft_id": draft_id,
                "to": "verified@example.com",
                "subject": "Stored Subject",
                "body": "Stored Body",
            }, None

        def fake_finalize(draft_id: str, status: str, **kwargs):
            finalized.append((draft_id, status, kwargs.get("delivery_mode"), kwargs.get("last_error")))

        def fake_smtp(to: str, subject: str, body: str):
            sent_args.append((to, subject, body))

        dry = execute_send_email(
            "draft-1",
            claim_fn=fake_claim,
            finalize_fn=fake_finalize,
            smtp_fn=fake_smtp,
            mode="dry_run",
        )
        self.assertTrue(dry["ok"])
        self.assertEqual(dry["status"], "dry_run")
        self.assertEqual(sent_args, [])
        self.assertEqual(finalized[-1], ("draft-1", "dry_run", "dry_run", None))

        live = execute_send_email(
            "draft-1",
            claim_fn=fake_claim,
            finalize_fn=fake_finalize,
            smtp_fn=fake_smtp,
            mode="smtp",
        )
        self.assertTrue(live["ok"])
        self.assertEqual(live["status"], "sent")
        self.assertEqual(sent_args, [("verified@example.com", "Stored Subject", "Stored Body")])
        self.assertEqual(finalized[-1], ("draft-1", "sent", "smtp", None))

        unapproved = execute_send_email(
            "draft-2",
            claim_fn=lambda _id: (None, "not_approved"),
            finalize_fn=fake_finalize,
            smtp_fn=fake_smtp,
            mode="smtp",
        )
        self.assertFalse(unapproved["ok"])
        self.assertIn("not explicitly approved", unapproved["error"])

        smtp_fail = execute_send_email(
            "draft-3",
            claim_fn=fake_claim,
            finalize_fn=fake_finalize,
            smtp_fn=lambda *_: (_ for _ in ()).throw(RuntimeError("SMTP auth failed")),
            mode="smtp",
        )
        self.assertFalse(smtp_fail["ok"])
        self.assertEqual(finalized[-1][1], "failed")
        self.assertIn("SMTP auth failed", finalized[-1][3])

    def test_dry_run_marks_message_dry_run(self):
        msg = self.make_message("queued")
        updates = []

        res = deliver_queued_message(
            "draft-1",
            get_outbox_message=lambda _id: msg,
            mark_outbox_status=lambda did, st, **kw: updates.append((did, st, kw.get("delivery_mode"))),
            mailer=lambda **kwargs: {"ok": True, "mode": "dry_run", "status": "dry_run"},
        )
        self.assertEqual(res["status"], "dry_run")
        self.assertEqual(res["mode"], "dry_run")
        self.assertEqual(updates, [("draft-1", "dry_run", "dry_run")])

    def test_live_send_marks_message_sent(self):
        msg = self.make_message("queued")
        updates = []

        res = deliver_queued_message(
            "draft-1",
            get_outbox_message=lambda _id: msg,
            mark_outbox_status=lambda did, st, **kw: updates.append((did, st, kw.get("delivery_mode"))),
            mailer=lambda **kwargs: {"ok": True, "mode": "smtp", "status": "sent"},
        )
        self.assertEqual(res["status"], "sent")
        self.assertEqual(updates, [("draft-1", "sent", "smtp")])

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
            mark_outbox_status=lambda did, st, **kw: None,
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
            mark_outbox_status=lambda did, st, **kw: updates.append((did, st, kw.get("last_error"))),
            mailer=lambda **kwargs: {"ok": False, "mode": "smtp", "error": "Auth failed"},
        )
        self.assertEqual(res["status"], "failed")
        self.assertEqual(updates, [("draft-1", "failed", "Auth failed")])

    def test_missing_outbox_row_raises(self):
        with self.assertRaises(ValueError):
            deliver_queued_message(
                "missing",
                get_outbox_message=lambda _id: None,
                mark_outbox_status=lambda did, st, **kw: None,
            )


if __name__ == "__main__":
    unittest.main()
