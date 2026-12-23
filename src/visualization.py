"""Offline pandas visualizations and data-generated findings for the climate project."""
from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
with (PROJECT_ROOT / "config.yaml").open(encoding="utf-8") as handle:
    CONFIG = yaml.safe_load(handle)
RAW_DIR = PROJECT_ROOT / CONFIG["paths"]["raw_dir"]
INTERIM_DIR = PROJECT_ROOT / CONFIG["paths"]["interim_dir"]
FINAL_DIR = PROJECT_ROOT / CONFIG["paths"]["final_dir"]
REJECTED_DIR = PROJECT_ROOT / CONFIG["paths"]["rejected_dir"]
REPORTS_DIR = PROJECT_ROOT / CONFIG["paths"]["reports_dir"]
FIGURES_DIR = REPORTS_DIR / "figures"
CITIES = CONFIG["project"]["target_cities"]
PERIOD_START = pd.Timestamp(CONFIG["project"]["period_start"])
PERIOD_END = pd.Timestamp(CONFIG["project"]["period_end"])
PERIOD_LABEL = f"{PERIOD_START.year}–{PERIOD_END.year}"
HOT_THRESHOLD = float(CONFIG["thresholds"]["hot_day_threshold_c"])
VALUE_COLUMNS = ("tmax_c", "tmin_c", "rain_mm")
ELEMENT_FOR_COLUMN = {"tmax_c": "TMAX", "tmin_c": "TMIN", "rain_mm": "PRCP"}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
LOGGER = logging.getLogger("visualization")


@dataclass
class FigureNote:
    title: str
    finding: str
    method: str = ""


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
    plt.rcParams.update({
        "figure.dpi": 120,
        "savefig.dpi": 160,
        "font.size": 10,
        "axes.titleweight": "bold",
        "axes.spines.top": False,
        "axes.spines.right": False,
    })


def save_figure(fig: plt.Figure, filename: str) -> None:
    path = FIGURES_DIR / filename
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    LOGGER.info("Saved figure %s", path)


def plot_yearly_tmax(yearly: pd.DataFrame) -> FigureNote:
    selected = yearly[yearly["source"].eq("Open-Meteo") & yearly["city"].isin(CITIES)].copy()
    pivot = selected.pivot(index="year", columns="city", values="tmax_c")
    pivot = pivot.reindex(columns=sorted(CITIES)).sort_index()
    fig, ax = plt.subplots(figsize=(13, 7.5), constrained_layout=True)
    pivot.plot(kind="line", marker="o", linewidth=1.8, ax=ax)
    ax.set_title(f"Yearly Average TMAX by City — Open-Meteo ({PERIOD_LABEL})")
    ax.set_xlabel("Year")
    ax.set_ylabel("Mean daily maximum temperature (°C)")
    ax.set_xticks(pivot.index)
    ax.grid(axis="y", alpha=0.25)
    ax.legend(title="City", bbox_to_anchor=(1.02, 1), loc="upper left", frameon=False)
    save_figure(fig, "yearly_tmax_openmeteo.png")

    city_means = pivot.mean().sort_values()
    low_city, high_city = city_means.index[0], city_means.index[-1]
    finding = (f"{high_city} has the highest multi-year mean of yearly TMAX values "
               f"({city_means.iloc[-1]:.2f} °C), while {low_city} has the lowest "
               f"({city_means.iloc[0]:.2f} °C). The year-to-year variation is descriptive "
               "and is not evidence of a warming trend over this short period.")
    return FigureNote("Yearly average TMAX by city", finding)


