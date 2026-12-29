import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import httpx
from openai import APITimeoutError, RateLimitError

from app import llm as main


class ModelCallTests(unittest.TestCase):
    def setUp(self) -> None:
        main.clear_client_cache()
        self.addCleanup(main.clear_client_cache)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

        env_patch = patch.dict(os.environ, {"GROQ_API_KEY": "test-only"})
        argv_patch = patch.object(sys, "argv", ["llm.py", "Explain ICP"])
        file_patch = patch.object(main, "__file__", str(self.folder / "app" / "llm.py"))
        client_patch = patch.object(main, "OpenAI")

        for item in (env_patch, argv_patch, file_patch):
            item.start()
            self.addCleanup(item.stop)

        self.client_mock = client_patch.start()
        self.addCleanup(client_patch.stop)
        self.create = self.client_mock.return_value.responses.create

    def log_entry(self) -> dict:
        log_file = self.folder / "logs" / "requests.jsonl"
        return json.loads(log_file.read_text(encoding="utf-8").strip())

    def test_completed_answer_is_printed_and_logged(self) -> None:
        self.create.return_value = SimpleNamespace(
            _request_id="req_test_success",
            status="completed",
            output_text="An ICP describes the customers a business serves best.",
            usage=SimpleNamespace(input_tokens=10, output_tokens=12),
        )

        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(io.StringIO()):
            main.main()

        self.assertEqual(
            output.getvalue(),
            "An ICP describes the customers a business serves best.\n",
        )
        self.assertEqual(self.log_entry()["outcome"], "success")
        self.assertEqual(self.log_entry()["input_tokens"], 10)

    def test_incomplete_answer_is_not_printed(self) -> None:
        self.create.return_value = SimpleNamespace(
            _request_id="req_test_incomplete",
            status="incomplete",
            output_text="Only the beginning of an answer",
            usage=None,
        )

        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                main.main()

        self.assertIn("incomplete answer", str(result.exception))
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(self.log_entry()["outcome"], "incomplete")

    def test_timeout_is_reported_and_logged(self) -> None:
        request = httpx.Request("POST", "https://api.groq.com/openai/v1/responses")
        self.create.side_effect = APITimeoutError(request=request)

        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                main.main()

        self.assertIn("timed out", str(result.exception))
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(self.log_entry()["outcome"], "timeout")

    def test_rate_limit_is_reported_and_logged(self) -> None:
        request = httpx.Request("POST", "https://api.groq.com/openai/v1/responses")
        response = httpx.Response(
            429,
            request=request,
            headers={"x-request-id": "req_test_rate_limit"},
        )
        self.create.side_effect = RateLimitError(
        "Rate limit reached", response=response, body=None
        )

        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                main.main()

        self.assertIn("rate limit", str(result.exception))
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(self.log_entry()["outcome"], "rate_limit")
        self.assertEqual(
        self.log_entry()["provider_request_id"], "req_test_rate_limit"
    )



if __name__ == "__main__":
    unittest.main() 