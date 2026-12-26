from app.sales.fit import assess_fit


def draft_outreach(lead: dict, icp: dict | None = None) -> dict:
    fit = assess_fit(lead, icp)

    if fit["status"] != "fit":
        raise ValueError(f"Cannot draft outreach: fit status is {fit['status']}.")

    contact_name = lead["contact_name"]
    company = lead["company"]

    return {
        "lead_id": lead["id"],
        "to": lead["contact_email"],
        "subject": f"Introduction for {company}",
        "body": (
            f"Hi {contact_name},\n\n"
            f"I'm reaching out to learn whether our offering could be useful "
            f"to {company}. Would you be open to a short conversation?\n\n"
            "Best,\nSales Team"
        ),
        "status": "draft",
    }