def plot_hot_days(hot_days: pd.DataFrame) -> FigureNote:
    cities = CONFIG["visualization"]["hot_day_cities"]
    selected = hot_days[hot_days["source"].eq("Open-Meteo") & hot_days["city"].isin(cities)]
    pivot = selected.pivot(index="year", columns="city", values="hot_days")
    pivot = pivot.reindex(columns=sorted(cities)).sort_index()
    fig, ax = plt.subplots(figsize=(10, 6), constrained_layout=True)
    pivot.plot(kind="bar", width=0.76, ax=ax)
    ax.set_title(f"Days with TMAX > {HOT_THRESHOLD:g} °C per Year — Open-Meteo")
    ax.set_xlabel("Year")
    ax.set_ylabel("Hot days (days/year)")
    ax.tick_params(axis="x", rotation=0)
    ax.grid(axis="y", alpha=0.25)
    ax.legend(title="City", frameon=False)
    for container in ax.containers:
        ax.bar_label(container, fmt="{:,.0f}", padding=2, fontsize=9)
    ax.set_ylim(0, float(pivot.max().max()) * 1.16)
    save_figure(fig, "hot_days_cairo_aswan.png")

    long_values = pivot.stack().rename("days").reset_index()
    maximum = long_values.loc[long_values["days"].idxmax()]
    ranges = long_values.groupby("city")["days"].agg(["min", "max"])
    range_text = "; ".join(f"{city}: {row['min']:,.0f}–{row['max']:,.0f} days"
                           for city, row in ranges.iterrows())
    finding = (f"{maximum['city']} has the highest displayed annual count in {int(maximum['year'])} "
               f"({maximum['days']:,.0f} days). Ranges across the displayed years are {range_text}; "
               "these counts do not establish a trend.")
    return FigureNote(f"Hot days for {' and '.join(cities)}", finding)


def plot_monthly_comparison(comparison: pd.DataFrame) -> FigureNote:
    city = CONFIG["visualization"]["monthly_comparison_city"]
    selected = comparison[comparison["city"].eq(city) &
                          comparison["source"].eq("Open-Meteo")].copy()
    selected["month"] = pd.Categorical(selected["month"], categories=MONTHS, ordered=True)
    selected = selected.sort_values("month").set_index("month")
    observed_period = PERIOD_LABEL
    periods = selected["source_period"].dropna().unique()
    wikipedia_period = "; ".join(str(period) for period in periods) or "period not stated"
    observed_label = f"{observed_period} Open-Meteo"
    wikipedia_label = f"Wikipedia ({wikipedia_period})"
    plot_frame = selected[["tmax_c_2005_2008", "wikipedia_tmax_c"]].rename(
        columns={"tmax_c_2005_2008": observed_label, "wikipedia_tmax_c": wikipedia_label})

    fig, ax = plt.subplots(figsize=(12, 6.5), constrained_layout=True)
    plot_frame.plot(kind="bar", width=0.78, ax=ax)
    ax.set_title(f"{city} Monthly TMAX: {observed_period} vs Wikipedia")
    ax.set_xlabel("Month")
    ax.set_ylabel("Mean daily maximum temperature (°C)")
    ax.tick_params(axis="x", rotation=0)
    ax.grid(axis="y", alpha=0.25)
    ax.legend(title="Period and source", frameon=False)
    save_figure(fig, "cairo_monthly_tmax_comparison.png")

    differences = selected["tmax_c_difference"].abs()
    month = differences.idxmax()
    row = selected.loc[month]
    finding = (f"The largest absolute monthly difference is in {month}: "
               f"{row['tmax_c_2005_2008']:.2f} °C for {observed_period} Open-Meteo versus "
               f"{row['wikipedia_tmax_c']:.2f} °C for Wikipedia ({row['tmax_c_difference']:+.2f} °C). "
               "The periods and source methods differ, so this is a descriptive comparison rather than a like-for-like trend.")
    return FigureNote(f"{city} monthly TMAX comparison", finding)


def expected_calendar() -> pd.DataFrame:
    pairs = []
    for city in CONFIG["cities"]:
        pairs.append({"city": city["name"], "source": "Open-Meteo"})
        if city["noaa_station_id"]:
            pairs.append({"city": city["name"], "source": "NOAA"})
    pairs_frame = pd.DataFrame(pairs).sort_values(["city", "source"])
    dates = pd.DataFrame({"date": pd.date_range(PERIOD_START, PERIOD_END, freq="D")})
    return pairs_frame.merge(dates, how="cross")


