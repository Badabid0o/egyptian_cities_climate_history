# Egyptian Cities Climate History

## 1. Question

Which Egyptian cities are hottest, how often do they exceed 40 °C, and how do their 2005–2008 daily observations compare with long-term Wikipedia climate normals? The published tables answer this with a tidy daily record for ten cities and a monthly comparison against Wikipedia averages.

## 2. Sources

| Source | What it contributes | Main defects |
|---|---|---|
| [NOAA GHCN-Daily](https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily) | Daily station observations for nine cities: maximum temperature, minimum temperature and precipitation, in tenths of °C/mm with quality flags. | Station outages, blank values, `-9999` sentinels, non-empty quality flags, and very incomplete rainfall. Cairo has no usable NOAA series in the period. |
| [Open-Meteo Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api) | Complete daily maximum temperature, minimum temperature and rain for all ten city coordinates, in native °C/mm, requested with `timezone=GMT`. | Gridded/model-derived values rather than station measurements; can differ from station observations in level and local extremes. |
| [Wikipedia](https://en.wikipedia.org/wiki/Climate_of_Egypt) city climate tables | Long-term monthly mean maximum, mean minimum and precipitation for the ten cities, scraped from cached pages. | Dual °C/°F cells, footnote markers, table variants, and missing period labels for Dakhla and El Arish. |

The full reliability, readability, cleanliness and longevity assessment is in [`reports/source_evaluation.md`](reports/source_evaluation.md).

## 3. How to run

Requires Python 3.11+ (verified with Python 3.13.13). From the project root:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m src.pipeline
```

No API keys are needed. The command runs entirely offline from the frozen raw snapshot: it verifies all 105 manifest hashes, runs Cleaning → Scraping → Transformation → Integration → Validation → Visualization, checks the raw tree and manifest again, validates that the data dictionary covers every final column, and writes UTC timestamps to `logs/pipeline.log`. It stops with a non-zero exit code on a hash mismatch or a failed stage and never adds or edits raw files or manifest entries. The `data/raw/cache/` directory is a gitignored network cache, not part of the frozen snapshot, and the pipeline does not need it.

These live commands require network access. The first two append timestamped files and manifest rows and overwrite coverage/ingestion reports, so run them in a working copy if the submitted snapshot and reports must remain frozen:

```bash
python -m src.discovery
python -m src.ingestion
python -m src.ingestion --sample-size 10 --no-cache
```

`src.discovery` downloads the station list/inventory and measures coverage; `src.ingestion` downloads the approved NOAA, Open-Meteo and Wikipedia snapshots. The last command is a live smoke test: it writes at most 10 NOAA and 10 Open-Meteo daily records per city plus Wikipedia pages to a new `/tmp/opencode/egypt_climate_sample_*` tree, bypasses the cache, and leaves the project's raw files and manifest untouched. Add `--cities Cairo` to an ingestion or sample command to limit it to one city.

Outputs are `data/final/daily_climate.csv`, `data/final/monthly_comparison.csv`, `data/final/data_dictionary.csv`, the six figures in `reports/figures/`, and the reports. The submitted results come from the saved raw files; `src.pipeline` does not download.

## 4. Row counts

The frozen raw snapshot under `data/raw/` holds 105 manifested files (plus `MANIFEST.csv` itself): 3 GHCN-Daily station-list snapshots, 3 GHCN-Daily inventory snapshots, 69 NOAA daily station CSVs (23 Egyptian stations × 3 discovery runs), 9 ingested `noaa_<station_id>_<timestamp>.csv` files for the nine approved stations, 10 Open-Meteo JSON snapshots and 11 Wikipedia snapshots (10 city pages plus `robots.txt`). Every file is listed in `data/raw/MANIFEST.csv` with its SHA-256 hash and retrieval timestamp.

Out-of-scope Israeli stations are no longer part of the snapshot. Discovery now selects stations by the `EG`/`EM` station-ID prefix only; the earlier latitude/longitude bounding box had also admitted six Israeli stations near the Sinai border, whose 18 raw CSV files and the matching manifest rows were deleted. The per-file hashes and the verification evidence are in [`reports/raw_removal_log.md`](reports/raw_removal_log.md).

Raw, rejected and final counts reconcile as follows.

| Source | Raw records | Rejected records | Final records |
|---|---:|---:|---:|
| NOAA GHCN-Daily | 173,149 daily station rows = 713,794 element observation slots | 14,617 slots: 14,602 `missing_value` + 15 `nonempty_qflag` | 24,575 accepted slots → 12,801 daily rows |
| Open-Meteo | 14,610 daily rows = 43,830 slots | 0 | 43,830 accepted slots → 14,610 daily rows |
| Wikipedia | 10 cached city pages → 120 monthly rows | 0 rows/cells | 120 monthly rows |

NOAA slot reconciliation: `713,794 = 660,077 out-of-period + 14,525 unused element slots + 14,617 rejected + 24,575 accepted`. Every rejected slot is saved in `data/rejected/` with one `reject_reason`; rejected records are not deleted.

The daily stack is `12,801 NOAA + 14,610 Open-Meteo = 27,411 rows × 7 columns`. The daily source outer merge has 14,610 rows: 12,801 matched, 0 NOAA-only and 1,809 Open-Meteo-only (87.62% matched). The monthly comparison is `9 NOAA cities × 12 + 10 Open-Meteo cities × 12 = 228 rows × 24 columns`; all 228 comparisons matched a Wikipedia row, and Cairo contributes Open-Meteo comparisons only.

## 5. Key cleaning decisions

1. **NOAA units are tenths.** TMAX/TMIN were divided by 10 to °C and PRCP by 10 to mm; Open-Meteo values were checked against its `daily_units` metadata and left native. Raw-versus-converted examples are in `reports/unit_conversion_examples.csv`.
2. **No imputation or zero filling.** Blanks, `-9999`, nulls, invalid numbers, invalid dates and duplicates are rejected; missing observations stay null. Entirely absent NOAA dates are counted in `reports/missing_days_per_year.csv`, not inserted as synthetic rows.
3. **Every non-empty quality flag is rejected.** This removed 15 TMAX values, all carrying flag `O`; no flagged value was silently kept. The rejection counts are 14,602 missing values plus 15 quality-flag values.
4. **Coverage was screened over the full four years.** Discovery marks a station `usable` when it has at least 300 valid TMAX days, 300 valid TMIN days and 1,000 valid days in total across 2005–2008. The final NOAA stations were approved by us and are the nine `noaa_station_id` values in `config.yaml`; discovery's `usable` flag is advisory. Cairo has no approved NOAA station and is Open-Meteo-only.
5. **Dates are ISO and the analysis window is fixed.** Both daily sources were parsed to `YYYY-MM-DD` and filtered to 2005-01-01–2008-12-31; invalid dates are logged and rejected. Open-Meteo was requested in GMT, while NOAA dates are station observation dates; no local-day shift was applied. Wikipedia contributes monthly normals rather than daily dates.
6. **Wikipedia cells are parsed by unit position.** The metric value is extracted from dual °C/°F or mm/inches cells, precipitation-days rows are excluded, and data-cell footnote markers are retained in `footnotes` (none were present, so it is empty). Hurghada's 1991–2020 airport table was selected; the older 1961–1990 table was not blended.
7. **Coverage flags are column-specific.** A city/year/column is low-coverage when it has no valid values or more than 30 unusable expected days. Flags are never combined across TMAX, TMIN and PRCP. `reports/missing_days_per_year.csv` records a per-row `figure_use` label, but plotting does not read it: time-series/hot-day figures use Open-Meteo, and the NOAA histogram is an overall distribution, not a city-year comparison.
8. **Reconciliation uses element slots, not CSV lines.** NOAA contributes one slot per element column per daily row (including unused elements); Open-Meteo contributes three. This makes accepted + rejected + out-of-period + unused equal the raw total exactly.

## 6. Figures

All six figures are generated by `src.visualization` with pandas plotting and saved in `reports/figures/`. Findings are in `reports/visualization_notes.md`.

1. **`yearly_tmax_openmeteo.png` — yearly mean TMAX by city (line).** Aswan has the highest multi-year mean of yearly TMAX values (32.96 °C) and Alexandria the lowest (24.27 °C); the year-to-year variation is descriptive, not a trend.
2. **`hot_days_cairo_aswan.png` — days above 40 °C per year (bars).** Aswan reaches 78 hot days in 2005 (range 60–78 across the displayed years); Cairo ranges from 2 to 12. These short-period counts do not establish a trend.
3. **`cairo_monthly_tmax_comparison.png` — Cairo monthly TMAX, 2005–2008 vs Wikipedia (grouped bars).** The largest absolute difference is August: 36.67 °C for 2005–2008 Open-Meteo versus 34.90 °C for Wikipedia (+1.77 °C).
4. **`missing_share_before_after.png` — share of missing values per column before/after cleaning (horizontal bars).** TMAX missing share rises from 4.953348% to 5.007385%, TMIN stays at 8.959256% and PRCP at 39.608776% of 27,759 expected city/source/day slots per column.
5. **`noaa_tmax_before_after_histograms.png` — NOAA TMAX before/after cleaning (histograms).** The raw histogram has 11,774 numeric values spanning 104.0–480.0 tenths of °C; the cleaned histogram has 11,759 values spanning 10.4–48.0 °C, the 15-value difference being the rejected `O` flags.
6. **`daily_merge_match_counts.png` — main daily merge match counts (bars).** 12,801 rows match (87.62% of 14,610), with 0 NOAA-only and 1,809 Open-Meteo-only rows; the zero category is shown explicitly.

## 7. Limitations

- **Cairo has no NOAA data.** Its approved station candidates had zero usable 2005–2008 observations, so Cairo's daily series and monthly comparison are Open-Meteo-only.
- **NOAA and Open-Meteo TMAX disagree.** On paired days NOAA TMAX is 0.185921–2.817326 °C higher across the nine NOAA cities. This is a descriptive difference; the project does not prove an instrument bias.
- **NOAA rainfall is severely incomplete.** Valid PRCP days per station range from 194 to 346 over the four years, and all 36 NOAA city-year rain series are low-coverage. NOAA rain is therefore not a reliable city rainfall record, and missing rain was never replaced by zero.
- **Some approved stations have weak individual years.** The coverage screen uses four-year totals, so sparse years remain: Alexandria TMIN has 883 valid days in total (183–251 per year), Hurghada TMAX is below 300 in 2005–2007, and PRCP has no separate minimum.
- **GMT and local days differ.** Open-Meteo days are GMT calendar days, while NOAA dates are station observation dates; no timezone conversion was applied, so daily pairing can be offset around local midnight.
- **Wikipedia periods are incomplete.** Dakhla and El Arish tables do not state a normal period in their cached headers, so their `source_period` is blank.
- **Comparison periods differ.** The climate data cover 2005–2008, while Wikipedia normals are mostly 1991–2020 and Kharga is 2000–2020. Differences mix period, method and source, so they are descriptive rather than like-for-like.
- **Four years are not a trend.** The 2005–2008 window is too short to establish long-term warming or a change in extreme-heat frequency, and the figures do not claim one.

## 8. Team roles

The six submission roles are placeholders to be filled with the team's names before the defense.

1. **`<Member 1 name>` — Files and profiling lead:** raw snapshots, `data/raw/MANIFEST.csv`, `reports/source_evaluation.md`, `reports/data_quality_report.md`, station coverage and profiling.
2. **`<Member 2 name>` — API and integration lead:** `src/ingestion.py`, `src/integration.py`, API retries/timeouts and `reports/integration_report.md`.
3. **`<Member 3 name>` — Scraping and text lead:** `src/scraping.py`, cached Wikipedia pages, HTML/table parsing and `reports/scraping_report.md`.
4. **`<Member 4 name>` — Cleaning lead:** `src/cleaning.py`, missing-value policy, quality flags, fuzzy matching, `reports/cleaning_changelog.csv` and `data/rejected/`.
5. **`<Member 5 name>` — Dates and transformation lead:** `src/transformation.py`, date/timezone handling, monthly/yearly aggregates, hot-day counts and `src/visualization.py`.
6. **`<Member 6 name>` — Validation and publishing lead:** `src/validation.py`, `src/pipeline.py`, `config.yaml`, `schedule.md`, `README.md`, the final datasets and `data/final/data_dictionary.csv`.
