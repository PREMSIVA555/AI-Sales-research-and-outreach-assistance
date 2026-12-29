import json
import os
import sys
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    OpenAI,
    RateLimitError,
)

from app.observability import send_trace_event

# Approximate USD per 1M tokens (input, output) for cost visibility.
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "openai/gpt-oss-20b": (0.10, 0.50),
    "openai/gpt-oss-120b": (0.15, 0.75),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
}


class LLMError(RuntimeError):
    """Base error raised for model gateway failures."""


class LLMConfigError(LLMError):
    """Raised when required LLM configuration (such as API key) is missing."""


class LLMTimeoutError(LLMError):
    """Raised when a model request times out after retries."""


class LLMRateLimitError(LLMError):
    """Raised when a model request hits provider rate limits after retries."""


class LLMIncompleteError(LLMError):
    """Raised when the provider returns an incomplete or empty response."""


class LLMProviderError(LLMError):
    """Raised for connection, HTTP status, or SDK errors from the provider."""


def estimate_cost_usd(
    model: str,
    input_tokens: int | None,
    output_tokens: int | None,
) -> float | None:
    pricing = MODEL_PRICING_PER_1M.get(model)
    if pricing is None or (input_tokens is None and output_tokens is None):
        return None
    in_price, out_price = pricing
    total = ((input_tokens or 0) * in_price + (output_tokens or 0) * out_price) / 1_000_000
    return round(total, 6)


@lru_cache(maxsize=4)
def _get_client(api_key: str, base_url: str) -> OpenAI:
    return OpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=30.0,
        max_retries=2,
    )


def clear_client_cache() -> None:
    _get_client.cache_clear()


def write_log(event: dict) -> None:
    log_path = Path(__file__).resolve().parents[1] / "logs" / "requests.jsonl"
    log_path.parent.mkdir(exist_ok=True)

    with log_path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(event) + "\n")

    print(json.dumps(event), file=sys.stderr)
    send_trace_event(event)


def ask_model(
    question: str,
    instructions: str | None = None,
    *,
    trace_context: dict | None = None,
) -> str:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise LLMConfigError("Set GROQ_API_KEY before running the app.")

    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
    base_url = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
    client = _get_client(api_key, base_url)

    event: dict = {
        "time_utc": datetime.now(timezone.utc).isoformat(),
        "app_request_id": uuid4().hex,
        "model": model,
        "outcome": "unknown",
    }
    if trace_context:
        for key in ("thread_id", "node_name", "purpose", "lead_id"):
            if trace_context.get(key) is not None:
                event[key] = trace_context[key]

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
            cost = estimate_cost_usd(
                model,
                response.usage.input_tokens,
                response.usage.output_tokens,
            )
            if cost is not None:
                event["estimated_cost_usd"] = cost

        if response.status != "completed" or not response.output_text:
            event["outcome"] = "incomplete"
            raise LLMIncompleteError(
                f"Groq returned an incomplete answer: {response.status}"
            )

        event["outcome"] = "success"

    except LLMError:
        raise
    except APITimeoutError as error:
        event["outcome"] = "timeout"
        raise LLMTimeoutError("Groq timed out after retries. Try again later.") from error
    except RateLimitError as error:
        event["outcome"] = "rate_limit"
        event["provider_request_id"] = error.request_id
        raise LLMRateLimitError(
            "Groq rate limit reached after retries. Try again later."
        ) from error
    except APIConnectionError as error:
        event["outcome"] = "connection_error"
        raise LLMProviderError("Could not connect to Groq after retries.") from error
    except APIStatusError as error:
        event["outcome"] = "api_error"
        event["http_status"] = error.status_code
        event["provider_request_id"] = error.request_id
        raise LLMProviderError(
            f"Groq returned HTTP {error.status_code}. "
            f"Request ID: {error.request_id or 'unavailable'}"
        ) from error
    except APIError as error:
        event["outcome"] = "sdk_error"
        event["error_type"] = type(error).__name__
        raise LLMProviderError(f"Groq request failed: {type(error).__name__}") from error
    finally:
        event["latency_ms"] = round((time.perf_counter() - started) * 1000)
        write_log(event)

    return response.output_text


def main() -> None:
    question = " ".join(sys.argv[1:]).strip()
    if not question:
        raise SystemExit('Usage: uv run python -m app.llm "Your question"')

    try:
        print(ask_model(question))
    except LLMError as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
