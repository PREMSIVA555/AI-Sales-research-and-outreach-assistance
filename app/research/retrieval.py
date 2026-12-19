import json
import re
from pathlib import Path
from urllib.parse import urlparse

SOURCE_FILE = Path(__file__).resolve().parents[2] / "data" / "company_sources.json"
STOP_WORDS = {
    "a", "an", "and", "company", "does", "for", "good", "is",
    "it", "of", "research", "the", "to", "us", "what", "fit", "sell", "sells", "selling", "offer", "offers"
}


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.casefold()))


def load_sources(path: Path = SOURCE_FILE) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def source_topic_words(source: dict) -> set[str]:
    path = urlparse(source.get("url") or "").path
    path = path.replace("-", " ").replace("_", " ")
    return words(source["title"] + " " + path)


def search_sources(
    company: str, question: str, sources: list[dict], limit: int = 3
) -> list[dict]:
    question_terms = words(question) - words(company) - STOP_WORDS
    if not question_terms:
        return []

    company_sources = [
        source
        for source in sources
        if source["company"].casefold() == company.casefold()
    ]
    ranked = sorted(
        company_sources,
        key=lambda source: len(question_terms & source_topic_words(source)),
        reverse=True,
    )
    return [
        source
        for source in ranked
        if question_terms & source_topic_words(source)
    ][:limit]