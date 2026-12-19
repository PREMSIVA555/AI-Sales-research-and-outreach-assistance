import json
from pathlib import Path



SOURCE_FILE = Path(__file__).resolve().parents[2] / "data" / "leads.json"

def load_leads(path: Path = SOURCE_FILE) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def get_lead(lead_id : str , leads : list[dict]) -> dict | None:

    for lead in leads:
        if lead["id"] == lead_id:
            return lead
            

    return None

        


