"""Offline integration of cleaned daily data and monthly climatology."""
from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

import pandas as pd
import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
with (PROJECT_ROOT / "config.yaml").open(encoding="utf-8") as handle:
    CONFIG = yaml.safe_load(handle)
INTERIM_DIR = PROJECT_ROOT / CONFIG["paths"]["interim_dir"]
FINAL_DIR = PROJECT_ROOT / CONFIG["paths"]["final_dir"]
REPORTS_DIR = PROJECT_ROOT / CONFIG["paths"]["reports_dir"]
CITIES = CONFIG["project"]["target_cities"]
VALUE_COLUMNS = ("tmax_c", "tmin_c", "rain_mm")
MONTH_NAMES = {number: name for number, name in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    start=1,
)}
LOGGER = logging.getLogger("integration")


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


def stack_daily(noaa: pd.DataFrame, openmeteo: pd.DataFrame) -> pd.DataFrame:
    """Stack sources without dropping rows or changing observations."""
    noaa_part = noaa.copy()
    noaa_part["source"] = "NOAA"
    meteo_part = openmeteo.copy()
    meteo_part["source"] = "Open-Meteo"
    columns = ["city", "date", "source", "station_id", *VALUE_COLUMNS]
    stacked = pd.concat([noaa_part[columns], meteo_part[columns]], ignore_index=True)
    return stacked.sort_values(["city", "date", "source"]).reset_index(drop=True)


def merge_daily_sources(noaa: pd.DataFrame, openmeteo: pd.DataFrame) -> pd.DataFrame:
    """One-to-one outer merge on city/date, retaining merge provenance."""
    noaa_columns = ["city", "date", "station_id", *VALUE_COLUMNS]
    meteo_columns = ["city", "date", *VALUE_COLUMNS]
    left = noaa[noaa_columns].rename(columns={
        "station_id": "noaa_station_id",
        **{column: f"noaa_{column}" for column in VALUE_COLUMNS},
    })
    right = openmeteo[meteo_columns].rename(columns={
        column: f"openmeteo_{column}" for column in VALUE_COLUMNS
    })
    merged = left.merge(right, on=["city", "date"], how="outer",
                        validate="one_to_one", indicator=True)
    return merged.sort_values(["city", "date"]).reset_index(drop=True)


def daily_match_counts(merged: pd.DataFrame, cities: list[str] | None = None) -> pd.DataFrame:
    cities = cities or sorted(merged["city"].unique())
    counts = (merged.groupby(["city", "_merge"], observed=False).size()
              .unstack(fill_value=0).reindex(cities, fill_value=0))
    for category in ("both", "left_only", "right_only"):
        if category not in counts:
            counts[category] = 0
    counts = counts.rename(columns={"both": "matched", "left_only": "noaa_only",
                                    "right_only": "openmeteo_only"})
    return counts[["matched", "noaa_only", "openmeteo_only"]].reset_index()


def compute_tmax_bias(merged: pd.DataFrame, cities: list[str] | None = None) -> pd.DataFrame:
    """Mean NOAA minus Open-Meteo TMAX on matched, paired non-null days only."""
    cities = cities or sorted(merged["city"].unique())
    paired = merged[merged["_merge"].eq("both") &
                    merged["noaa_tmax_c"].notna() & merged["openmeteo_tmax_c"].notna()].copy()
    paired["difference"] = paired["noaa_tmax_c"] - paired["openmeteo_tmax_c"]
    grouped = paired.groupby("city").agg(
        n_valid_paired_days=("difference", "size"),
        noaa_mean_tmax_c=("noaa_tmax_c", "mean"),
        openmeteo_mean_tmax_c=("openmeteo_tmax_c", "mean"),
        noaa_minus_openmeteo_tmax_c=("difference", "mean"),
    )
    result = grouped.reindex(cities).reset_index()
    result["n_valid_paired_days"] = result["n_valid_paired_days"].fillna(0).astype(int)
    return result


