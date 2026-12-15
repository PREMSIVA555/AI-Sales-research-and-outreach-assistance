import sys

from approval import review_and_queue
from fit import assess_fit
from leads import get_lead, load_leads
from outreach import draft_outreach


def main(lead_id: str) -> None:
    leads = load_leads()
    lead = get_lead(lead_id, leads)

    if lead is None:
        print(f"Unknown lead ID: {lead_id}")
        return

    fit = assess_fit(lead)
    print(f"Fit: {fit['status']} — {fit['reason']}")

    if fit["status"] != "fit":
        return

    draft = draft_outreach(lead)
    outbox = []  # Temporary: Phase 4 will store this in Postgres.
    result = review_and_queue(draft, outbox, input)

    if result["status"] == "queued":
        print("Approved and added to the local outbox.")
    else:
        print("Not approved. Nothing was added to the outbox.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python sales.py <lead-id>")

    main(sys.argv[1])