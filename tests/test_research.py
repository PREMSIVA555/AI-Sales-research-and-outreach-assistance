import unittest
from unittest.mock import patch

from app.research import research


SOURCE = {
    "id": "web-1",
    "company": "HubSpot",
    "title": "HubSpot products",
    "url": "https://www.hubspot.com/products",
    "text": "HubSpot lists marketing, sales, and service software.",
}


class GroundedAnswerTests(unittest.TestCase):
    def setUp(self) -> None:
        search_patch = patch.object(
            research, "search_company", return_value=[SOURCE]
        )
        select_patch = patch.object(
            research, "search_sources", return_value=[SOURCE]
        )
        model_patch = patch.object(research, "ask_model")

        self.search = search_patch.start()
        self.select = select_patch.start()
        self.model = model_patch.start()

        for item in (search_patch, select_patch, model_patch):
            self.addCleanup(item.stop)

    def test_no_evidence_does_not_call_model(self) -> None:
        self.select.return_value = []

        answer = research.answer_question("HubSpot", "What does it sell?")

        self.assertIn("I don't know", answer)
        self.assertIn("Sources: none", answer)
        self.model.assert_not_called()

    def test_cited_answer_shows_source_url(self) -> None:
        self.model.return_value = "It sells sales software [web-1]."

        answer = research.answer_question("HubSpot", "What does it sell?")

        self.assertIn("It sells sales software [web-1].", answer)
        self.assertIn(SOURCE["url"], answer)
        prompt = self.model.call_args.args[0]
        self.assertIn(SOURCE["text"], prompt)

    def test_unknown_citation_is_rejected(self) -> None:
        self.model.return_value = "It sells sales software [web-99]."

        answer = research.answer_question("HubSpot", "What does it sell?")

        self.assertTrue(answer.startswith(research.ABSTAIN))

    def test_answer_without_citation_is_rejected(self) -> None:
        self.model.return_value = "It sells sales software."

        answer = research.answer_question("HubSpot", "What does it sell?")

        self.assertTrue(answer.startswith(research.ABSTAIN))
    def test_decorative_citation_is_normalized(self) -> None:
        self.model.return_value = "It sells sales software【web-1】."

        answer = research.answer_question("HubSpot", "What does it sell?")

        self.assertIn("software[web-1].", answer)
        self.assertIn(SOURCE["url"], answer)


if __name__ == "__main__":
    unittest.main()