"""
Offline transformation of cleaned daily data into monthly, yearly, hot-day,
and 2005-2008 monthly-climatology datasets. Inputs are limited to data/interim/.

Temperatures are means of valid daily values. Rain is summed within each
month/year; climatological rain is the mean of the four yearly monthly totals.
All-missing values stay null. A column is low-coverage when it has no valid
values or more than 30 expected days are unusable in the aggregate.
"""
from __future__ import annotations

import logging
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
with (PROJECT_ROOT / "config.yaml").open(encoding="utf-8") as handle:
    CONFIG = yaml.safe_load(handle)
INTERIM_DIR = PROJECT_ROOT / CONFIG["paths"]["interim_dir"]
PERIOD_START = pd.Timestamp(CONFIG["project"]["period_start"])
PERIOD_END = pd.Timestamp(CONFIG["project"]["period_end"])
HOT_DAY_THRESHOLD_C = float(CONFIG["thresholds"]["hot_day_threshold_c"])
VALUE_COLUMNS = ("tmax_c", "tmin_c", "rain_mm")
LOGGER = logging.getLogger("transformation")


def configure_logging() -> None:
    path = PROJECT_ROOT / CONFIG["paths"]["logs_dir"] / "pipeline.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s UTC - %(levelname)s - %(message)s")
    formatter.converter = time.gmtime
    logging.basicConfig(level=logging.INFO, handlers=[
        logging.FileHandler(path), logging.StreamHandler(sys.stdout)
    ], force=True)
    for handler in logging.getLogger().handlers:
        handler.setFormatter(formatter)


def aggregate_column(values: pd.Series, column: str) -> float:
    """Aggregate without converting an entirely missing series to zero."""
    numeric = pd.to_numeric(values, errors="coerce")
    if numeric.notna().sum() == 0:
        return float("nan")
    return float(numeric.sum()) if column == "rain_mm" else float(numeric.mean())


def summarize_period(frame: pd.DataFrame) -> dict[str, Any]:
    """Summarize one complete calendar period, independently for each column."""
    result: dict[str, Any] = {}
    expected_days = len(frame)
    for column in VALUE_COLUMNS:
        prefix = column.removesuffix("_c").removesuffix("_mm")
        values = pd.to_numeric(frame[column], errors="coerce")
        n_valid = int(values.notna().sum())
        result[column] = aggregate_column(values, column)
        result[f"{prefix}_n_valid_days"] = n_valid
        result[f"{prefix}_expected_days"] = expected_days
        result[f"{prefix}_low_coverage"] = n_valid == 0 or expected_days - n_valid > 30
    return result


def count_hot_days(frame: pd.DataFrame, threshold_c: float = HOT_DAY_THRESHOLD_C) -> float:
    """Count strictly-hot valid days; return null when TMAX is entirely missing."""
    values = pd.to_numeric(frame["tmax_c"], errors="coerce")
    if values.notna().sum() == 0:
        return float("nan")
    return float(values.gt(threshold_c).sum())


def load_daily() -> pd.DataFrame:
    paths = [INTERIM_DIR / "noaa_clean.csv", INTERIM_DIR / "openmeteo_clean.csv"]
    frames = []
    for path in paths:
        frame = pd.read_csv(path, dtype={"station_id": "string"})
        frame["date"] = pd.to_datetime(frame["date"], format="%Y-%m-%d", errors="raise")
        frames.append(frame)
    daily = pd.concat(frames, ignore_index=True)
    if daily.duplicated(["city", "source", "date"]).any():
        raise ValueError("Duplicate city/source/date rows in cleaned input")
    if not daily["date"].between(PERIOD_START, PERIOD_END).all():
        raise ValueError("Cleaned input contains dates outside the configured period")

    expected_cities = [city["name"] for city in CONFIG["cities"]]
    expected_pairs = {(city["name"], "Open-Meteo") for city in CONFIG["cities"]}
    expected_pairs |= {(city["name"], "NOAA") for city in CONFIG["cities"]
                       if city["noaa_station_id"]}
    actual_pairs = set(daily[["city", "source"]].itertuples(index=False, name=None))
    if actual_pairs != expected_pairs or set(daily["city"]) != set(expected_cities):
        raise ValueError("Cleaned city/source combinations do not match config.yaml")

    # A complete expected calendar retains periods with no accepted daily rows.
    pairs = pd.DataFrame(sorted(expected_pairs), columns=["city", "source"])
    dates = pd.DataFrame({"date": pd.date_range(PERIOD_START, PERIOD_END, freq="D")})
    calendar = pairs.merge(dates, how="cross")
    complete = calendar.merge(daily[["city", "source", "date", *VALUE_COLUMNS]],
                              on=["city", "source", "date"], how="left", validate="one_to_one")
    complete["year"] = complete["date"].dt.year
    complete["month"] = complete["date"].dt.month
    return complete


def aggregate_periods(daily: pd.DataFrame, period_columns: list[str]) -> pd.DataFrame:
    rows = []
    group_columns = ["city", "source", *period_columns]
    for keys, group in daily.groupby(group_columns, sort=True):
        row = dict(zip(group_columns, keys))
        row.update(summarize_period(group))
        rows.append(row)
    return pd.DataFrame(rows)


