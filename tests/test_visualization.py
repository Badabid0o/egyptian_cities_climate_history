import unittest

import pandas as pd

from src.visualization import VALUE_COLUMNS, compute_missing_shares


class MissingShareTests(unittest.TestCase):
    def test_same_expected_denominator_and_honest_qflag_increase(self):
        expected = pd.DataFrame({
            "city": ["A", "A"],
            "source": ["NOAA", "NOAA"],
            "date": pd.to_datetime(["2005-01-01", "2005-01-02"]),
        })
        raw = expected.copy()
        raw["tmax_c"] = [400.0, 410.0]
        raw["tmin_c"] = [200.0, None]
        raw["rain_mm"] = [0.0, None]
        clean = expected.copy()
        clean["tmax_c"] = [40.0, None]  # second numeric raw value was QFLAG-rejected
        clean["tmin_c"] = [20.0, None]
        clean["rain_mm"] = [0.0, None]

        result = compute_missing_shares(expected, raw, clean).set_index("column")
        self.assertTrue(result["denominator_slots"].eq(len(expected)).all())
        self.assertEqual(result.loc["TMAX", "before_missing_slots"], 0)
        self.assertEqual(result.loc["TMAX", "after_missing_slots"], 1)
        self.assertEqual(result.loc["TMAX", "before_missing_share"], 0.0)
        self.assertEqual(result.loc["TMAX", "after_missing_share"], 50.0)
        for column in ("TMIN", "PRCP"):
            self.assertEqual(result.loc[column, "before_missing_slots"],
                             result.loc[column, "after_missing_slots"])

    def test_absent_raw_date_counts_missing_before_and_after(self):
        expected = pd.DataFrame({
            "city": ["A", "A"], "source": ["NOAA", "NOAA"],
            "date": pd.to_datetime(["2005-01-01", "2005-01-02"]),
        })
        present = expected.iloc[[0]].copy()
        for frame in (present,):
            for column in VALUE_COLUMNS:
                frame[column] = 1.0
        result = compute_missing_shares(expected, present, present).set_index("column")
        for column in ("TMAX", "TMIN", "PRCP"):
            self.assertEqual(result.loc[column, "before_missing_slots"], 1)
            self.assertEqual(result.loc[column, "after_missing_slots"], 1)
            self.assertEqual(result.loc[column, "denominator_slots"], 2)


if __name__ == "__main__":
    unittest.main()
