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

    def test_custom_icp_overrides_default(self):
        lead = {"industry": "Retail", "employee_count": 500}
        icp = {"industry": "retail", "min_employees": 100, "max_employees": 1000}
        self.assertEqual(assess_fit(lead, icp)["status"], "fit")
        self.assertEqual(assess_fit({"industry": "B2B software", "employee_count": 35}, icp)["status"], "not_fit")

if __name__ == "__main__":
    unittest.main()