import json
import os
import sys

from tavily import TavilyClient
from app.research.retrieval import words, STOP_WORDS


def search_company(
    company: str, question: str, official_domain: str | None = None
) -> list[dict]:
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        raise SystemExit("Set TAVILY_API_KEY before searching.")
    terms = words(question) - words(company) - STOP_WORDS
    query = f'"{company}" {" ".join(sorted(terms))}'
    options = {
        "query": query,
        "search_depth": "basic",
        "max_results": 5,
        "include_answer": False,
    }
    if official_domain:
        options["include_domains"] = [official_domain]

    response = TavilyClient(api_key=api_key).search(**options)

    return [
        {
            "id": f"web-{number}",
            "company": company,
            "title": result["title"],
            "url": result["url"],
            "text": result["content"],
        }
        for number, result in enumerate(response.get("results", []), start=1)
        if result.get("url") and result.get("content")
    ]


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        raise SystemExit(
            'Usage: python -m app.research.live_search "Company" "Question" [official-domain]'
        )

    domain = sys.argv[3] if len(sys.argv) == 4 else None
    print(json.dumps(search_company(sys.argv[1], sys.argv[2], domain), indent=2))