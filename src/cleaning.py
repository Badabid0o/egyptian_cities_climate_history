"""
Offline cleaning stage. Reads only config.yaml and files under data/raw/.
NOAA access CSV values are tenths of degrees C / tenths of mm and are divided
by 10. Open-Meteo daily values are already degrees C / mm. No values are imputed.
"""
from __future__ import annotations

import csv
import hashlib
import json
import logging
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
with (PROJECT_ROOT / "config.yaml").open(encoding="utf-8") as handle:
    CONFIG = yaml.safe_load(handle)

RAW_DIR = PROJECT_ROOT / CONFIG["paths"]["raw_dir"]
INTERIM_DIR = PROJECT_ROOT / CONFIG["paths"]["interim_dir"]
REJECTED_DIR = PROJECT_ROOT / CONFIG["paths"]["rejected_dir"]
REPORTS_DIR = PROJECT_ROOT / CONFIG["paths"]["reports_dir"]
PERIOD_START = CONFIG["project"]["period_start"]
PERIOD_END = CONFIG["project"]["period_end"]
START_YEAR = int(PERIOD_START[:4])
END_YEAR = int(PERIOD_END[:4])
TARGET_ELEMENTS = ["TMAX", "TMIN", "PRCP"]
ELEMENT_TO_COLUMN = {"TMAX": "tmax_c", "TMIN": "tmin_c", "PRCP": "rain_mm"}
OPENMETEO_TO_ELEMENT = {
    "temperature_2m_max": "TMAX",
    "temperature_2m_min": "TMIN",
    "rain_sum": "PRCP",
}
METADATA_COLUMNS = {"STATION", "DATE", "LATITUDE", "LONGITUDE", "ELEVATION", "NAME"}
REJECTED_FIELDS = [
    "source", "city", "station_id", "raw_file", "raw_row_number", "raw_date",
    "element", "raw_value", "qflag", "reject_reason",
]
LOGGER = logging.getLogger("cleaning")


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


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_manifest() -> list[dict[str, str]]:
    with (RAW_DIR / "MANIFEST.csv").open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def select_raw(manifest: list[dict[str, str]], prefix: str, extension: str) -> tuple[Path, dict[str, str]]:
    candidates = [row for row in manifest if row["file"].startswith(prefix) and row["file"].endswith(extension)]
    if not candidates:
        raise FileNotFoundError(f"No manifested ingestion raw file starts with {prefix}")
    selected = max(candidates, key=lambda row: (row["retrieved_at_utc"], row["file"]))
    path = RAW_DIR / selected["file"]
    if not path.exists():
        raise FileNotFoundError(path)
    actual_hash = sha256_file(path)
    if actual_hash != selected["sha256"]:
        raise RuntimeError(f"Raw hash mismatch: {path.name}")
    return path, selected


def parse_qflag(attributes: Any) -> str:
    """Wide NOAA attributes are MFLAG,QFLAG,SFLAG."""
    parts = str(attributes or "").split(",")
    return parts[1].strip() if len(parts) > 1 else ""


def is_missing_text(value: Any) -> bool:
    return str(value).strip().lower() in {"", "-9999", "-999.9", "nan", "none", "null"}


def rejection_reason(raw_value: Any, numeric_value: float, qflag: str,
                     duplicate: bool) -> str | None:
    # One mutually exclusive reason per observation keeps reconciliation exact.
    if duplicate:
        return "duplicate_date"
    if qflag:
        return "nonempty_qflag"
    if is_missing_text(raw_value):
        return "missing_value"
    if pd.isna(numeric_value):
        return "invalid_numeric_value"
    return None


def rejected_record(source: str, city: str, station_id: str, raw_file: str,
                    row_number: int, raw_date: Any, element: str, raw_value: Any,
                    qflag: str, reason: str) -> dict[str, Any]:
    return {
        "source": source, "city": city, "station_id": station_id,
        "raw_file": raw_file, "raw_row_number": row_number, "raw_date": raw_date,
        "element": element, "raw_value": raw_value, "qflag": qflag,
        "reject_reason": reason,
    }


@dataclass
class CityCleaningResult:
    clean: pd.DataFrame
    rejected: list[dict[str, Any]]
    accepted_long: pd.DataFrame
    present_dates: dict[str, set[str]]
    reconciliation: dict[str, Any]
    unit_examples: list[dict[str, Any]]


