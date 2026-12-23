import unittest

import pandas as pd

from src.validation import (check_daily_constraints, check_low_coverage_frames,
                            check_source_reconciliation)


class DailyValidationTests(unittest.TestCase):
    def test_invalid_values_duplicates_and_dates_are_reported(self):
        daily = pd.DataFrame([
            {"city": "Cairo", "date": "2009-01-01", "source": "NOAA",
             "tmax_c": 70.0, "tmin_c": 80.0, "rain_mm": -1.0},
            {"city": "Cairo", "date": "2009-01-01", "source": "NOAA",
             "tmax_c": 70.0, "tmin_c": 80.0, "rain_mm": -1.0},
        ])
        results = {result.name: result for result in check_daily_constraints(daily)}
        self.assertEqual(results["Unique [city, date, source]"].failing_rows, 2)
        self.assertEqual(results["Dates parse and lie inside configured period"].failing_rows, 2)
        self.assertEqual(results["TMIN <= TMAX when both are present"].failing_rows, 2)
        self.assertEqual(results["TMAX within [-20, 60] °C"].failing_rows, 2)
        self.assertEqual(results["TMIN within [-20, 60] °C"].failing_rows, 2)
        self.assertEqual(results["Rain >= 0 mm"].failing_rows, 2)
        self.assertFalse(results["Exactly 10 configured cities present"].passed)

    def test_missing_values_do_not_fail_value_constraints(self):
        daily = pd.DataFrame([{
            "city": "Cairo", "date": "2005-01-01", "source": "NOAA",
            "tmax_c": None, "tmin_c": None, "rain_mm": None,
        }])
        results = {result.name: result for result in check_daily_constraints(daily)}
        self.assertTrue(results["TMIN <= TMAX when both are present"].passed)
        self.assertTrue(results["TMAX within [-20, 60] °C"].passed)
        self.assertTrue(results["TMIN within [-20, 60] °C"].passed)
        self.assertTrue(results["Rain >= 0 mm"].passed)


class CoverageAndReconciliationTests(unittest.TestCase):
    def test_inconsistent_low_coverage_flag_is_detected(self):
        frame = pd.DataFrame([
            {"tmax_n_valid_days": 10, "tmax_expected_days": 365,
             "tmax_low_coverage": False},
            {"tmax_n_valid_days": 0, "tmax_expected_days": 31,
             "tmax_low_coverage": True},
        ])
        result = check_low_coverage_frames({"test.csv": frame})
        self.assertFalse(result.passed)
        self.assertEqual(result.failing_rows, 1)

    def test_source_row_reconciliation_reports_difference(self):
        daily = pd.DataFrame({"source": ["Open-Meteo"]})
        result = check_source_reconciliation(
            daily, pd.DataFrame({"source": ["NOAA"]}),
            pd.DataFrame({"source": ["Open-Meteo"]}),
        )
        self.assertFalse(result.passed)
        self.assertEqual(result.failing_rows, 1)
        self.assertIn("NOAA", result.examples)


if __name__ == "__main__":
    unittest.main()
