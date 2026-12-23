import unittest

import pandas as pd

from src.integration import (compute_tmax_bias, daily_match_counts,
                             merge_daily_sources, merge_monthly_climatology)


def daily(city, date, tmax, source):
    return {"city": city, "date": date, "source": source, "station_id": "station",
            "tmax_c": tmax, "tmin_c": 10.0, "rain_mm": 0.0}


class DailyIntegrationTests(unittest.TestCase):
    def test_outer_match_counts_and_paired_bias(self):
        noaa = pd.DataFrame([
            daily("A", "2005-01-01", 20.0, "NOAA"),
            daily("A", "2005-01-02", 22.0, "NOAA"),
            daily("B", "2005-01-01", 30.0, "NOAA"),
        ])
        meteo = pd.DataFrame([
            daily("A", "2005-01-01", 18.0, "Open-Meteo"),
            daily("A", "2005-01-02", 21.0, "Open-Meteo"),
            daily("A", "2005-01-03", 15.0, "Open-Meteo"),
        ])
        merged = merge_daily_sources(noaa, meteo)
        counts = daily_match_counts(merged, ["A", "B"]).set_index("city")
        self.assertEqual(counts.loc["A"].tolist(), [2, 0, 1])
        self.assertEqual(counts.loc["B"].tolist(), [0, 1, 0])
        self.assertEqual(len(merged), 4)

        bias = compute_tmax_bias(merged, ["A", "B"]).set_index("city")
        self.assertEqual(bias.loc["A", "n_valid_paired_days"], 2)
        self.assertAlmostEqual(bias.loc["A", "noaa_minus_openmeteo_tmax_c"], 1.5)
        self.assertEqual(bias.loc["B", "n_valid_paired_days"], 0)
        self.assertTrue(pd.isna(bias.loc["B", "noaa_minus_openmeteo_tmax_c"]))


class MonthlyIntegrationTests(unittest.TestCase):
    def test_month_names_differences_and_wikipedia_period(self):
        climate = pd.DataFrame([{
            "city": "A", "source": "Open-Meteo", "month": 1,
            "tmax_c": 20.0, "tmin_c": 10.0, "rain_mm": 5.0,
            "tmax_low_coverage": False, "tmin_low_coverage": False,
            "rain_low_coverage": False,
        }])
        wiki = pd.DataFrame([{
            "city": "A", "month": "Jan", "tmax_c": 18.0, "tmin_c": 9.0,
            "rain_mm": 8.0, "source_period": "1991–2020", "footnotes": "[1]",
        }])
        result = merge_monthly_climatology(climate, wiki).iloc[0]
        self.assertEqual(result["month"], "Jan")
        self.assertEqual(result["tmax_c_difference"], 2.0)
        self.assertEqual(result["tmin_c_difference"], 1.0)
        self.assertEqual(result["rain_mm_difference"], -3.0)
        self.assertEqual(result["source_period"], "1991–2020")
        self.assertEqual(result["_merge"], "both")


if __name__ == "__main__":
    unittest.main()