def load_raw_noaa() -> pd.DataFrame:
    manifest = pd.read_csv(RAW_DIR / "MANIFEST.csv")
    frames = []
    for city in CONFIG["cities"]:
        station = city["noaa_station_id"]
        if not station:
            continue
        candidates = manifest[manifest["file"].str.startswith(f"noaa_{station}_") &
                              manifest["file"].str.endswith(".csv")]
        if candidates.empty:
            raise FileNotFoundError(f"No manifested ingestion NOAA file for {station}")
        selected = candidates.sort_values(["retrieved_at_utc", "file"]).iloc[-1]
        frame = pd.read_csv(RAW_DIR / selected["file"])
        frame["date"] = pd.to_datetime(frame["DATE"], format="%Y-%m-%d", errors="coerce")
        frame = frame[frame["date"].between(PERIOD_START, PERIOD_END)].copy()
        frame["city"] = city["name"]
        frame["source"] = "NOAA"
        for column, element in ELEMENT_FOR_COLUMN.items():
            numeric = pd.to_numeric(frame[element], errors="coerce")
            frame[column] = numeric.mask(numeric.eq(-9999))
        frames.append(frame[["city", "source", "date", *VALUE_COLUMNS]])
    return pd.concat(frames, ignore_index=True)


def compute_missing_shares(expected: pd.DataFrame, raw: pd.DataFrame,
                           clean: pd.DataFrame) -> pd.DataFrame:
    """Compare missing slots on one complete expected city/source/date calendar."""
    keys = ["city", "source", "date"]
    raw_unique = raw.groupby(keys, as_index=False)[list(VALUE_COLUMNS)].first()
    clean_unique = clean.groupby(keys, as_index=False)[list(VALUE_COLUMNS)].first()
    before = expected.merge(raw_unique, on=keys, how="left", validate="one_to_one")
    after = expected.merge(clean_unique, on=keys, how="left", validate="one_to_one")
    denominator = len(expected)
    rows = []
    for column in VALUE_COLUMNS:
        before_missing = int(before[column].isna().sum())
        after_missing = int(after[column].isna().sum())
        rows.append({"column": ELEMENT_FOR_COLUMN[column],
                     "before_missing_slots": before_missing,
                     "after_missing_slots": after_missing,
                     "denominator_slots": denominator,
                     "before_missing_share": before_missing / denominator * 100,
                     "after_missing_share": after_missing / denominator * 100})
    return pd.DataFrame(rows)


