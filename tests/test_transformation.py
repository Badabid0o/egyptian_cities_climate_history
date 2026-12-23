import unittest

import pandas as pd

from src.transformation import (build_monthly_climatology, count_hot_days,
                                summarize_period)


def daily_frame(tmax, tmin, rain):
    return pd.DataFrame({"tmax_c": tmax, "tmin_c": tmin, "rain_mm": rain})


class AggregationTests(unittest.TestCase):
    def test_rain_is_a_total_not_a_daily_average(self):
        result = summarize_period(daily_frame([20.0, 21.0, 22.0],
                                              [10.0, 11.0, 12.0], [1.0, 2.0, None]))
        self.assertEqual(result["rain_mm"], 3.0)
        self.assertEqual(result["rain_n_valid_days"], 2)
        self.assertFalse(result["rain_low_coverage"])

    def test_all_missing_period_stays_missing_not_zero(self):
        result = summarize_period(daily_frame([None, None], [None, None], [None, None]))
        for column in ("tmax_c", "tmin_c", "rain_mm"):
            with self.subTest(column=column):
                self.assertTrue(pd.isna(result[column]))
        self.assertEqual(result["tmax_n_valid_days"], 0)
        self.assertEqual(result["tmin_n_valid_days"], 0)
        self.assertEqual(result["rain_n_valid_days"], 0)
        self.assertTrue(result["tmax_low_coverage"])
        self.assertTrue(result["tmin_low_coverage"])
        self.assertTrue(result["rain_low_coverage"])

    def test_low_coverage_is_independent_per_column(self):
        result = summarize_period(daily_frame([20.0, 21.0], [None, None], [0.0, None]))
        self.assertFalse(result["tmax_low_coverage"])
        self.assertTrue(result["tmin_low_coverage"])
        self.assertFalse(result["rain_low_coverage"])


class HotDayTests(unittest.TestCase):
    def test_count_is_strictly_above_threshold_and_ignores_missing(self):
        frame = daily_frame([39.9, 40.0, 40.1, 42.0, None], [10] * 5, [0] * 5)
        self.assertEqual(count_hot_days(frame, 40.0), 2.0)

    def test_all_missing_tmax_has_missing_hot_day_count(self):
        frame = daily_frame([None, None], [10, 11], [0, 0])
        self.assertTrue(pd.isna(count_hot_days(frame, 40.0)))


class ClimatologyTests(unittest.TestCase):
    def test_rain_averages_yearly_monthly_totals(self):
        rows = []
        for year, rain in ((2005, 3.0), (2006, 5.0), (2007, None), (2008, 7.0)):
            valid = 0 if rain is None else 31
            rows.append({
                "city": "Test", "source": "Open-Meteo", "year": year, "month": 1,
                "tmax_c": 20.0 if valid else None, "tmin_c": 10.0 if valid else None,
                "rain_mm": rain,
                "tmax_n_valid_days": valid, "tmax_expected_days": 31,
                "tmax_low_coverage": not valid,
                "tmin_n_valid_days": valid, "tmin_expected_days": 31,
                "tmin_low_coverage": not valid,
                "rain_n_valid_days": valid, "rain_expected_days": 31,
                "rain_low_coverage": not valid,
            })
        result = build_monthly_climatology(pd.DataFrame(rows)).iloc[0]
        self.assertEqual(result["rain_mm"], 5.0)  # mean(3, 5, 7), not sum or daily mean
        self.assertEqual(result["rain_n_valid_days"], 93)
        self.assertEqual(result["rain_expected_days"], 124)
        self.assertTrue(result["rain_low_coverage"])  # one missing January = 31 unusable days


if __name__ == "__main__":
    unittest.main()
