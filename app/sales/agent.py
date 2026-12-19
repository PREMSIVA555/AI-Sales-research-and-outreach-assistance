import os
import sys

from openai import APIConnectionError, APIError, APITimeoutError, OpenAI, RateLimitError
import json

from app.sales.tools import execute_tool
from app.sales.approval import review_and_queue
from app.sales.fit import assess_fit
from app.sales.outreach import draft_outreach
from app.storage.approval_store import record_decision
from app.storage.draft_store import save_draft
from app.storage.outbox_store import queue_message


from datetime import datetime, timezone
from time import perf_counter
from uuid import uuid4

from openai import APIStatusError
from app.llm import write_log


GET_LEAD_TOOL = {
    "type": "function",
    "name": "get_lead",
    "description": "Look up a lead by its ID in the local lead list.",
    "parameters": {
        "type": "object",
        "properties": {
            "lead_id": {
                "type": "string",
                "description": "The lead ID, such as lead-1.",
            }
        },
        "required": ["lead_id"],
        "additionalProperties": False,
    },
}

def handle_tool_call(
    name: str,
    raw_arguments: str,
    requested_lead_id: str
    
) -> dict:
    if name != "get_lead":
        return {"ok": False, "error": f"Unknown tool: {name}"}

    try:
        arguments = json.loads(raw_arguments)
    except (json.JSONDecodeError, TypeError):
        return {"ok": False, "error": "Invalid tool arguments JSON"}

    if arguments != {"lead_id": requested_lead_id}:
        return {"ok": False, "error": "Tool lead_id differs from requested ID"}

    return execute_tool(name, arguments)


def call_and_log(client: OpenAI, model: str, purpose: str, **request):
    event = {
        "time_utc": datetime.now(timezone.utc).isoformat(),
        "app_request_id": uuid4().hex,
        "purpose": purpose,
        "model": model,
        "outcome": "unknown",
    }
    started = perf_counter()

    try:
        response = client.responses.create(model=model, **request)

        event["provider_request_id"] = getattr(response, "_request_id", None)
        event["response_status"] = response.status

        if response.usage:
            event["input_tokens"] = response.usage.input_tokens
            event["output_tokens"] = response.usage.output_tokens

        event["outcome"] = (
            "success" if response.status == "completed" else "incomplete"
        )
        return response

    except APITimeoutError:
        event["outcome"] = "timeout"
        raise SystemExit("Groq timed out after retries. Try again later.") from None

    except RateLimitError as error:
        event["outcome"] = "rate_limit"
        event["provider_request_id"] = error.request_id
        raise SystemExit("Groq rate limit reached. Try again later.") from None

    except APIConnectionError:
        event["outcome"] = "connection_error"
        raise SystemExit("Could not connect to Groq after retries.") from None

    except APIStatusError as error:
        event["outcome"] = "api_error"
        event["http_status"] = error.status_code
        event["provider_request_id"] = error.request_id
        raise SystemExit(
            f"Groq returned HTTP {error.status_code}. "
            f"Request ID: {error.request_id or 'unavailable'}"
        ) from None

    except APIError as error:
        event["outcome"] = "sdk_error"
        event["error_type"] = type(error).__name__
        raise SystemExit(
            f"Groq request failed: {type(error).__name__}"
        ) from None

    finally:
        event["latency_ms"] = round((perf_counter() - started) * 1000)
        write_log(event)



def main(lead_id: str) -> None:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise SystemExit("Set GROQ_API_KEY before running the app.")

    client = OpenAI(
        api_key=api_key,
        base_url="https://api.groq.com/openai/v1",
        timeout=30.0,
        max_retries=2,
    )

    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
    history = [
    {
        "role": "user",
        "content": (
            f"The exact lead_id is {json.dumps(lead_id)}. "
            "Call get_lead with exactly this string, even if it looks "
            "misspelled or unknown. Do not ask for clarification."
        ),
    }
]

    response = call_and_log(
        client,
        model,
        "tool_request",
        input=history,
        tools=[GET_LEAD_TOOL],
        tool_choice={"type": "function", "name": "get_lead"},
        )

    if response.status != "completed":
        raise SystemExit(f"Groq response was {response.status}")

    # Groq needs this history again for the follow-up request.
    history.extend(response.output)
    tool_calls = 0
    verified_lead = None

    for item in response.output:
        if item.type != "function_call":
            continue

        tool_calls += 1
        result = handle_tool_call(item.name, item.arguments, lead_id)

        if result.get("ok"):
            verified_lead = result["lead"]
           

        history.append(
            {
                "type": "function_call_output",
                "call_id": item.call_id,
                "output": json.dumps(result),
            }
        )

    if tool_calls != 1:
        raise SystemExit(f"Expected one get_lead call, got {tool_calls}.")

    if verified_lead is None:
        print(result.get("error", "Lead lookup failed."))
        print("No draft created.")
        return
    final = call_and_log(client, model, "final_answer", input=history)

    if final.status != "completed" or not final.output_text:
        raise SystemExit("Groq did not return a complete final answer.")

    print(final.output_text)


    fit = assess_fit(verified_lead)
    print(f"Fit: {fit['status']} — {fit['reason']}")

    if fit["status"] != "fit":
        return

    draft = save_draft(draft_outreach(verified_lead))
    print(f"Saved draft ID: {draft['id']}")
    result = review_and_queue(draft, [], input)

    decision = "approved" if result["status"] == "queued" else "rejected"
    saved_decision = record_decision(draft["id"], decision)
    print(f"Recorded decision: {saved_decision['decision']} for draft {saved_decision['draft_id']}")

    if decision == "approved":
        queued = queue_message(draft["id"])
        print(f"Queued in Postgres outbox: {queued['draft_id']} (status: {queued['status']})")
    else:
        print("Not approved. Nothing was added to the outbox.")

if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m app.sales.agent <lead-id>")

    main(sys.argv[1])