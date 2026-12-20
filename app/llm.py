import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from app.observability import send_trace_event

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    OpenAI,
    RateLimitError,
)


def write_log(event: dict) -> None:
    log_path = Path(__file__).resolve().parents[1] / "logs" / "requests.jsonl"
    log_path.parent.mkdir(exist_ok=True)

    with log_path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(event) + "\n")

    print(json.dumps(event), file=sys.stderr)
    send_trace_event(event)


def ask_model(question: str, instructions: str | None = None) -> str :
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise SystemExit("Set GROQ_API_KEY before running the app.")

    

    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
    client = OpenAI(
        api_key=api_key,
        base_url="https://api.groq.com/openai/v1",
        timeout=30.0,
        max_retries=2,
    )

    event = {
        "time_utc": datetime.now(timezone.utc).isoformat(),
        "app_request_id": uuid4().hex,
        "model": model,
        "outcome": "unknown",
    }
    started = time.perf_counter()

    try:
        request = {"model": model, "input": question}
        if instructions is not None:
            request["instructions"] = instructions

        response = client.responses.create(**request)
        event["provider_request_id"] = getattr(response, "_request_id", None)
        event["response_status"] = response.status

        if response.usage:
            event["input_tokens"] = response.usage.input_tokens
            event["output_tokens"] = response.usage.output_tokens

        if response.status != "completed" or not response.output_text:
            event["outcome"] = "incomplete"
            raise SystemExit(f"Groq returned an incomplete answer: {response.status}")

        event["outcome"] = "success"

    except APITimeoutError:
        event["outcome"] = "timeout"
        raise SystemExit("Groq timed out after retries. Try again later.")
    except RateLimitError as error:
        event["outcome"] = "rate_limit"
        event["provider_request_id"] = error.request_id
        raise SystemExit("Groq rate limit reached after retries. Try again later.")
    except APIConnectionError:
        event["outcome"] = "connection_error"
        raise SystemExit("Could not connect to Groq after retries.")
    except APIStatusError as error:
        event["outcome"] = "api_error"
        event["http_status"] = error.status_code
        event["provider_request_id"] = error.request_id
        raise SystemExit(
            f"Groq returned HTTP {error.status_code}. "
            f"Request ID: {error.request_id or 'unavailable'}"
        )
    except APIError as error:
        event["outcome"] = "sdk_error"
        event["error_type"] = type(error).__name__
        raise SystemExit(f"Groq request failed: {type(error).__name__}")
    finally:
        event["latency_ms"] = round((time.perf_counter() - started) * 1000)
        write_log(event)

    return response.output_text

def main() -> None:
    question = " ".join(sys.argv[1:]).strip()
    if not question:
        raise SystemExit('Usage: uv run python -m app.llm "Your question"')

    print(ask_model(question))

if __name__ == "__main__":
    main()