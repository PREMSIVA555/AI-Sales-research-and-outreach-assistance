DEFAULT_ICP = {
    "industry": "B2B software",
    "min_employees": 10,
    "max_employees": 200,
}


def assess_fit(lead: dict, icp: dict | None = None) -> dict:
    rules = icp or DEFAULT_ICP
    target_industry = rules["industry"]
    min_employees = rules["min_employees"]
    max_employees = rules["max_employees"]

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
    if (
        industry.casefold() == target_industry.casefold()
        and min_employees <= employee_count <= max_employees
    ):
        return {
            "status": "fit",
            "reason": f"{target_industry} company with {min_employees}–{max_employees} employees.",
        }

    return {
        "status": "not_fit",
        "reason": f"Does not match the target ICP ({target_industry}, {min_employees}–{max_employees} employees).",
    }