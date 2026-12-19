import unittest

from app.sales.fit import assess_fit


class FitTests(unittest.TestCase):
    def test_matching_lead(self):
        lead = {"industry": "B2B software", "employee_count": 35}
        self.assertEqual(assess_fit(lead)["status"], "fit")

    def test_nonmatching_lead(self):
        lead = {"industry": "Retail", "employee_count": 500}
        self.assertEqual(assess_fit(lead)["status"], "not_fit")

    def test_missing_information(self):
        lead = {"industry": "B2B software"}
        self.assertEqual(assess_fit(lead)["status"], "unknown")
    def test_string_employee_count_is_unknown(self):
        lead = {"industry": "B2B software", "employee_count": "35"}
        self.assertEqual(assess_fit(lead)["status"], "unknown")

    def test_empty_industry_is_unknown(self):
        lead = {"industry": "", "employee_count": 35}
        self.assertEqual(assess_fit(lead)["status"], "unknown")

if __name__ == "__main__":
    unittest.main()