"""
Offline Wikipedia climate-table scraping. Reads only cached HTML under data/raw/.
Extracts mean daily maximum/minimum temperatures in °C and precipitation in mm.
"""
from __future__ import annotations

import csv
import logging
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import yaml
from bs4 import BeautifulSoup, Tag

PROJECT_ROOT = Path(__file__).resolve().parent.parent
with (PROJECT_ROOT / "config.yaml").open(encoding="utf-8") as handle:
    CONFIG = yaml.safe_load(handle)
RAW_DIR = PROJECT_ROOT / CONFIG["paths"]["raw_dir"]
INTERIM_DIR = PROJECT_ROOT / CONFIG["paths"]["interim_dir"]
REJECTED_DIR = PROJECT_ROOT / CONFIG["paths"]["rejected_dir"]
REPORTS_DIR = PROJECT_ROOT / CONFIG["paths"]["reports_dir"]
LOGGER = logging.getLogger("scraping")
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

FOOTNOTE_RE = re.compile(r"\[\s*(?:\d+|note\s+\d+|[a-zA-Z])\s*\]", re.IGNORECASE)
DAGGER_RE = re.compile(r"[†‡]")
NUMBER = r"[+\-−–—‑]?(?:\d{1,3}(?:[,\u00A0\u202F ]\d{3})+|\d+)(?:\.\d+)?"
UNIT = r"(?:°\s*[CFcf]|mm|inches|in\.?)"
PAIR_RE = re.compile(
    rf"^\s*(?P<first>{NUMBER})(?:\s*{UNIT})?\s*"
    rf"\(\s*(?P<second>{NUMBER})(?:\s*{UNIT})?\s*\)\s*$"
)
SINGLE_RE = re.compile(rf"^\s*(?P<first>{NUMBER})(?:\s*{UNIT})?\s*$")
PERIOD_RE = re.compile(r"\b(?:19|20)\d{2}\s*[–—-]\s*(?:(?:19|20)\d{2}|present)\b", re.IGNORECASE)


@dataclass
class CellParse:
    value: float | None
    footnotes: list[str]
    reject_reason: str | None


def normalize_number(value: str) -> float:
    normalized = value.translate(str.maketrans({"−": "-", "–": "-", "—": "-", "‑": "-"}))
    normalized = re.sub(r"[,\s\u00A0\u202F]", "", normalized)
    return float(normalized)


def metric_position(text: str, metric: str) -> str:
    """Return whether the metric value is first or second in a dual-unit cell/label."""
    compact = re.sub(r"\s+", " ", text.lower())
    if metric == "temperature":
        metric_match = re.search(r"°\s*c", compact)
        imperial_match = re.search(r"°\s*f", compact)
    else:
        metric_match = re.search(r"\bmm\b", compact)
        imperial_match = re.search(r"\b(?:inches|in\.?)\b", compact)
    if metric_match and imperial_match:
        return "first" if metric_match.start() < imperial_match.start() else "second"
    return "first"


def parse_cell(text: str, row_label: str, metric: str) -> CellParse:
    """Parse dual-unit cells, preserving footnotes and selecting °C or mm."""
    if metric not in {"temperature", "precipitation"}:
        raise ValueError(f"Unknown metric: {metric}")
    footnotes = FOOTNOTE_RE.findall(text) + DAGGER_RE.findall(text)
    cleaned = DAGGER_RE.sub("", FOOTNOTE_RE.sub("", text)).strip()
    if cleaned.lower() in {"", "—", "–", "-", "n/a", "na", "?"}:
        return CellParse(None, footnotes, "missing_cell")

    match = PAIR_RE.match(cleaned)
    position_source = cleaned if ("°" in cleaned or "mm" in cleaned.lower() or "inch" in cleaned.lower()) else row_label
    position = metric_position(position_source, metric)
    if match:
        token = match.group(position)
    else:
        single = SINGLE_RE.match(cleaned)
        if not single or position == "second":
            return CellParse(None, footnotes, "unparsed_cell")
        token = single.group("first")
    try:
        return CellParse(normalize_number(token), footnotes, None)
    except (ValueError, TypeError):
        return CellParse(None, footnotes, "unparsed_cell")


def metric_row_kind(label: str) -> str | None:
    normalized = " ".join(label.lower().split())
    if normalized.startswith(("mean daily maximum", "average high")):
        return "tmax_c"
    if normalized.startswith(("mean daily minimum", "average low")):
        return "tmin_c"
    if (normalized.startswith(("average precipitation mm", "average rainfall mm"))
            and "days" not in normalized):
        return "rain_mm"
    return None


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


def select_raw_html(city: str, manifest: list[dict[str, str]]) -> Path:
    slug = "_".join(city.lower().split())
    candidates = [row for row in manifest if row["file"].startswith(f"wikipedia_{slug}_")
                  and row["file"].endswith(".html")]
    if not candidates:
        raise FileNotFoundError(f"No cached Wikipedia HTML for {city}")
    selected = max(candidates, key=lambda row: (row["retrieved_at_utc"], row["file"]))
    return RAW_DIR / selected["file"]