def wide_from_long(accepted_long: pd.DataFrame, source: str, city: str,
                   station_id: str) -> pd.DataFrame:
    columns = ["city", "date", "source", "station_id", "tmax_c", "tmin_c", "rain_mm"]
    if accepted_long.empty:
        return pd.DataFrame(columns=columns)
    wide = accepted_long.pivot(index="date", columns="element", values="value").reset_index()
    wide = wide.rename(columns=ELEMENT_TO_COLUMN)
    wide["city"] = city
    wide["source"] = source
    wide["station_id"] = station_id
    for column in ("tmax_c", "tmin_c", "rain_mm"):
        if column not in wide:
            wide[column] = float("nan")
    return wide[columns].sort_values("date").reset_index(drop=True)


def clean_noaa_city(city: dict[str, Any], path: Path) -> CityCleaningResult:
    station_id = city["noaa_station_id"]
    name = city["name"]
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    df["_raw_row_number"] = range(2, len(df) + 2)
    df["_parsed_date"] = pd.to_datetime(df["DATE"], format="%Y-%m-%d", errors="coerce")
    invalid_mask = df["_parsed_date"].isna()
    in_period_mask = df["_parsed_date"].between(PERIOD_START, PERIOD_END)
    out_period_mask = df["_parsed_date"].notna() & ~in_period_mask
    df["_duplicate"] = df.duplicated(subset=["STATION", "_parsed_date"], keep="first")

    for raw_row_number, raw_date in df.loc[invalid_mask, ["_raw_row_number", "DATE"]].itertuples(index=False, name=None):
        LOGGER.warning("INVALID DATE NOAA city=%s raw_row=%s raw_date=%r",
                       name, raw_row_number, raw_date)

    element_columns = [column for column in df.columns
                       if column in set(df.columns) and not column.startswith("_")
                       and column not in METADATA_COLUMNS and not column.endswith("_ATTRIBUTES")]
    unused_elements = [element for element in element_columns if element not in TARGET_ELEMENTS]
    if any(element not in element_columns for element in TARGET_ELEMENTS):
        raise ValueError(f"Missing target NOAA element column in {path.name}")

    accepted_records: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    present_dates: dict[str, set[str]] = {element: set() for element in TARGET_ELEMENTS}
    unit_examples: list[dict[str, Any]] = []
    out_of_period_slots = int(out_period_mask.sum()) * len(element_columns)
    unused_element_slots = int((in_period_mask | invalid_mask).sum()) * len(unused_elements)

    for element in TARGET_ELEMENTS:
        raw_values = df[element].astype(str)
        numeric_values = pd.to_numeric(raw_values.str.strip(), errors="coerce")
        qflags = df[f"{element}_ATTRIBUTES"].map(parse_qflag)
        valid_dates = df.loc[in_period_mask, "_parsed_date"].dt.strftime("%Y-%m-%d")
        present_dates[element].update(valid_dates)

        for index in df.index[invalid_mask | in_period_mask]:
            raw_date = df.at[index, "DATE"]
            parsed_date = df.at[index, "_parsed_date"]
            date_text = parsed_date.strftime("%Y-%m-%d") if pd.notna(parsed_date) else str(raw_date)
            raw_value = raw_values.at[index]
            qflag = qflags.at[index]
            reason = ("invalid_date" if invalid_mask.at[index] else
                      rejection_reason(raw_value, numeric_values.at[index], qflag,
                                       bool(df.at[index, "_duplicate"])))
            if reason:
                rejected.append(rejected_record(
                    "NOAA", name, station_id, path.name, int(df.at[index, "_raw_row_number"]),
                    raw_date, element, raw_value, qflag, reason
                ))
                continue

            converted = float(numeric_values.at[index]) / 10.0
            accepted_records.append({
                "date": date_text, "element": element, "value": converted,
                "raw_value": raw_value.strip(), "city": name,
            })

        # Save one illustrative, non-missing raw/converted pair per element.
        example = next((record for record in accepted_records if record["element"] == element), None)
        if example:
            unit_examples.append({
                "source": "NOAA", "city": name, "element": element,
                "raw_value": example["raw_value"], "converted_value": example["value"],
                "unit_rule": "tenths -> divide by 10",
            })

    accepted_long = pd.DataFrame(accepted_records, columns=["date", "element", "value", "raw_value", "city"])
    clean = wide_from_long(accepted_long, "NOAA", name, station_id)
    accepted_slots = len(accepted_long)
    reconciliation = {
        "source": "NOAA", "city": name, "station_id": station_id, "raw_file": path.name,
        "raw_daily_rows": len(df), "element_slot_count": len(element_columns),
        "raw_observation_slots": len(df) * len(element_columns),
        "out_of_period_slots": out_of_period_slots,
        "unused_element_slots": unused_element_slots,
        "rejected_slots": len(rejected), "accepted_slots": accepted_slots,
        "clean_daily_rows": len(clean),
    }
    reconciliation["difference"] = (reconciliation["raw_observation_slots"] -
                                    out_of_period_slots - unused_element_slots -
                                    len(rejected) - accepted_slots)
    if reconciliation["difference"] != 0:
        raise AssertionError(f"NOAA reconciliation failed for {name}: {reconciliation}")
    return CityCleaningResult(clean, rejected, accepted_long, present_dates,
                              reconciliation, unit_examples)


