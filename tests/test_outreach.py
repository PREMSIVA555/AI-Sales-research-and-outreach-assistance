import unittest

from app.sales.outreach import draft_outreach


class OutreachTests(unittest.TestCase):
    def setUp(self):
        self.lead = {
            "id": "lead-1",
            "company": "Northstar CRM",
            "contact_name": "Alex Example",
            "contact_email": "alex@example.com",
            "industry": "B2B software",
            "employee_count": 35,
        }

    def test_fit_lead_creates_draft(self):
        draft = draft_outreach(self.lead)

        self.assertEqual(draft["lead_id"], "lead-1")
        self.assertEqual(draft["to"], "alex@example.com")
        self.assertIn("Northstar CRM", draft["subject"])
        self.assertIn("Alex Example", draft["body"])
        self.assertIsInstance(draft["subject"], str)
        self.assertIsInstance(draft["body"], str)
        self.assertEqual(draft["status"], "draft")

    def test_non_fit_lead_is_rejected(self):
        self.lead["industry"] = "Retail"

        with self.assertRaises(ValueError):
            draft_outreach(self.lead)

    def test_unknown_fit_is_rejected(self):
        del self.lead["employee_count"]

        with self.assertRaises(ValueError):
            draft_outreach(self.lead)


if __name__ == "__main__":
    unittest.main()