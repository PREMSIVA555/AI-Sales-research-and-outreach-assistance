import os
import sys


def tracing_enabled() -> bool:
    return bool(
        os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")
    )


def send_trace_event(event: dict) -> bool:
    if not tracing_enabled():
        return False

    try:
        from langfuse import get_client

        client = get_client()
        usage_details = None
        if event.get("input_tokens") is not None or event.get("output_tokens") is not None:
            usage_details = {
                "input": event.get("input_tokens") or 0,
                "output": event.get("output_tokens") or 0,
            }

        with client.start_as_current_observation(
            name=event.get("purpose", "llm_call"),
            as_type="generation",
            model=event.get("model"),
            usage_details=usage_details,
            level="DEFAULT" if event.get("outcome") == "success" else "ERROR",
            metadata={
                "app_request_id": event.get("app_request_id"),
                "provider_request_id": event.get("provider_request_id"),
                "outcome": event.get("outcome"),
                "latency_ms": event.get("latency_ms"),
                "http_status": event.get("http_status"),
            },
        ):
            pass
        client.flush()
        return True
    except Exception as error:
        print(
            f"Langfuse trace failed: {type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return False