def clean_openmeteo_city(city: dict[str, Any], path: Path) -> CityCleaningResult:
    name = city["name"]
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("timezone") != "GMT" or payload.get("utc_offset_seconds") != 0:
        raise ValueError(f"Open-Meteo timezone is not GMT in {path.name}")
    daily = payload["daily"]
    units = payload.get("daily_units", {})
    for variable in OPENMETEO_TO_ELEMENT:
        expected_unit = "°C" if variable.startswith("temperature") else "mm"
        if units.get(variable) != expected_unit:
            raise ValueError(f"Unexpected Open-Meteo unit for {variable}: {units.get(variable)!r}")

    times = daily["time"]
    n_rows = len(times)
    df = pd.DataFrame({"DATE": times})
    df["_raw_row_number"] = range(1, n_rows + 1)
    df["_parsed_date"] = pd.to_datetime(df["DATE"], format="%Y-%m-%d", errors="coerce")
    invalid_mask = df["_parsed_date"].isna()
    in_period_mask = df["_parsed_date"].between(PERIOD_START, PERIOD_END)
    out_period_mask = df["_parsed_date"].notna() & ~in_period_mask
    df["_duplicate"] = df.duplicated(subset=["_parsed_date"], keep="first")
    for raw_row_number, raw_date in df.loc[invalid_mask, ["_raw_row_number", "DATE"]].itertuples(index=False, name=None):
        LOGGER.warning("INVALID DATE Open-Meteo city=%s raw_record=%s raw_date=%r",
                       name, raw_row_number, raw_date)

    accepted_records: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    present_dates: dict[str, set[str]] = {element: set() for element in TARGET_ELEMENTS}
    unit_examples: list[dict[str, Any]] = []

    for variable, element in OPENMETEO_TO_ELEMENT.items():
        values = daily[variable]
        if len(values) != n_rows:
            raise ValueError(f"Open-Meteo array length mismatch for {city['name']} {variable}")
        numeric_values = pd.to_numeric(pd.Series(values), errors="coerce")
        valid_dates = df.loc[in_period_mask, "_parsed_date"].dt.strftime("%Y-%m-%d")
        present_dates[element].update(valid_dates)

        for index in df.index[invalid_mask | in_period_mask]:
            raw_value = values[index]
            parsed_date = df.at[index, "_parsed_date"]
            date_text = parsed_date.strftime("%Y-%m-%d") if pd.notna(parsed_date) else str(df.at[index, "DATE"])
            reason = ("invalid_date" if invalid_mask.at[index] else
                      rejection_reason(raw_value, numeric_values.at[index], "",
                                       bool(df.at[index, "_duplicate"])))
            if reason:
                rejected.append(rejected_record(
                    "Open-Meteo", name, "", path.name, int(df.at[index, "_raw_row_number"]),
                    df.at[index, "DATE"], element, raw_value, "", reason
                ))
                continue
            converted = float(numeric_values.at[index])
            accepted_records.append({
                "date": date_text, "element": element, "value": converted,
                "raw_value": raw_value, "city": name,
            })

        example = next((record for record in accepted_records if record["element"] == element), None)
        if example:
            unit_examples.append({
                "source": "Open-Meteo", "city": name, "element": element,
                "raw_value": example["raw_value"], "converted_value": example["value"],
                "unit_rule": "native °C/mm; no scaling",
            })

    accepted_long = pd.DataFrame(accepted_records, columns=["date", "element", "value", "raw_value", "city"])
    clean = wide_from_long(accepted_long, "Open-Meteo", name, "")
    out_of_period_slots = int(out_period_mask.sum()) * len(TARGET_ELEMENTS)
    reconciliation = {
        "source": "Open-Meteo", "city": name, "station_id": "", "raw_file": path.name,
        "raw_daily_rows": n_rows, "element_slot_count": len(TARGET_ELEMENTS),
        "raw_observation_slots": n_rows * len(TARGET_ELEMENTS),
        "out_of_period_slots": out_of_period_slots, "unused_element_slots": 0,
        "rejected_slots": len(rejected), "accepted_slots": len(accepted_long),
        "clean_daily_rows": len(clean),
    }
    reconciliation["difference"] = (reconciliation["raw_observation_slots"] -
                                    out_of_period_slots - len(rejected) - len(accepted_long))
    if reconciliation["difference"] != 0:
        raise AssertionError(f"Open-Meteo reconciliation failed for {name}: {reconciliation}")
    return CityCleaningResult(clean, rejected, accepted_long, present_dates,
                              reconciliation, unit_examples)


