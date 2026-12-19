import unittest

from app.sales.leads import get_lead


class LeadLookupTests(unittest.TestCase):
    def setUp(self):
        self.leads = [
            {"id": "lead-1", "company": "Northstar CRM"},
            {"id": "lead-2", "company": "Example Analytics"},
        ]

    def test_finds_second_lead(self):
        result = get_lead("lead-2", self.leads)
        self.assertEqual(result["company"], "Example Analytics")

    def test_unknown_id_returns_none(self):
        result = get_lead("missing", self.leads)
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()