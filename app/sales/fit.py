def assess_fit(lead: dict) -> dict:
    industry = lead.get("industry")
    employee_count = lead.get("employee_count")

    if industry is None or employee_count is None:
        return {
            "status": "unknown",
            "reason": "Industry or employee count is missing.",
        }
    if (
        not isinstance(industry, str)
        or not industry.strip()
        or type(employee_count) is not int
):
        return {
            "status": "unknown",
            "reason": "Industry or employee count is invalid.",
        }
    if industry == "B2B software" and 10 <= employee_count <= 200:
        return {
            "status": "fit",
            "reason": "B2B software company with 10–200 employees.",
        }

    return {
        "status": "not_fit",
        "reason": "Does not match the target industry and employee range.",
    }