def expected_dates_for_year(year: int) -> set[str]:
    start = max(date(year, 1, 1), date.fromisoformat(PERIOD_START))
    end = min(date(year, 12, 31), date.fromisoformat(PERIOD_END))
    if start > end:
        return set()
    return {day.isoformat() for day in pd.date_range(start, end, freq="D").date}


def build_missing_report(results: list[CityCleaningResult], reconciliations: list[dict[str, Any]]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for result, reconciliation in zip(results, reconciliations):
        accepted_sets = {element: set(result.accepted_long.loc[
            result.accepted_long["element"].eq(element), "date"
        ]) for element in TARGET_ELEMENTS}
        for year in range(START_YEAR, END_YEAR + 1):
            expected = expected_dates_for_year(year)
            for element, column in ELEMENT_TO_COLUMN.items():
                accepted = accepted_sets[element] & expected
                present = result.present_dates[element] & expected
                absent = expected - present
                present_not_accepted = present - accepted
                total_unusable = len(absent) + len(present_not_accepted)
                if len(accepted) + total_unusable != len(expected):
                    raise AssertionError("Missing-day accounting mismatch")
                flag_over_30 = total_unusable > 30
                source = reconciliation["source"]
                if source == "NOAA" and column in ("tmax_c", "tmin_c"):
                    figure_use = "exclude_noaa_low_coverage" if flag_over_30 else "use_noaa"
                elif source == "NOAA" and column == "rain_mm":
                    figure_use = "exclude_noaa_use_openmeteo_for_rain"
                elif source == "Open-Meteo" and column == "tmax_c":
                    figure_use = "use_openmeteo_for_hot_days"
                elif source == "Open-Meteo" and column == "rain_mm":
                    figure_use = "use_openmeteo_for_rain"
                else:
                    figure_use = "not_assigned"
                rows.append({
                    "source": source, "city": reconciliation["city"],
                    "year": year, "column": column, "expected_days": len(expected),
                    "accepted_days": len(accepted), "absent_from_file_days": len(absent),
                    "present_but_not_accepted_days": len(present_not_accepted),
                    "total_unusable_days": total_unusable,
                    "flag_over_30": flag_over_30, "figure_use": figure_use,
                })
    return pd.DataFrame(rows)


def write_rejections(results: list[CityCleaningResult], source: str, filename: str) -> pd.DataFrame:
    records = [record for result in results if result.reconciliation["source"] == source
               for record in result.rejected]
    frame = pd.DataFrame(records, columns=REJECTED_FIELDS)
    frame.to_csv(REJECTED_DIR / filename, index=False)
    return frame


def markdown_table(frame: pd.DataFrame) -> str:
    """Small dependency-free Markdown table formatter."""
    display = frame.copy()
    display.columns = ["_".join(str(part) for part in column if str(part))
                       if isinstance(column, tuple) else str(column) for column in display.columns]
    lines = ["| " + " | ".join(display.columns) + " |",
             "| " + " | ".join("---" for _ in display.columns) + " |"]
    for row in display.itertuples(index=False, name=None):
        lines.append("| " + " | ".join(str(value) for value in row) + " |")
    return "\n".join(lines)


def print_missing_table(missing: pd.DataFrame) -> None:
    print("\nMISSING DAYS BY CITY/YEAR/COLUMN")
    print("Each cell: total unusable (absent from file), column-specific flag")
    for source in ("NOAA", "Open-Meteo"):
        print(f"\n{source}")
        print(f"{'City':<15} {'Year':<5} {'TMAX':>22} {'TMIN':>22} {'PRCP':>22}")
        subset = missing[missing["source"].eq(source)]
        for (city, year), group in subset.groupby(["city", "year"], sort=False):
            values = []
            for column in ("tmax_c", "tmin_c", "rain_mm"):
                row = group[group["column"].eq(column)].iloc[0]
                flag = "FLAG" if row.flag_over_30 else "ok"
                values.append(f"{row.total_unusable_days} ({row.absent_from_file_days}) {flag}")
            print(f"{city:<15} {year:<5} {values[0]:>22} {values[1]:>22} {values[2]:>22}")


def main() -> int:
    configure_logging()
    INTERIM_DIR.mkdir(parents=True, exist_ok=True)
    REJECTED_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    LOGGER.info("Starting OFFLINE cleaning; inputs are limited to data/raw/")

    manifest = read_manifest()
    results: list[CityCleaningResult] = []
    for city in CONFIG["cities"]:
        station_id = city["noaa_station_id"]
        if station_id:
            path, _ = select_raw(manifest, f"noaa_{station_id}_", ".csv")
            result = clean_noaa_city(city, path)
            results.append(result)
            LOGGER.info("NOAA cleaned %s: raw_daily_rows=%d accepted_slots=%d rejected_slots=%d",
                        city["name"], result.reconciliation["raw_daily_rows"],
                        result.reconciliation["accepted_slots"], len(result.rejected))

    for city in CONFIG["cities"]:
        slug = "_".join(city["name"].lower().split())
        path, _ = select_raw(manifest, f"openmeteo_{slug}_", ".json")
        result = clean_openmeteo_city(city, path)
        results.append(result)
        LOGGER.info("Open-Meteo cleaned %s: raw_daily_rows=%d accepted_slots=%d rejected_slots=%d",
                    city["name"], result.reconciliation["raw_daily_rows"],
                    result.reconciliation["accepted_slots"], len(result.rejected))

    reconciliations = [result.reconciliation for result in results]
    reconciliation_df = pd.DataFrame(reconciliations)
    reconciliation_df.to_csv(REPORTS_DIR / "reconciliation.csv", index=False)

    noaa_clean = pd.concat([result.clean for result in results
                            if result.reconciliation["source"] == "NOAA"], ignore_index=True)
    meteo_clean = pd.concat([result.clean for result in results
                             if result.reconciliation["source"] == "Open-Meteo"], ignore_index=True)
    noaa_clean.to_csv(INTERIM_DIR / "noaa_clean.csv", index=False)
    meteo_clean.to_csv(INTERIM_DIR / "openmeteo_clean.csv", index=False)
    noaa_rejected = write_rejections(results, "NOAA", "noaa_rejected.csv")
    meteo_rejected = write_rejections(results, "Open-Meteo", "openmeteo_rejected.csv")

    missing = build_missing_report(results, reconciliations)
    missing.to_csv(REPORTS_DIR / "missing_days_per_year.csv", index=False)

    unit_examples = pd.DataFrame([example for result in results for example in result.unit_examples])
    # Prefer a non-zero precipitation example when available.
    nonzero_rain = []
    for result in results:
        rain = result.accepted_long[(result.accepted_long["element"].eq("PRCP")) &
                                    (result.accepted_long["value"].gt(0))]
        if not rain.empty:
            example = rain.iloc[0]
            nonzero_rain.append({
                "source": result.reconciliation["source"], "city": result.reconciliation["city"],
                "element": "PRCP", "raw_value": example["raw_value"],
                "converted_value": example["value"],
                "unit_rule": "tenths -> divide by 10" if result.reconciliation["source"] == "NOAA"
                             else "native mm; no scaling",
            })
    unit_examples = pd.concat([unit_examples, pd.DataFrame(nonzero_rain)], ignore_index=True)
    unit_examples.to_csv(REPORTS_DIR / "unit_conversion_examples.csv", index=False)
    noaa_tmax_example = unit_examples[(unit_examples["source"].eq("NOAA")) &
                                      (unit_examples["element"].eq("TMAX"))].iloc[0]
    noaa_rain_example = next(example for example in nonzero_rain if example["source"] == "NOAA")
    unit_before_example = (f"TMAX={noaa_tmax_example['raw_value']}; "
                           f"PRCP={noaa_rain_example['raw_value']}")
    unit_after_example = (f"tmax_c={noaa_tmax_example['converted_value']:g}; "
                          f"rain_mm={noaa_rain_example['converted_value']:g}")

    observed_reject_counts = Counter((record["source"], record["reject_reason"])
                                     for result in results for record in result.rejected)
    reject_reasons = ["invalid_date", "duplicate_date", "nonempty_qflag",
                      "missing_value", "invalid_numeric_value"]
    rejected_counts = {(source, reason): observed_reject_counts.get((source, reason), 0)
                       for source in ("NOAA", "Open-Meteo") for reason in reject_reasons}
    changelog_rows = [
        {"step": "period_filter", "column": "date", "rule": f"Keep {PERIOD_START} through {PERIOD_END}; invalid dates rejected",
         "rows_affected": int(reconciliation_df["out_of_period_slots"].sum()), "before_example": "station daily row", "after_example": "in-period element slots"},
        {"step": "unused_elements", "column": "SNWD/TAVG and other non-target elements", "rule": "Count as unused; do not merge into target columns",
         "rows_affected": int(reconciliation_df["unused_element_slots"].sum()), "before_example": "TAVG/SNWD", "after_example": "excluded"},
        {"step": "unit_conversion", "column": "tmax_c/tmin_c/rain_mm", "rule": "NOAA tenths of °C/mm divided by 10; Open-Meteo native °C/mm unchanged",
         "rows_affected": int(reconciliation_df.loc[reconciliation_df["source"].eq("NOAA"), "accepted_slots"].sum()),
         "before_example": unit_before_example, "after_example": unit_after_example},
        {"step": "reshape", "column": "city/date/tmax_c/tmin_c/rain_mm", "rule": "Pivot accepted long observations; no synthetic dates or filled values",
         "rows_affected": len(noaa_clean) + len(meteo_clean), "before_example": "one element per observation", "after_example": "one row per city/date/source"},
    ]
    for (source, reason), count in sorted(rejected_counts.items()):
        changelog_rows.append({
            "step": "reject", "column": "all target elements",
            "rule": f"{source}: {reason}; mutually exclusive reason precedence invalid_date > duplicate_date > nonempty_qflag > missing_value > invalid_numeric_value",
            "rows_affected": count, "before_example": "raw element slot", "after_example": "data/rejected with reject_reason",
        })
    pd.DataFrame(changelog_rows).to_csv(REPORTS_DIR / "cleaning_changelog.csv", index=False)

    source_recon = reconciliation_df.groupby("source", sort=False)[[
        "raw_daily_rows", "raw_observation_slots", "out_of_period_slots",
        "unused_element_slots", "rejected_slots", "accepted_slots", "difference", "clean_daily_rows"
    ]].sum().reset_index()
    ranges = pd.concat([noaa_clean, meteo_clean], ignore_index=True).groupby("source")[[
        "tmax_c", "tmin_c", "rain_mm"
    ]].agg(["min", "max"]).reset_index()
    rejected_report = pd.DataFrame([{"source": source, "reject_reason": reason, "rows": count}
                                    for (source, reason), count in sorted(rejected_counts.items())])
    flagged = missing[missing["flag_over_30"]]

    report = [
        "# Data Quality Report — Cleaning", "",
        "## Unit confirmation", "",
        "The downloaded NOAA NCEI access CSV files contain integer tenths: TMAX/TMIN are tenths of °C and PRCP is tenths of mm, consistent with NOAA GHCN-Daily format documentation (https://www.ncei.noaa.gov/pub/data/ghcn/daily/readme.txt). Accepted NOAA values were divided by 10. Open-Meteo `daily_units` was checked for °C and mm and its values were not scaled.", "",
        "Raw versus converted examples are saved in `reports/unit_conversion_examples.csv`.", "",
        "## Discovery coverage correction", "",
        "Discovery initially counted stringified NaN values as non-empty. The corrected Discovery coverage routine now counts only numeric, non-missing values; `reports/station_coverage.csv` was regenerated offline from cached station files without changing the manifest. Cleaning independently rejects raw blanks as missing, so coverage counts and accepted-plus-QFLAG rejection counts reconcile.", "",
        "## Date and timezone handling", "",
        "NOAA dates are parsed as `YYYY-MM-DD` station observation dates. Open-Meteo dates are parsed as `YYYY-MM-DD`, and its JSON `timezone`/`utc_offset_seconds` are verified as `GMT`/`0` before use. The records are date-only, so no clock-time conversion is applied; invalid and out-of-period dates are rejected and logged.", "",
        "## Missing-value policy", "",
        "- No interpolation, forward filling, backward filling, zero filling, or synthetic calendar rows are performed.",
        "- Blank values, the NOAA -9999 sentinel, nulls, invalid numeric values, every non-empty QFLAG, invalid dates, and later duplicate dates are rejected with a reason.",
        "- Rejection precedence is invalid_date, duplicate_date, nonempty_qflag, missing_value, then invalid_numeric_value, giving exactly one reason per rejected observation slot.",
        "- If part of a city/date is accepted, rejected target columns remain null in the clean CSV. Entirely absent dates are quantified in the missing-days report, not inserted into the clean data.",
        "- `absent_from_file_days` counts calendar dates with no raw daily record. `present_but_not_accepted_days` counts raw dates whose element value was rejected. Their sum is `total_unusable_days`; years above 30 are flagged separately for each city/year/column row.", "",
        "## Column-specific figure policy", "",
        "Figures must use the `flag_over_30` and `figure_use` values on the exact city/year/column row being plotted; aggregating flags across columns is forbidden. Hot-day counts and rainfall figures use Open-Meteo. NOAA TMAX/TMIN temperatures are shown only when that exact temperature column is unflagged (`figure_use=use_noaa`); flagged NOAA temperature cells are omitted, not silently replaced.", "",
        "## Reconciliation", "",
        "The accounting unit is an **element observation slot**, not a daily CSV line. Each NOAA daily line contributes one slot for every element column (targets plus unused SNWD/TAVG where present); each Open-Meteo day contributes three slots. Invalid-date target slots are rejected and their unused-element slots are counted unused.", "",
        markdown_table(source_recon), "",
        "Every difference must be zero: raw_observation_slots = out_of_period_slots + unused_element_slots + rejected_slots + accepted_slots.", "",
        "## Rejected counts by reason", "",
        markdown_table(rejected_report), "",
        "## Accepted value ranges", "", markdown_table(ranges), "",
        "## Output profiling", "",
        f"- NOAA clean daily rows: {len(noaa_clean):,}; rejected observation slots: {len(noaa_rejected):,}.",
        f"- Open-Meteo clean daily rows: {len(meteo_clean):,}; rejected observation slots: {len(meteo_rejected):,}.",
        f"- Missing-days report rows: {len(missing):,}; flagged city/year/column combinations over 30 unusable days: {len(flagged):,}.",
        f"- Invalid dates are logged in `logs/pipeline.log`.",
        "", "## Profiling plots", "",
        "The missing-share and NOAA TMAX before/after distribution plots are generated by the visualization stage in `reports/figures/missing_share_before_after.png` and `reports/figures/noaa_tmax_before_after_histograms.png`; findings are in `reports/visualization_notes.md`.", "",
        "Detailed per-city/year/column counts are in `reports/missing_days_per_year.csv`; per-city reconciliation is in `reports/reconciliation.csv`.",
    ]
    (REPORTS_DIR / "data_quality_report.md").write_text("\n".join(report) + "\n", encoding="utf-8")

    print("\nRAW VS CONVERTED EXAMPLES")
    print(unit_examples.head(12).to_string(index=False))
    print("\nREJECTED COUNTS BY REASON")
    for (source, reason), count in sorted(rejected_counts.items()):
        print(f"{source:<12} {reason:<24} {count:>8,}")
    print("\nSOURCE RECONCILIATION (element observation slots)")
    print(source_recon.to_string(index=False))
    print_missing_table(missing)
    LOGGER.info("Cleaning complete: all reconciliation differences are zero; outputs written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