def build_hot_days(daily: pd.DataFrame, threshold_c: float = HOT_DAY_THRESHOLD_C) -> pd.DataFrame:
    rows = []
    group_columns = ["city", "source", "year"]
    for keys, group in daily.groupby(group_columns, sort=True):
        row = dict(zip(group_columns, keys))
        tmax_summary = summarize_period(group)
        row.update({
            "hot_day_threshold_c": threshold_c,
            "hot_days": count_hot_days(group, threshold_c),
            "tmax_n_valid_days": tmax_summary["tmax_n_valid_days"],
            "tmax_expected_days": tmax_summary["tmax_expected_days"],
            "tmax_low_coverage": tmax_summary["tmax_low_coverage"],
        })
        rows.append(row)
    result = pd.DataFrame(rows)
    result["hot_days"] = result["hot_days"].astype("Int64")
    return result


def build_monthly_climatology(monthly: pd.DataFrame) -> pd.DataFrame:
    """Average the four monthly values per calendar month, ignoring missing years."""
    rows = []
    for (city, source, month), group in monthly.groupby(["city", "source", "month"], sort=True):
        row: dict[str, Any] = {"city": city, "source": source, "month": month}
        for column in VALUE_COLUMNS:
            prefix = column.removesuffix("_c").removesuffix("_mm")
            values = pd.to_numeric(group[column], errors="coerce")
            n_valid_days = int(group[f"{prefix}_n_valid_days"].sum())
            expected_days = int(group[f"{prefix}_expected_days"].sum())
            # Monthly rain values are totals, so this mean is the mean yearly
            # monthly total, not a mean of daily rainfall or a four-year sum.
            row[column] = float(values.mean()) if values.notna().any() else float("nan")
            row[f"{prefix}_n_valid_days"] = n_valid_days
            row[f"{prefix}_expected_days"] = expected_days
            row[f"{prefix}_low_coverage"] = n_valid_days == 0 or expected_days - n_valid_days > 30
        rows.append(row)
    return pd.DataFrame(rows)


def validate_outputs(monthly: pd.DataFrame, yearly: pd.DataFrame,
                     hot_days: pd.DataFrame, climatology: pd.DataFrame,
                     daily: pd.DataFrame) -> None:
    expected_pairs = daily[["city", "source"]].drop_duplicates().shape[0]
    assert len(monthly) == expected_pairs * 4 * 12
    assert len(yearly) == expected_pairs * 4
    assert len(hot_days) == expected_pairs * 4
    assert len(climatology) == expected_pairs * 12
    for frame, keys in ((monthly, ["city", "source", "year", "month"]),
                        (yearly, ["city", "source", "year"]),
                        (hot_days, ["city", "source", "year"]),
                        (climatology, ["city", "source", "month"])):
        assert not frame.duplicated(keys).any()
        for column in VALUE_COLUMNS:
            if column not in frame:
                continue
            prefix = column.removesuffix("_c").removesuffix("_mm")
            all_missing = frame[f"{prefix}_n_valid_days"].eq(0)
            assert frame.loc[all_missing, column].isna().all()
    assert hot_days.loc[hot_days["tmax_n_valid_days"].eq(0), "hot_days"].isna().all()
    openmeteo_cities = set(hot_days.loc[hot_days["source"].eq("Open-Meteo"), "city"])
    assert openmeteo_cities == set(CONFIG["project"]["target_cities"])


def print_requested_tables(yearly: pd.DataFrame, hot_days: pd.DataFrame) -> None:
    tmax = yearly.pivot(index=["city", "year"], columns="source", values="tmax_c").reset_index()
    tmax.columns.name = None
    tmax = tmax.rename(columns={"Open-Meteo": "openmeteo_tmax_c", "NOAA": "noaa_tmax_c"})
    noaa_quality = yearly[yearly["source"].eq("NOAA")][
        ["city", "year", "tmax_n_valid_days", "tmax_low_coverage"]
    ].rename(columns={"tmax_n_valid_days": "noaa_tmax_n_valid_days",
                      "tmax_low_coverage": "noaa_tmax_low_coverage"})
    om_quality = yearly[yearly["source"].eq("Open-Meteo")][
        ["city", "year", "tmax_n_valid_days"]
    ].rename(columns={"tmax_n_valid_days": "openmeteo_tmax_n_valid_days"})
    tmax = tmax.merge(om_quality, on=["city", "year"], how="left")
    tmax = tmax.merge(noaa_quality, on=["city", "year"], how="left")
    print("\nYEARLY TMAX: OPEN-METEO VS NOAA")
    print(tmax.to_string(index=False, float_format=lambda value: f"{value:.3f}"))

    selected = hot_days[hot_days["city"].isin(["Cairo", "Aswan"])]
    print(f"\nHOT DAYS (TMAX > {HOT_DAY_THRESHOLD_C:g}°C): CAIRO AND ASWAN")
    print(selected.to_string(index=False))


def write_csv(frame: pd.DataFrame, filename: str) -> None:
    frame.to_csv(INTERIM_DIR / filename, index=False, float_format="%.6f")


def main() -> int:
    configure_logging()
    LOGGER.info("Starting OFFLINE transformation; inputs are limited to data/interim/")
    daily = load_daily()
    monthly = aggregate_periods(daily, ["year", "month"])
    yearly = aggregate_periods(daily, ["year"])
    hot_days = build_hot_days(daily)
    climatology = build_monthly_climatology(monthly)
    validate_outputs(monthly, yearly, hot_days, climatology, daily)

    write_csv(monthly, "monthly_aggregates.csv")
    write_csv(yearly, "yearly_aggregates.csv")
    write_csv(hot_days, "hot_days_per_year.csv")
    write_csv(climatology, "monthly_climatology.csv")
    print_requested_tables(yearly, hot_days)
    LOGGER.info("Transformation complete: monthly=%d yearly=%d hot_day_rows=%d climatology=%d",
                len(monthly), len(yearly), len(hot_days), len(climatology))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
