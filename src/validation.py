"""Offline, non-destructive validation of integrated climate outputs."""
from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
with (PROJECT_ROOT / "config.yaml").open(encoding="utf-8") as handle:
    CONFIG = yaml.safe_load(handle)
INTERIM_DIR = PROJECT_ROOT / CONFIG["paths"]["interim_dir"]
FINAL_DIR = PROJECT_ROOT / CONFIG["paths"]["final_dir"]
REPORTS_DIR = PROJECT_ROOT / CONFIG["paths"]["reports_dir"]
PERIOD_START = pd.Timestamp(CONFIG["project"]["period_start"])
PERIOD_END = pd.Timestamp(CONFIG["project"]["period_end"])
MIN_TEMP = float(CONFIG["thresholds"]["min_temp_celsius"])
MAX_TEMP = float(CONFIG["thresholds"]["max_temp_celsius"])
CITIES = CONFIG["project"]["target_cities"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
LOGGER = logging.getLogger("validation")


@dataclass
class CheckResult:
    name: str
    passed: bool
    failing_rows: int
    examples: str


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


def examples_from_rows(frame: pd.DataFrame, columns: list[str], limit: int = 3) -> str:
    available = [column for column in columns if column in frame.columns]
    records = frame[available].head(limit).to_dict("records") if available else []
    return "; ".join(str(record) for record in records)


def row_check(name: str, failures: pd.DataFrame, example_columns: list[str]) -> CheckResult:
    return CheckResult(name, failures.empty, len(failures),
                       examples_from_rows(failures, example_columns))


def check_daily_constraints(daily: pd.DataFrame) -> list[CheckResult]:
    keys = ["city", "date", "source"]
    duplicate_mask = daily.duplicated(keys, keep=False)
    dates = pd.to_datetime(daily["date"], errors="coerce")
    bad_dates = dates.isna() | ~dates.between(PERIOD_START, PERIOD_END)
    tmax = pd.to_numeric(daily["tmax_c"], errors="coerce")
    tmin = pd.to_numeric(daily["tmin_c"], errors="coerce")
    rain = pd.to_numeric(daily["rain_mm"], errors="coerce")
    bad_tmax = tmax.notna() & ~tmax.between(MIN_TEMP, MAX_TEMP)
    bad_tmin = tmin.notna() & ~tmin.between(MIN_TEMP, MAX_TEMP)
    bad_order = tmax.notna() & tmin.notna() & tmin.gt(tmax)
    bad_rain = rain.notna() & rain.lt(0)

    present = set(daily["city"].dropna().unique())
    missing = sorted(set(CITIES) - present)
    unexpected = sorted(present - set(CITIES))
    city_examples = []
    if missing:
        city_examples.append(f"missing configured cities: {missing}")
    if unexpected:
        city_examples.append(f"unexpected cities: {unexpected}")
    city_failures = len(missing) + len(unexpected)
    city_result = CheckResult("Exactly 10 configured cities present", city_failures == 0,
                              city_failures, "; ".join(city_examples))
    return [
        row_check("Unique [city, date, source]", daily[duplicate_mask], keys),
        row_check("Dates parse and lie inside configured period", daily[bad_dates], keys),
        city_result,
        row_check("TMIN <= TMAX when both are present", daily[bad_order],
                  [*keys, "tmax_c", "tmin_c"]),
        row_check(f"TMAX within [{MIN_TEMP:g}, {MAX_TEMP:g}] °C", daily[bad_tmax],
                  [*keys, "tmax_c"]),
        row_check(f"TMIN within [{MIN_TEMP:g}, {MAX_TEMP:g}] °C", daily[bad_tmin],
                  [*keys, "tmin_c"]),
        row_check("Rain >= 0 mm", daily[bad_rain], [*keys, "rain_mm"]),
    ]


def check_source_reconciliation(daily: pd.DataFrame, noaa: pd.DataFrame,
                                openmeteo: pd.DataFrame) -> CheckResult:
    expected = {"NOAA": len(noaa), "Open-Meteo": len(openmeteo)}
    actual = daily["source"].value_counts().to_dict()
    sources = sorted(set(expected) | set(actual))
    differences = {source: {"expected": expected.get(source, 0),
                            "actual": actual.get(source, 0)} for source in sources
                   if actual.get(source, 0) != expected.get(source, 0)}
    failing = sum(abs(actual.get(source, 0) - expected.get(source, 0)) for source in sources)
    return CheckResult("Daily row reconciliation per source", not differences, failing,
                       str(differences) if differences else "")


def check_wikipedia_months(wikipedia: pd.DataFrame) -> CheckResult:
    failures = []
    expected = set(MONTHS)
    for city in CITIES:
        group = wikipedia[wikipedia["city"].eq(city)]
        observed = set(group["month"].dropna())
        if len(group) != 12 or observed != expected or group["month"].duplicated().any():
            failures.append({"city": city, "rows": len(group),
                             "missing_months": sorted(expected - observed),
                             "unexpected_months": sorted(observed - expected)})
    unexpected_cities = sorted(set(wikipedia["city"].dropna()) - set(CITIES))
    failures.extend({"unexpected_city": city} for city in unexpected_cities)
    frame = pd.DataFrame(failures)
    return CheckResult("Exactly 12 distinct Wikipedia months per city", not failures,
                       len(failures), examples_from_rows(frame, list(frame.columns))
                       if failures else "")


def check_low_coverage_frames(frames: dict[str, pd.DataFrame]) -> CheckResult:
    failing_examples = []
    failing_rows = 0
    for filename, frame in frames.items():
        bad_row = pd.Series(False, index=frame.index)
        for prefix in ("tmax", "tmin", "rain"):
            flag_column = f"{prefix}_low_coverage"
            if flag_column not in frame:
                continue
            n_valid = pd.to_numeric(frame[f"{prefix}_n_valid_days"], errors="coerce")
            expected_days = pd.to_numeric(frame[f"{prefix}_expected_days"], errors="coerce")
            actual = frame[flag_column]
            if actual.dtype != bool:
                actual = actual.astype("string").str.lower().map({"true": True, "false": False})
            expected_flag = n_valid.eq(0) | expected_days.sub(n_valid).gt(30)
            bad = (actual.isna() | n_valid.isna() | expected_days.isna() |
                   actual.astype("boolean").ne(expected_flag))
            bad_row |= bad.fillna(True)
        if bad_row.any():
            failing_rows += int(bad_row.sum())
            examples = frame.loc[bad_row].head(2).copy()
            examples.insert(0, "file", filename)
            failing_examples.extend(examples.to_dict("records"))
    return CheckResult("Low-coverage flags consistent with valid/expected day counts",
                       failing_rows == 0, failing_rows,
                       str(failing_examples[:3]) if failing_examples else "")


def check_monthly_comparison(comparison: pd.DataFrame) -> CheckResult:
    bad = comparison["_merge"].ne("both")
    for column in ("tmax_c", "tmin_c", "rain_mm"):
        observed = pd.to_numeric(comparison[f"{column}_2005_2008"], errors="coerce")
        wiki = pd.to_numeric(comparison[f"wikipedia_{column}"], errors="coerce")
        actual = pd.to_numeric(comparison[f"{column}_difference"], errors="coerce")
        expected = observed - wiki
        different_missing = actual.isna().ne(expected.isna())
        different_value = actual.notna() & expected.notna() & ~actual.sub(expected).abs().le(0.00001)
        bad |= different_missing | different_value
    return row_check("Monthly comparison matched keys and difference arithmetic",
                     comparison[bad], ["city", "month", "source", "_merge"])


def markdown_report(results: list[CheckResult]) -> str:
    lines = [
        "# Validation Report", "",
        "Validation was offline and non-destructive. Missing values are not failures by themselves; constraints apply where values are present. "
        "No rows were deleted or edited to make checks pass.", "",
        "| Name | Passed | Failing rows | Examples |",
        "|---|---|---:|---|",
    ]
    for result in results:
        example = result.examples.replace("|", "\\|").replace("\n", " ") or ""
        lines.append(f"| {result.name} | {'PASS' if result.passed else 'FAIL'} | "
                     f"{result.failing_rows} | {example} |")
    passed = sum(result.passed for result in results)
    lines += ["", f"**Overall: {passed}/{len(results)} checks passed.**", ""]
    return "\n".join(lines)


def run_validations() -> list[CheckResult]:
    daily = pd.read_csv(FINAL_DIR / "daily_climate.csv", dtype={"station_id": "string"})
    noaa = pd.read_csv(INTERIM_DIR / "noaa_clean.csv")
    openmeteo = pd.read_csv(INTERIM_DIR / "openmeteo_clean.csv")
    wikipedia = pd.read_csv(INTERIM_DIR / "wikipedia_monthly.csv")
    comparison = pd.read_csv(FINAL_DIR / "monthly_comparison.csv")
    aggregate_frames = {
        "monthly_aggregates.csv": pd.read_csv(INTERIM_DIR / "monthly_aggregates.csv"),
        "yearly_aggregates.csv": pd.read_csv(INTERIM_DIR / "yearly_aggregates.csv"),
        "monthly_climatology.csv": pd.read_csv(INTERIM_DIR / "monthly_climatology.csv"),
        "hot_days_per_year.csv": pd.read_csv(INTERIM_DIR / "hot_days_per_year.csv"),
    }
    return [
        *check_daily_constraints(daily),
        check_source_reconciliation(daily, noaa, openmeteo),
        check_wikipedia_months(wikipedia),
        check_low_coverage_frames(aggregate_frames),
        check_monthly_comparison(comparison),
    ]


def main() -> int:
    configure_logging()
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    LOGGER.info("Starting OFFLINE validation; no data will be modified")
    results = run_validations()
    report = markdown_report(results)
    (REPORTS_DIR / "validation_report.md").write_text(report, encoding="utf-8")
    print(pd.DataFrame([result.__dict__ for result in results]).to_string(index=False))
    passed = all(result.passed for result in results)
    LOGGER.info("Validation complete: %d/%d checks passed",
                sum(result.passed for result in results), len(results))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
