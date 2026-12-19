from collections.abc import Callable


def review_and_queue(
    draft: dict,
    outbox: list[dict],
    ask_user: Callable[[str], str],
) -> dict:
    if draft.get("status") != "draft":
        raise ValueError("Only drafts can be approved.")

    prompt = (
        f"\nTo: {draft['to']}\n"
        f"Subject: {draft['subject']}\n\n"
        f"{draft['body']}\n\n"
        "Type APPROVE to add this message to the outbox: "
    )

    decision = ask_user(prompt)

    if decision != "APPROVE":
        return {"lead_id": draft["lead_id"], "status": "rejected"}

    queued_message = {**draft, "status": "queued"}
    outbox.append(queued_message)
    return queued_message