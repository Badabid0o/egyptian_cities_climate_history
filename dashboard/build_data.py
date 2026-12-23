#!/usr/bin/env python3
"""Build the compact offline data bundle for the Egypt Climate Atlas dashboard.

Sources are the real outputs of the Team 11 Egyptian Cities Climate History
pipeline. No values are synthesised here: blanks remain null and every field is
copied or rounded from an existing CSV file.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent / "team_11_egyptian_cities_climate_history"


def read_csv(rel: str) -> list[dict[str, str]]:
    with (PROJECT / rel).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def num(value: str, digits: int = 2):
    if value is None or value == "" or value.lower() == "nan":
        return None
    return round(float(value), digits)


def boolean(value: str):
    if value == "":
        return None
    return value.strip().lower() == "true"


def slug(name: str) -> str:
    return name.lower().replace(" ", "-")


def main() -> None:
    daily = read_csv("data/final/daily_climate.csv")
    monthly = read_csv("data/final/monthly_comparison.csv")
    monthly_agg = read_csv("data/interim/monthly_aggregates.csv")
    yearly = read_csv("data/interim/yearly_aggregates.csv")
    hot_days = read_csv("data/interim/hot_days_per_year.csv")
    wiki_rows = read_csv("data/interim/wikipedia_monthly.csv")
    bias_rows = read_csv("reports/noaa_openmeteo_tmax_bias.csv")
    station_rows = read_csv("reports/station_city_matches.csv")
    ingestion = read_csv("reports/ingestion_summary.csv")
    reconciliation = read_csv("reports/reconciliation.csv")
    validation_text = (PROJECT / "reports/validation_report.md").read_text(encoding="utf-8")
    config_text = (PROJECT / "config.yaml").read_text(encoding="utf-8")

    # Dates: complete 1,461-day calendar covered by Open-Meteo for every city.
    dates = sorted({row["date"] for row in daily if row["source"] == "Open-Meteo"})
    date_index = {d: i for i, d in enumerate(dates)}
    assert len(dates) == 1461, len(dates)

    # Approved station metadata keyed by matched city.
    station_by_city = {
        row["matched_city"]: row
        for row in station_rows
        if row["matched_city"] and row["status"] in {"approved_config", "manual_approved"}
    }
    ingestion_by_city = {row["city"]: row for row in ingestion}
    bias_by_city = {row["city"]: row for row in bias_rows}

    # Parse coordinates from config.yaml (simple indentation-aware parser).
    coords: dict[str, tuple[float, float]] = {}
    current_city = None
    for line in config_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("- name:"):
            current_city = stripped.split(":", 1)[1].strip().strip('"')
        elif current_city and stripped.startswith("latitude:"):
            lat = float(stripped.split(":", 1)[1].strip())
        elif current_city and stripped.startswith("longitude:"):
            lon = float(stripped.split(":", 1)[1].strip())
            coords[current_city] = (lat, lon)
            current_city = None

    city_order = ["Cairo", "Alexandria", "Aswan", "Hurghada", "Mersa Matruh",
                  "Siwa", "Dakhla", "Kharga", "El Arish", "Minya"]

    # Index daily rows.
    om_daily: dict[str, dict[str, dict]] = {c: {} for c in city_order}
    noaa_daily: dict[str, dict[str, dict]] = {c: {} for c in city_order}
    for row in daily:
        target = om_daily if row["source"] == "Open-Meteo" else noaa_daily
        target[row["city"]][row["date"]] = row

    # Index monthly comparison.
    monthly_by: dict[tuple[str, str, str], dict] = {
        (row["city"], row["source"], row["month"]): row for row in monthly
    }
    month_names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                   "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

    cities_out = []
    for city in city_order:
        sid = slug(city)
        lat, lon = coords[city]
        station = station_by_city.get(city)
        ing = ingestion_by_city.get(city, {})
        bias = bias_by_city.get(city, {})

        om_series = {"tmax": [], "tmin": [], "rain": []}
        for date in dates:
            row = om_daily[city].get(date)
            om_series["tmax"].append(num(row["tmax_c"], 2) if row else None)
            om_series["tmin"].append(num(row["tmin_c"], 2) if row else None)
            om_series["rain"].append(num(row["rain_mm"], 2) if row else None)

        noaa_series = {"tmax": [], "tmin": [], "rain": []}
        for date in dates:
            row = noaa_daily[city].get(date)
            noaa_series["tmax"].append(num(row["tmax_c"], 2) if row else None)
            noaa_series["tmin"].append(num(row["tmin_c"], 2) if row else None)
            noaa_series["rain"].append(num(row["rain_mm"], 2) if row else None)

        wiki = {"tmax": [], "tmin": [], "rain": [], "period": []}
        om_monthly = {k: [] for k in ["tmax", "tmin", "rain", "tmaxDiff", "tminDiff",
                                      "rainDiff", "tmaxValid", "tmaxExpected",
                                      "tmaxLow", "tminValid", "tminExpected", "tminLow",
                                      "rainValid", "rainExpected", "rainLow"]}
        noaa_monthly = {k: [] for k in om_monthly}

        for mi, month in enumerate(month_names):
            wiki_month = next(
                row for row in wiki_rows if row["city"] == city and row["month"] == month
            )
            wiki["tmax"].append(num(wiki_month["tmax_c"], 3))
            wiki["tmin"].append(num(wiki_month["tmin_c"], 3))
            wiki["rain"].append(num(wiki_month["rain_mm"], 3))
            wiki["period"].append(wiki_month.get("source_period", ""))

            for source_name, bucket in (("Open-Meteo", om_monthly), ("NOAA", noaa_monthly)):
                row = monthly_by.get((city, source_name, month))
                if row is None:
                    for key in bucket:
                        bucket[key].append(None)
                    continue
                bucket["tmax"].append(num(row["tmax_c_2005_2008"], 3))
                bucket["tmin"].append(num(row["tmin_c_2005_2008"], 3))
                bucket["rain"].append(num(row["rain_mm_2005_2008"], 3))
                bucket["tmaxDiff"].append(num(row["tmax_c_difference"], 3))
                bucket["tminDiff"].append(num(row["tmin_c_difference"], 3))
                bucket["rainDiff"].append(num(row["rain_mm_difference"], 3))
                bucket["tmaxValid"].append(num(row["tmax_n_valid_days"], 0))
                bucket["tmaxExpected"].append(num(row["tmax_expected_days"], 0))
                bucket["tmaxLow"].append(boolean(row["tmax_low_coverage"]))
                bucket["tminValid"].append(num(row["tmin_n_valid_days"], 0))
                bucket["tminExpected"].append(num(row["tmin_expected_days"], 0))
                bucket["tminLow"].append(boolean(row["tmin_low_coverage"]))
                bucket["rainValid"].append(num(row["rain_n_valid_days"], 0))
                bucket["rainExpected"].append(num(row["rain_expected_days"], 0))
                bucket["rainLow"].append(boolean(row["rain_low_coverage"]))

        # Yearly aggregates and hot-day counts from the pipeline's interim tables.
        yearly_out = {}
        for source_name in ("Open-Meteo", "NOAA"):
            rows = sorted(
                [r for r in yearly if r["city"] == city and r["source"] == source_name],
                key=lambda r: int(r["year"]),
            )
            hot_rows = sorted(
                [r for r in hot_days if r["city"] == city and r["source"] == source_name],
                key=lambda r: int(r["year"]),
            )
            yearly_out[source_name] = {
                "years": [int(r["year"]) for r in rows],
                "tmax": [num(r["tmax_c"], 2) for r in rows],
                "tmin": [num(r["tmin_c"], 2) for r in rows],
                "rain": [num(r["rain_mm"], 2) for r in rows],
                "tmaxLow": [boolean(r["tmax_low_coverage"]) for r in rows],
                "hotDays": [int(float(r["hot_days"])) for r in hot_rows],
                "hotThreshold": 40,
            }

        bias_out = None
        if bias and bias.get("noaa_minus_openmeteo_tmax_c", "") != "":
            bias_out = {
                "n": int(float(bias["n_valid_paired_days"])),
                "noaaMean": num(bias["noaa_mean_tmax_c"], 3),
                "omMean": num(bias["openmeteo_mean_tmax_c"], 3),
                "noaaMinusOm": num(bias["noaa_minus_openmeteo_tmax_c"], 3),
            }

        cities_out.append({
            "id": sid,
            "name": city,
            "lat": lat,
            "lon": lon,
            "elevation": float(station["elevation"]) if station else None,
            "stationId": ing.get("noaa_station_id") or None,
            "stationName": station["station_name"].title() if station else None,
            "hasNoaa": bool(noaa_series["tmax"] and any(v is not None for v in noaa_series["tmax"])),
            "noaaStatus": ing.get("noaa_status", ""),
            "daily": {"openMeteo": om_series, "noaa": noaa_series},
            "monthly": {"wiki": wiki, "openMeteo": om_monthly, "noaa": noaa_monthly},
            "yearly": yearly_out,
            "bias": bias_out,
        })

    # Compact per-city quality / provenance details for the data summary.
    files = [
        {"path": "data/final/daily_climate.csv", "rows": len(daily), "role": "Unified daily observed stack: NOAA + Open-Meteo"},
        {"path": "data/final/monthly_comparison.csv", "rows": len(monthly), "role": "Monthly 2005–2008 climatology vs Wikipedia normals and differences"},
        {"path": "data/interim/monthly_aggregates.csv", "rows": len(monthly_agg), "role": "City × source × year × month aggregates"},
        {"path": "data/interim/yearly_aggregates.csv", "rows": len(yearly), "role": "Yearly city/source aggregates"},
        {"path": "data/interim/hot_days_per_year.csv", "rows": len(hot_days), "role": "Annual days above 40 °C by city/source"},
        {"path": "data/interim/wikipedia_monthly.csv", "rows": len(wiki_rows), "role": "Parsed Wikipedia monthly climate normals"},
        {"path": "reports/noaa_openmeteo_tmax_bias.csv", "rows": len(bias_rows), "role": "NOAA minus Open-Meteo paired-day Tmax difference"},
        {"path": "reports/validation_report.md", "rows": None, "rowsLabel": "11 / 11 checks", "role": "Automated validation report"},
        {"path": "reports/data_quality_report.md", "rows": None, "rowsLabel": "quality report", "role": "Cleaning rules, reconciliation and accepted value ranges"},
        {"path": "config.yaml", "rows": None, "rowsLabel": "rules & thresholds", "role": "City coordinates, period and thresholds"},
    ]

    counts = {
        "dailyStackRows": len(daily),
        "noaaRows": sum(1 for r in daily if r["source"] == "NOAA"),
        "openMeteoRows": sum(1 for r in daily if r["source"] == "Open-Meteo"),
        "monthlyComparisonRows": len(monthly),
        "wikipediaRows": len(wiki_rows),
        "rejectedSlots": sum(int(float(r["rejected_slots"])) for r in reconciliation),
        "acceptedSlots": sum(int(float(r["accepted_slots"])) for r in reconciliation),
        "validationChecks": "11 / 11",
        "hotDayThreshold": 40,
        "days": len(dates),
    }

    # Compute headline facts from actual outputs for transparency.
    import statistics
    city_means = []
    rain_totals = []
    for city in cities_out:
        tmax = [v for v in city["daily"]["openMeteo"]["tmax"] if v is not None]
        rain = [v for v in city["daily"]["openMeteo"]["rain"] if v is not None]
        city_means.append((statistics.mean(tmax), city["name"]))
        rain_totals.append((sum(rain), city["name"]))
    hottest = max(city_means)
    coolest = min(city_means)
    wettest = max(rain_totals)
    anomalies = []
    for city in cities_out:
        for mi, diff in enumerate(city["monthly"]["openMeteo"]["tmaxDiff"]):
            if diff is not None:
                anomalies.append((diff, city["name"], month_names[mi]))
    largest_anomaly = max(anomalies)

    counts["headline"] = {
        "hottestCity": hottest[1], "hottestMeanTmax": round(hottest[0], 2),
        "coolestCity": coolest[1], "coolestMeanTmax": round(coolest[0], 2),
        "wettestCity": wettest[1], "wettestTotalRain": round(wettest[0], 1),
        "largestAnomalyCity": largest_anomaly[1],
        "largestAnomalyMonth": largest_anomaly[2],
        "largestAnomaly": round(largest_anomaly[0], 2),
        "validationSource": validation_text.splitlines()[-1].strip("* ").strip(),
    }

    payload = {
        "meta": {
            "project": "Egyptian Cities Climate History",
            "team": "Team 11",
            "periodStart": dates[0],
            "periodEnd": dates[-1],
            "citiesCount": len(cities_out),
            "days": len(dates),
            "counts": counts,
            "files": files,
            "sources": [
                {"name": "NOAA GHCN-Daily", "role": "Daily station observations for 9 cities (Cairo has no usable NOAA series)."},
                {"name": "Open-Meteo Historical Weather API", "role": "Complete daily Tmax, Tmin and rain for all 10 cities, GMT."},
                {"name": "Wikipedia climate normals", "role": "Long-term monthly reference normals scraped from cached city tables."},
            ],
            "disclosures": [
                "No dedicated forecast or prediction model file exists in the project outputs. Monthly comparisons use Wikipedia climate normals as a reference baseline; differences are anomalies, not model forecasts.",
                "No confidence intervals or forecast error margins exist in the source files, so none are shown.",
                "Hourly temperature, condition labels, wind proxy, daily anomaly and weather scenes are rule-based derived visualizations from tmax_c, tmin_c and rain_mm.",
                "Heat-map glows are interpolated from city points for visual continuity; they are not gridded measurements.",
                "NOAA rainfall is severely incomplete and is not used as a reliable city rainfall record. NOAA and Wikipedia periods differ, so comparisons are descriptive.",
                "Four years (2005–2008) are shown descriptively and are not used to claim a long-term warming trend.",
            ],
        },
        "dates": dates,
        "cities": cities_out,
    }

    out = ROOT / "data.js"
    out.write_text(
        "/* Generated offline from the Team 11 pipeline outputs. Do not hand-edit. */\n"
        "window.CLIMATE_DATA = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )
    print(f"Wrote {out} ({out.stat().st_size / 1024:.1f} KB)")
    print("Headline:", json.dumps(counts["headline"], ensure_ascii=False))


if __name__ == "__main__":
    main()
