import unittest

from tools import execute_tool


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.leads = [
            {"id": "lead-1", "company": "Northstar CRM"},
            {"id": "lead-2", "company": "Harbor Retail"},
        ]

    def test_valid_lead_id(self):
        result = execute_tool(
            "get_lead", {"lead_id": "lead-2"}, self.leads
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["lead"]["company"], "Harbor Retail")

    def test_unknown_lead_id(self):
        result = execute_tool(
            "get_lead", {"lead_id": "missing"}, self.leads
        )
        self.assertFalse(result["ok"])

    def test_invalid_argument(self):
        result = execute_tool(
            "get_lead", {"lead_id": 2}, self.leads
        )
        self.assertFalse(result["ok"])

    def test_unknown_tool(self):
        result = execute_tool(
            "send_email", {"lead_id": "lead-1"}, self.leads
        )
        self.assertFalse(result["ok"])


if __name__ == "__main__":
    unittest.main()