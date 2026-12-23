import unittest

from src.scraping import metric_row_kind, normalize_number, parse_cell


class NumericCellTests(unittest.TestCase):
    def test_celsius_first(self):
        result = parse_cell("18.9 (66.0)", "Mean daily maximum °C (°F)", "temperature")
        self.assertEqual(result.value, 18.9)
        self.assertIsNone(result.reject_reason)

    def test_celsius_second(self):
        result = parse_cell("66.0 (18.9)", "Mean daily maximum °F (°C)", "temperature")
        self.assertEqual(result.value, 18.9)

    def test_metric_second_from_cell_units(self):
        result = parse_cell("66.0 °F (18.9 °C)", "Mean daily maximum", "temperature")
        self.assertEqual(result.value, 18.9)

    def test_unicode_minus(self):
        for minus in ("−", "–", "—", "‑"):
            with self.subTest(minus=minus):
                result = parse_cell(f"{minus}2.4 (27.7)", "Mean daily minimum °C (°F)", "temperature")
                self.assertEqual(result.value, -2.4)

    def test_unicode_minus_in_metric_second_position(self):
        result = parse_cell("27.7 (−2.4)", "Mean daily minimum °F (°C)", "temperature")
        self.assertEqual(result.value, -2.4)

    def test_numeric_footnote(self):
        result = parse_cell("18.9 (66.0) [185]", "Mean daily maximum °C (°F)", "temperature")
        self.assertEqual(result.value, 18.9)
        self.assertEqual(result.footnotes, ["[185]"])

    def test_named_footnote_and_thousands_separators(self):
        result = parse_cell("1,234.5 (48,816.14) [note 1]", "Average precipitation mm (inches)", "precipitation")
        self.assertEqual(result.value, 1234.5)
        self.assertEqual(result.footnotes, ["[note 1]"])

    def test_space_and_narrow_space_thousands_separators(self):
        self.assertEqual(normalize_number("1 234.5"), 1234.5)
        self.assertEqual(normalize_number("1 234.5"), 1234.5)
        self.assertEqual(normalize_number("1 234.5"), 1234.5)

    def test_precipitation_mm_second(self):
        result = parse_cell("0.19 (4.8)", "Average precipitation inches (mm)", "precipitation")
        self.assertEqual(result.value, 4.8)

    def test_dagger_footnote(self):
        result = parse_cell("4.8 (0.19)†", "Average precipitation mm (inches)", "precipitation")
        self.assertEqual(result.value, 4.8)
        self.assertEqual(result.footnotes, ["†"])

    def test_missing_cell(self):
        result = parse_cell("—", "Mean daily maximum °C (°F)", "temperature")
        self.assertIsNone(result.value)
        self.assertEqual(result.reject_reason, "missing_cell")

    def test_unparsed_cell(self):
        result = parse_cell("trace", "Average precipitation mm (inches)", "precipitation")
        self.assertIsNone(result.value)
        self.assertEqual(result.reject_reason, "unparsed_cell")


class RowSelectionTests(unittest.TestCase):
    def test_target_rows(self):
        self.assertEqual(metric_row_kind("Mean daily maximum °C (°F)"), "tmax_c")
        self.assertEqual(metric_row_kind("Mean daily minimum °C (°F)"), "tmin_c")
        self.assertEqual(metric_row_kind("Average precipitation mm (inches)"), "rain_mm")
        self.assertEqual(metric_row_kind("Average rainfall mm (inches)"), "rain_mm")

    def test_precipitation_days_is_not_rain_amount(self):
        self.assertIsNone(metric_row_kind("Average precipitation days (≥ 1.0 mm)"))
        self.assertIsNone(metric_row_kind("Average rainy days (≥ 1 mm)"))

    def test_daily_mean_is_not_maximum_or_minimum(self):
        self.assertIsNone(metric_row_kind("Daily mean °C (°F)"))


if __name__ == "__main__":
    unittest.main()