def merge_monthly_climatology(climatology: pd.DataFrame, wikipedia: pd.DataFrame) -> pd.DataFrame:
    """Merge each source-specific climatology with one Wikipedia row per key."""
    left = climatology.copy()
    if not pd.api.types.is_numeric_dtype(left["month"]):
        reverse_months = {name: number for number, name in MONTH_NAMES.items()}
        left["month"] = left["month"].map(reverse_months)
    left["month"] = left["month"].map(MONTH_NAMES)
    left = left.rename(columns={column: f"{column}_2005_2008" for column in VALUE_COLUMNS})
    right = wikipedia.rename(columns={column: f"wikipedia_{column}" for column in VALUE_COLUMNS})
    comparison = left.merge(right, on=["city", "month"], how="outer",
                            validate="many_to_one", indicator=True)
    for column in VALUE_COLUMNS:
        comparison[f"{column}_difference"] = (comparison[f"{column}_2005_2008"] -
                                               comparison[f"wikipedia_{column}"])
    ordered = ["city", "month", "source", "_merge"]
    ordered += [f"{column}_2005_2008" for column in VALUE_COLUMNS]
    ordered += [f"wikipedia_{column}" for column in VALUE_COLUMNS]
    ordered += [f"{column}_difference" for column in VALUE_COLUMNS]
    quality = [column for column in comparison.columns if column.endswith(
        ("_n_valid_days", "_expected_days", "_low_coverage"))]
    ordered += quality + ["source_period", "footnotes"]
    reverse_months = {name: number for number, name in MONTH_NAMES.items()}
    comparison["_month_number"] = comparison["month"].map(reverse_months)
    comparison = comparison.sort_values(["city", "source", "_month_number"])
    return comparison[ordered].reset_index(drop=True)


def markdown_table(frame: pd.DataFrame) -> str:
    display = frame.copy().fillna("")
    lines = ["| " + " | ".join(display.columns) + " |",
             "| " + " | ".join("---" for _ in display.columns) + " |"]
    for row in display.itertuples(index=False, name=None):
        lines.append("| " + " | ".join(str(value) for value in row) + " |")
    return "\n".join(lines)


