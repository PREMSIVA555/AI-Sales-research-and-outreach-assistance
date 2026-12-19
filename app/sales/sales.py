import sys

from app.sales.approval import review_and_queue
from app.sales.fit import assess_fit
from app.sales.outreach import draft_outreach
from app.storage.lead_store import get_lead_from_db
from app.storage.draft_store import save_draft
from app.storage.approval_store import record_decision
from app.storage.outbox_store import queue_message


def main(lead_id: str) -> None:
    lead = get_lead_from_db(lead_id)

    if lead is None:
        print(f"Unknown lead ID: {lead_id}")
        return

    fit = assess_fit(lead)
    print(f"Fit: {fit['status']} — {fit['reason']}")

    if fit["status"] != "fit":
        return

    draft = save_draft(draft_outreach(lead))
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
        raise SystemExit("Usage: python -m app.sales.sales <lead-id>")

    main(sys.argv[1])