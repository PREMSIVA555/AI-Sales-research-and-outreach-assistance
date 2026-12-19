import unittest

from app.sales.tools import execute_tool
from unittest.mock import patch

class ToolTests(unittest.TestCase):
    def setUp(self):
        self.leads = {
        "lead-1": {"id": "lead-1", "company": "Northstar CRM"},
        "lead-2": {"id": "lead-2", "company": "Harbor Retail"},
    }
        lookup_patch = patch("app.sales.tools.get_lead_from_db", side_effect=self.leads.get)
        lookup_patch.start()
        self.addCleanup(lookup_patch.stop)

    def test_valid_lead_id(self):
        result = execute_tool(
            "get_lead", {"lead_id": "lead-2"}
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["lead"]["company"], "Harbor Retail")

    def test_unknown_lead_id(self):
        result = execute_tool(
            "get_lead", {"lead_id": "missing"}
        )
        self.assertFalse(result["ok"])

    def test_invalid_argument(self):
        result = execute_tool(
            "get_lead", {"lead_id": 2}
        )
        self.assertFalse(result["ok"])

    def test_unknown_tool(self):
        result = execute_tool(
            "send_email", {"lead_id": "lead-1"}
        )
        self.assertFalse(result["ok"])


if __name__ == "__main__":
    unittest.main()