def build_integration_report(stacked: pd.DataFrame, noaa: pd.DataFrame,
                             openmeteo: pd.DataFrame, merged: pd.DataFrame,
                             matches: pd.DataFrame, climatology: pd.DataFrame,
                             wikipedia: pd.DataFrame, comparison: pd.DataFrame,
                             bias: pd.DataFrame) -> str:
    totals = matches[["matched", "noaa_only", "openmeteo_only"]].sum()
    monthly_status = comparison["_merge"].value_counts()
    cairo_only = int(matches.loc[matches["city"].eq("Cairo"), "openmeteo_only"].iloc[0])
    other_only = int(totals["openmeteo_only"] - cairo_only)
    expected = (12801, 0, 1809)
    actual = (int(totals["matched"]), int(totals["noaa_only"]), int(totals["openmeteo_only"]))
    if actual == expected:
        count_explanation = (
            "The counts equal the expected 12,801 matched, 0 NOAA-only, and 1,809 "
            f"Open-Meteo-only rows. Cairo contributes {cairo_only:,} Open-Meteo-only rows; "
            f"the other {other_only:,} are dates with no cleaned NOAA daily row in the other cities."
        )
    else:
        count_explanation = (
            f"Observed counts {actual} differ from expected {expected}. The merge was retained "
            "without deleting rows; investigate source inputs before interpreting the difference."
        )
    lines = [
        "# Integration Report", "",
        "All inputs were local files under `data/interim/`; integration was offline. No observations were edited or imputed.", "",
        "## Keys, cardinality, and row reconciliation", "",
        "| Operation | Keys | Cardinality | Rows before | Rows after | Result |",
        "|---|---|---|---:|---:|---|",
        f"| Daily stack | `[city, date, source]` | Concatenation | NOAA {len(noaa):,} + Open-Meteo {len(openmeteo):,} | {len(stacked):,} | Sources retained in `source` |",
        f"| Daily source outer merge | `[city, date]` | One-to-one validated | NOAA {len(noaa):,}; Open-Meteo {len(openmeteo):,} | {len(merged):,} | matched {totals['matched']:,}; NOAA-only {totals['noaa_only']:,}; Open-Meteo-only {totals['openmeteo_only']:,} |",
        f"| Monthly comparison outer merge | `[city, month]` | Many-to-one validated (source-specific climatology to Wikipedia) | Climatology {len(climatology):,}; Wikipedia {len(wikipedia):,} | {len(comparison):,} | both {monthly_status.get('both', 0):,}; climatology-only {monthly_status.get('left_only', 0):,}; Wikipedia-only {monthly_status.get('right_only', 0):,} |",
        "",
        "For the daily outer merge: `output rows = matched + NOAA-only + Open-Meteo-only`. "
        "For the monthly merge, many-to-one means NOAA and Open-Meteo climatologies for the same city/month each compare with the same Wikipedia row.", "",
        "## Daily matches per city", "", markdown_table(matches), "",
        count_explanation, "",
        "## Monthly comparison", "",
        "Differences are `2005-2008 climatology minus Wikipedia`; positive values mean the 2005-2008 value is higher. "
        "The output retains source-specific coverage counts/flags, Wikipedia `source_period`, footnotes, and merge indicators. "
        "Different normal periods are compared descriptively, not treated as equivalent measurement periods.", "",
        "## NOAA minus Open-Meteo TMAX bias (matched days only)", "",
        "Only rows matched on `[city, date]` with non-missing TMAX in both sources are used. Cairo has no NOAA series.", "",
        markdown_table(bias.round(6)), "",
        "Positive values indicate higher NOAA TMAX on paired days; negative values indicate higher Open-Meteo TMAX. "
        "These are descriptive mean differences, not proof of a systematic instrument bias.", "",
        "Possible causes, stated only as hypotheses, include station-versus-grid spatial representation, elevation or local microclimate differences, "
        "and differences between station observations and Open-Meteo's model/reanalysis-based estimates. This integration does not test those hypotheses.", "",
    ]
    return "\n".join(lines)


def main() -> int:
    configure_logging()
    FINAL_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    LOGGER.info("Starting OFFLINE integration; inputs are limited to data/interim/")
    noaa = pd.read_csv(INTERIM_DIR / "noaa_clean.csv", dtype={"station_id": "string"})
    openmeteo = pd.read_csv(INTERIM_DIR / "openmeteo_clean.csv", dtype={"station_id": "string"})
    climatology = pd.read_csv(INTERIM_DIR / "monthly_climatology.csv")
    wikipedia = pd.read_csv(INTERIM_DIR / "wikipedia_monthly.csv")

    stacked = stack_daily(noaa, openmeteo)
    merged = merge_daily_sources(noaa, openmeteo)
    matches = daily_match_counts(merged, CITIES)
    bias = compute_tmax_bias(merged, CITIES)
    comparison = merge_monthly_climatology(climatology, wikipedia)

    stacked.to_csv(FINAL_DIR / "daily_climate.csv", index=False, float_format="%.6f")
    comparison.to_csv(FINAL_DIR / "monthly_comparison.csv", index=False, float_format="%.6f")
    matches.to_csv(REPORTS_DIR / "daily_match_counts.csv", index=False)
    bias.to_csv(REPORTS_DIR / "noaa_openmeteo_tmax_bias.csv", index=False, float_format="%.6f")
    report = build_integration_report(stacked, noaa, openmeteo, merged, matches,
                                      climatology, wikipedia, comparison, bias)
    (REPORTS_DIR / "integration_report.md").write_text(report, encoding="utf-8")

    print("\nDAILY MATCH COUNTS")
    print(matches.to_string(index=False))
    print("\nNOAA MINUS OPEN-METEO TMAX BIAS")
    print(bias.to_string(index=False, float_format=lambda value: f"{value:.6f}"))
    LOGGER.info("Integration complete: daily=%d merged_daily=%d monthly_comparison=%d",
                len(stacked), len(merged), len(comparison))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