def plot_missing_shares(missing: pd.DataFrame, rejected: pd.DataFrame,
                        expected_rows: int) -> FigureNote:
    plot_frame = missing.set_index("column")[["before_missing_share", "after_missing_share"]]
    plot_frame = plot_frame.rename(columns={"before_missing_share": "Before cleaning",
                                            "after_missing_share": "After cleaning"})
    plot_frame = plot_frame.sort_values("After cleaning")
    fig, ax = plt.subplots(figsize=(10, 6), constrained_layout=True)
    plot_frame.plot(kind="barh", width=0.72, ax=ax)
    ax.set_title(f"Missing Share per Column Before and After Cleaning ({PERIOD_LABEL})")
    ax.set_xlabel("Missing observation slots (%)")
    ax.set_ylabel("Climate column")
    ax.grid(axis="x", alpha=0.25)
    ax.legend(frameon=False)
    for container in ax.containers:
        labels = [f"{value:.2f}%" for value in container.datavalues]
        ax.bar_label(container, labels=labels, padding=3, fontsize=9)
    maximum = float(plot_frame.max().max())
    ax.set_xlim(0, maximum * 1.18 if maximum else 1)
    save_figure(fig, "missing_share_before_after.png")

    increased = missing[missing["after_missing_slots"].gt(missing["before_missing_slots"])]
    decreased = missing[missing["after_missing_slots"].lt(missing["before_missing_slots"])]
    unchanged = missing[missing["after_missing_slots"].eq(missing["before_missing_slots"])]
    changes = []
    if not increased.empty:
        changes.append("increases for " + ", ".join(increased["column"]))
    if not decreased.empty:
        changes.append("decreases for " + ", ".join(decreased["column"]))
    if not unchanged.empty:
        changes.append("remains unchanged for " + ", ".join(unchanged["column"]))
    qflag_tmax = rejected[rejected["reject_reason"].eq("nonempty_qflag") &
                          rejected["element"].eq("TMAX")]
    increase_total = int(increased["after_missing_slots"].sub(
        increased["before_missing_slots"]).sum())
    finding = (f"After cleaning, missing share {'; '.join(changes)}. "
               f"Increases total {increase_total:,} slot(s), while {len(qflag_tmax):,} numeric TMAX "
               "value(s) were rejected for non-empty QFLAGs; quality rejection can therefore increase "
               "missingness rather than reduce it.")
    noaa_series = sum(bool(city["noaa_station_id"]) for city in CONFIG["cities"])
    meteo_series = len(CONFIG["cities"])
    method = (f"Both before and after shares use {expected_rows:,} expected city/source/day slots per column: "
              f"{noaa_series} NOAA and {meteo_series} Open-Meteo city series over the complete configured calendar. "
              "Absent NOAA dates are included as missing in both calculations.")
    return FigureNote("Missing share before and after cleaning", finding, method)


def plot_noaa_tmax_histograms(raw_noaa: pd.DataFrame, clean_noaa: pd.DataFrame,
                              rejected: pd.DataFrame) -> FigureNote:
    raw_values = pd.to_numeric(raw_noaa["tmax_c"], errors="coerce").dropna()
    clean_values = pd.to_numeric(clean_noaa["tmax_c"], errors="coerce").dropna()
    qflags = rejected[rejected["reject_reason"].eq("nonempty_qflag") &
                      rejected["element"].eq("TMAX")]
    flag_names = ", ".join(sorted(qflags["qflag"].dropna().astype(str).unique())) or "none"
    bins = CONFIG["visualization"]["histogram_bins"]
    fig, axes = plt.subplots(1, 2, figsize=(14, 6), constrained_layout=True)
    raw_values.plot.hist(ax=axes[0], bins=bins, color="#D17A22", edgecolor="white")
    clean_values.plot.hist(ax=axes[1], bins=bins, color="#2166AC", edgecolor="white")
    axes[0].set_title("Before cleaning")
    axes[0].set_xlabel("NOAA TMAX (tenths of °C)")
    axes[1].set_title("After cleaning")
    axes[1].set_xlabel("NOAA TMAX (°C)")
    for ax in axes:
        ax.set_ylabel("Frequency (daily observations)")
        ax.grid(axis="y", alpha=0.2)
    fig.suptitle(f"NOAA TMAX Distribution — {len(qflags):,} QFLAG-flagged values rejected")
    save_figure(fig, "noaa_tmax_before_after_histograms.png")

    finding = (f"The raw histogram has {len(raw_values):,} numeric values spanning "
               f"{raw_values.min():.1f}–{raw_values.max():.1f} tenths of °C, while the cleaned histogram has "
               f"{len(clean_values):,} values spanning {clean_values.min():.1f}–{clean_values.max():.1f} °C. "
               f"The difference in counts is {len(qflags):,} rejected TMAX value(s) with QFLAG(s) {flag_names}; "
               "accepted values were converted to degrees Celsius, so the horizontal units intentionally differ.")
    return FigureNote("NOAA TMAX before and after cleaning", finding)


