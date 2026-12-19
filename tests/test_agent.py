import unittest
from unittest.mock import patch

from app.sales.agent import handle_tool_call
import httpx
from openai import APITimeoutError
from unittest.mock import Mock
from app.sales.agent import call_and_log


class AgentToolBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.leads = [{"id": "lead-1", "company": "Northstar CRM"}]

    def test_correct_id_runs_lookup(self):
        lead = {"id": "lead-1", "company": "Northstar CRM"}
        with patch("app.sales.agent.execute_tool", return_value={"ok": True, "lead": lead}) as execute:
            result = handle_tool_call(
                "get_lead", '{"lead_id": "lead-1"}', "lead-1"
            )

        self.assertTrue(result["ok"])
        self.assertEqual(result["lead"]["id"], "lead-1")
        execute.assert_called_once_with("get_lead", {"lead_id": "lead-1"})
    def test_model_cannot_change_lead_id(self):
        with patch("app.sales.agent.execute_tool") as execute:
            result = handle_tool_call(
                "get_lead", '{"lead_id": "lead-2"}', "lead-1"
            )

        self.assertFalse(result["ok"])
        execute.assert_not_called()

    def test_malformed_json_is_rejected(self):
        with patch("app.sales.agent.execute_tool") as execute:
            result = handle_tool_call(
                "get_lead", "{bad json", "lead-1"
            )

        self.assertFalse(result["ok"])
        execute.assert_not_called()

    def test_model_cannot_request_send_email(self):
        with patch("app.sales.agent.execute_tool") as execute:
            result = handle_tool_call(
                "send_email", '{"lead_id": "lead-1"}', "lead-1"
            )

        self.assertFalse(result["ok"])
        execute.assert_not_called()


class AgentLoggingTests(unittest.TestCase):
    def test_timeout_has_clear_message_and_log_event(self):
        client = Mock()
        request = httpx.Request(
            "POST", "https://api.groq.com/openai/v1/responses"
        )
        client.responses.create.side_effect = APITimeoutError(request=request)

        with patch("app.sales.agent.write_log") as write_log:
            with self.assertRaisesRegex(SystemExit, "timed out"):
                call_and_log(
                    client,
                    "openai/gpt-oss-20b",
                    "tool_request",
                    input="Look up lead-1",
                )

        write_log.assert_called_once()
        event = write_log.call_args.args[0]
        self.assertEqual(event["purpose"], "tool_request")
        self.assertEqual(event["outcome"], "timeout")
        self.assertIn("latency_ms", event)
        self.assertNotIn("input", event)


if __name__ == "__main__":
    unittest.main()