def normalized_text(tag: Tag) -> str:
    return " ".join(tag.stripped_strings)


def source_period(header: str) -> str:
    match = PERIOD_RE.search(header)
    return re.sub(r"\s+", "", match.group(0)) if match else ""


def parse_table(city: str, table: Tag, table_index: int, raw_file: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, str]:
    rows = table.find_all("tr")
    header = normalized_text(rows[0]) if rows else ""
    period = source_period(header)
    metric_rows: dict[str, Tag] = {}
    for row in rows:
        cells = row.find_all(["th", "td"], recursive=False)
        if not cells:
            continue
        label = normalized_text(cells[0])
        kind = metric_row_kind(label)
        if kind and kind not in metric_rows:
            metric_rows[kind] = row

    output: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for month_index, month in enumerate(MONTHS):
        result: dict[str, Any] = {
            "city": city, "month": month, "tmax_c": None, "tmin_c": None,
            "rain_mm": None, "source_period": period, "footnotes": "",
        }
        footnotes: list[str] = []
        for column, metric in (("tmax_c", "temperature"), ("tmin_c", "temperature"),
                               ("rain_mm", "precipitation")):
            row = metric_rows.get(column)
            if row is None:
                rejected.append({"city": city, "month": month, "table_index": table_index,
                                 "row_label": column, "raw_cell": "", "raw_file": raw_file,
                                 "reject_reason": "missing_row"})
                continue
            cells = row.find_all(["th", "td"], recursive=False)
            label = normalized_text(cells[0])
            value_cells = cells[1:]
            if month_index >= len(value_cells):
                rejected.append({"city": city, "month": month, "table_index": table_index,
                                 "row_label": label, "raw_cell": "", "raw_file": raw_file,
                                 "reject_reason": "missing_cell"})
                continue
            raw_cell = normalized_text(value_cells[month_index])
            parsed = parse_cell(raw_cell, label, metric)
            for marker in parsed.footnotes:
                if marker not in footnotes:
                    footnotes.append(marker)
            if parsed.reject_reason:
                rejected.append({"city": city, "month": month, "table_index": table_index,
                                 "row_label": label, "raw_cell": raw_cell, "raw_file": raw_file,
                                 "reject_reason": parsed.reject_reason})
            else:
                result[column] = parsed.value
        result["footnotes"] = ";".join(footnotes)
        output.append(result)
    return output, rejected, header, period


def climate_tables(soup: BeautifulSoup) -> list[tuple[int, Tag]]:
    found = []
    for index, table in enumerate(soup.find_all("table"), start=1):
        text = normalized_text(table).lower()
        if "climate data for" in text and any(metric_row_kind(normalized_text(row.find_all(["th", "td"], recursive=False)[0]))
                                              for row in table.find_all("tr")
                                              if row.find_all(["th", "td"], recursive=False)):
            found.append((index, table))
    return found


