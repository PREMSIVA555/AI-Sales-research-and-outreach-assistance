from lead_store import get_lead_from_db
from leads import get_lead


def execute_tool(name: str, arguments: object) -> dict:
    if name != "get_lead":
        return {"ok": False, "error": f"Unknown tool: {name}"}

    if not isinstance(arguments, dict) or set(arguments) != {"lead_id"}:
        return {"ok": False, "error": "get_lead requires only lead_id"}

    lead_id = arguments["lead_id"]
    if not isinstance(lead_id, str) or not lead_id.strip():
        return {"ok": False, "error": "lead_id must be a nonempty string"}

    lead = get_lead_from_db(lead_id)
    if lead is None:
        return {"ok": False, "error": f"Unknown lead ID: {lead_id}"}

    return {"ok": True, "lead": lead}