def plot_merge_counts(matches: pd.DataFrame) -> FigureNote:
    totals = matches[["matched", "noaa_only", "openmeteo_only"]].sum()
    totals.index = ["Matched", "NOAA-only", "Open-Meteo-only"]
    plot_frame = totals.to_frame(name="Daily rows")
    fig, ax = plt.subplots(figsize=(9, 6), constrained_layout=True)
    plot_frame.plot(kind="bar", legend=False, color="#4C78A8", width=0.62, ax=ax)
    ax.set_title("Main Daily Merge Results")
    ax.set_xlabel("Merge status")
    ax.set_ylabel("Daily rows")
    ax.tick_params(axis="x", rotation=15)
    ax.grid(axis="y", alpha=0.25)
    for container in ax.containers:
        ax.bar_label(container, labels=[f"{value:,.0f}" for value in container.datavalues], padding=3)
    ax.set_ylim(0, float(totals.max()) * 1.16)
    save_figure(fig, "daily_merge_match_counts.png")

    merged_rows = float(totals.sum())
    matched_share = float(totals.iloc[0]) / merged_rows * 100
    finding = (f"Matched rows account for {matched_share:.2f}% of the {merged_rows:,.0f} merged rows. "
               f"The figure also shows {totals.iloc[1]:,.0f} NOAA-only and "
               f"{totals.iloc[2]:,.0f} Open-Meteo-only rows, including the zero category explicitly.")
    return FigureNote("Main merge match counts", finding)


def write_notes(notes: list[FigureNote]) -> None:
    lines = [
        "# Visualization Notes", "",
        "All figures were generated offline with pandas plotting from local project files. "
        f"The configured analysis period is {PERIOD_LABEL}; descriptive variation over this short period is not used to claim a warming trend.", "",
    ]
    for note in notes:
        lines.extend([f"## {note.title}", ""])
        if note.method:
            lines.extend([f"**Method:** {note.method}", ""])
        lines.extend([f"**Finding:** {note.finding}", ""])
    (REPORTS_DIR / "visualization_notes.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    configure_logging()
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    LOGGER.info("Starting OFFLINE visualization with pandas plotting")
    yearly = pd.read_csv(INTERIM_DIR / "yearly_aggregates.csv")
    hot_days = pd.read_csv(INTERIM_DIR / "hot_days_per_year.csv")
    comparison = pd.read_csv(FINAL_DIR / "monthly_comparison.csv")
    daily = pd.read_csv(FINAL_DIR / "daily_climate.csv", parse_dates=["date"])
    clean_noaa = pd.read_csv(INTERIM_DIR / "noaa_clean.csv")
    openmeteo = pd.read_csv(INTERIM_DIR / "openmeteo_clean.csv", parse_dates=["date"])
    rejected = pd.read_csv(REJECTED_DIR / "noaa_rejected.csv")
    matches = pd.read_csv(REPORTS_DIR / "daily_match_counts.csv")

    expected = expected_calendar()
    raw_noaa = load_raw_noaa()
    raw_openmeteo = openmeteo[["city", "source", "date", *VALUE_COLUMNS]]
    raw = pd.concat([raw_noaa, raw_openmeteo], ignore_index=True)
    clean = daily[["city", "source", "date", *VALUE_COLUMNS]]
    missing = compute_missing_shares(expected, raw, clean)
    missing.to_csv(REPORTS_DIR / "visualization_missing_shares.csv", index=False, float_format="%.8f")

    notes = [
        plot_yearly_tmax(yearly),
        plot_hot_days(hot_days),
        plot_monthly_comparison(comparison),
        plot_missing_shares(missing, rejected, len(expected)),
        plot_noaa_tmax_histograms(raw_noaa, clean_noaa, rejected),
        plot_merge_counts(matches),
    ]
    write_notes(notes)
    print(missing.to_string(index=False))
    print(f"\nSaved {len(notes)} PNG figures to {FIGURES_DIR}")
    LOGGER.info("Visualization complete: figures=%d", len(notes))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