def empty_city_tables(city: str, raw_file: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    output = []
    rejected = []
    for month in MONTHS:
        output.append({"city": city, "month": month, "tmax_c": None, "tmin_c": None,
                       "rain_mm": None, "source_period": "", "footnotes": ""})
        for column in ("tmax_c", "tmin_c", "rain_mm"):
            rejected.append({"city": city, "month": month, "table_index": "",
                             "row_label": column, "raw_cell": "", "raw_file": raw_file,
                             "reject_reason": "missing_climate_table"})
    return output, rejected


def main() -> int:
    configure_logging()
    INTERIM_DIR.mkdir(parents=True, exist_ok=True)
    REJECTED_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    LOGGER.info("Starting OFFLINE Wikipedia scraping from cached HTML")
    with (RAW_DIR / "MANIFEST.csv").open(newline="", encoding="utf-8") as handle:
        manifest = list(csv.DictReader(handle))

    selected_output: list[dict[str, Any]] = []
    all_rejected: list[dict[str, Any]] = []
    selection_rows: list[dict[str, Any]] = []
    hurghada_results: dict[str, list[dict[str, Any]]] = {}

    for city_config in CONFIG["cities"]:
        city = city_config["name"]
        path = select_raw_html(city, manifest)
        soup = BeautifulSoup(path.read_bytes(), "html.parser")
        tables = climate_tables(soup)
        parsed_tables = []
        for table_index, table in tables:
            records, rejected, header, period = parse_table(city, table, table_index, path.name)
            parsed_tables.append({"table_index": table_index, "records": records,
                                  "header": header, "period": period})
            all_rejected.extend(rejected)

        if not parsed_tables:
            records, rejected = empty_city_tables(city, path.name)
            selected_output.extend(records)
            all_rejected.extend(rejected)
            selection_rows.append({"city": city, "table_index": "", "header": "",
                                   "source_period": "", "selected": "no",
                                   "selection_reason": "No climate table with target rows found"})
            LOGGER.warning("%s: no climate table found", city)
            continue

        selected = parsed_tables[0]
        selection_reason = "Only climate table with target rows; selected"
        if city == "Hurghada":
            selected = next((table for table in parsed_tables if table["period"] == "1991–2020"), None)
            if selected is None:
                raise RuntimeError("Expected Hurghada 1991–2020 table was not found")
            selection_reason = ("Selected newer 1991–2020 Hurghada International Airport normals; "
                                "did not blend with older 1961–1990 table")
            for table in parsed_tables:
                hurghada_results[table["period"] or f"table_{table['table_index']}"] = table["records"]

        for table in parsed_tables:
            is_selected = table is selected
            reason = selection_reason if is_selected else "Retained for comparison only; older 1961–1990 period"
            selection_rows.append({"city": city, "table_index": table["table_index"],
                                   "header": table["header"], "source_period": table["period"],
                                   "selected": "yes" if is_selected else "no",
                                   "selection_reason": reason})
        selected_output.extend(selected["records"])
        LOGGER.info("%s: selected table %s period=%s; other_tables=%d", city,
                    selected["table_index"], selected["period"] or "not stated", len(parsed_tables) - 1)

    monthly = pd.DataFrame(selected_output, columns=[
        "city", "month", "tmax_c", "tmin_c", "rain_mm", "source_period", "footnotes"
    ])
    monthly["month"] = pd.Categorical(monthly["month"], categories=MONTHS, ordered=True)
    monthly = monthly.sort_values(["city", "month"]).reset_index(drop=True)
    monthly["month"] = monthly["month"].astype(str)
    monthly.to_csv(INTERIM_DIR / "wikipedia_monthly.csv", index=False)

    rejected_fields = ["city", "month", "table_index", "row_label", "raw_cell", "raw_file", "reject_reason"]
    rejected_df = pd.DataFrame(all_rejected, columns=rejected_fields)
    rejected_df.to_csv(REJECTED_DIR / "wikipedia_rejected.csv", index=False)
    selection_df = pd.DataFrame(selection_rows)
    selection_df.to_csv(REPORTS_DIR / "wikipedia_table_selection.csv", index=False)

    if len(hurghada_results) == 2:
        newer = {row["month"]: row for row in hurghada_results["1991–2020"]}
        older_period = next(period for period in hurghada_results if period != "1991–2020")
        older = {row["month"]: row for row in hurghada_results[older_period]}
        comparison = []
        for month in MONTHS:
            row = {"month": month}
            for column in ("tmax_c", "tmin_c", "rain_mm"):
                row[f"{column}_1991_2020"] = newer[month][column]
                row[f"{column}_{older_period.replace('–', '_')}"] = older[month][column]
            comparison.append(row)
        comparison_df = pd.DataFrame(comparison)
        comparison_df.to_csv(REPORTS_DIR / "hurghada_table_comparison.csv", index=False)
        print("\nHURGHADA TABLE COMPARISON")
        print(comparison_df.to_string(index=False))

    missing = monthly.groupby("city", sort=False)[["tmax_c", "tmin_c", "rain_mm"]].agg(
        lambda values: int(values.isna().sum())
    ).reset_index()
    missing["total_missing_cells"] = missing[["tmax_c", "tmin_c", "rain_mm"]].sum(axis=1)
    missing.to_csv(REPORTS_DIR / "wikipedia_missing_by_city.csv", index=False)

    report = [
        "# Wikipedia Scraping Report", "",
        "The scraper ran offline against manifested cached HTML. It selected mean daily maximum, mean daily minimum, and precipitation rows; precipitation-days rows were excluded. Dual-unit cells were checked for metric position, retaining °C and mm rather than assuming the first number was always metric.", "",
        "The numeric parser supports ASCII and Unicode minus signs, bracketed/dagger footnotes, comma/space/narrow-space thousands separators, and both metric-first and metric-second cells. Unparsed or missing cells remain null and are listed in `data/rejected/wikipedia_rejected.csv`; no values were imputed.", "",
        "## Hurghada selection", "",
        "Both tables were parsed. The selected table is **Hurghada International Airport, 1991–2020 normals**, because it is the newer, airport-specific normal period and aligns with the 1991–2020 period used by most other selected city tables. The **1961–1990** table is retained only in `reports/hurghada_table_comparison.csv`; periods were not blended.", "",
        "## Missing values by city", "", missing.to_string(index=False), "",
        f"Accepted monthly rows: {len(monthly)}. Rejected cells/rows: {len(rejected_df)}.",
    ]
    (REPORTS_DIR / "scraping_report.md").write_text("\n".join(report) + "\n", encoding="utf-8")

    for city in ("Cairo", "Aswan"):
        print(f"\n{city.upper()} PARSED MONTHLY TABLE")
        print(monthly[monthly["city"].eq(city)].to_string(index=False))
    print("\nMISSING VALUES PER CITY")
    print(missing.to_string(index=False))
    print("\nREJECTED COUNTS")
    if rejected_df.empty:
        print("0 rejected cells/rows")
    else:
        print(rejected_df.groupby(["city", "reject_reason"]).size().to_string())
    LOGGER.info("Scraping complete: monthly_rows=%d rejected=%d", len(monthly), len(rejected_df))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
