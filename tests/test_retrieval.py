import unittest

from app.research.retrieval import search_sources


class SourceSelectionTests(unittest.TestCase):
    def test_ignores_product_words_in_unrelated_page_menu(self) -> None:
        sources = [
            {
                "company": "HubSpot",
                "title": "2017 Sell Like a Human Sweepstake Official Rules",
                "url": "https://www.hubspot.com/2017-sell-like-a-human-sweepstake-official-rules",
                "text": "Products: Marketing Hub, Sales Hub, Service Hub",
            },
            {
                "company": "HubSpot",
                "title": "Explore HubSpot Products",
                "url": "https://www.hubspot.com/products",
                "text": "Marketing, sales, and service software.",
            },
        ]

        selected = search_sources(
            "HubSpot", "What products does it sell?", sources
        )

        self.assertEqual(
            [source["url"] for source in selected],
            ["https://www.hubspot.com/products"],
        )


if __name__ == "__main__":
    unittest.main()