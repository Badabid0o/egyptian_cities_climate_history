# Integration Report

All inputs were local files under `data/interim/`; integration was offline. No observations were edited or imputed.

## Keys, cardinality, and row reconciliation

| Operation | Keys | Cardinality | Rows before | Rows after | Result |
|---|---|---|---:|---:|---|
| Daily stack | `[city, date, source]` | Concatenation | NOAA 12,801 + Open-Meteo 14,610 | 27,411 | Sources retained in `source` |
| Daily source outer merge | `[city, date]` | One-to-one validated | NOAA 12,801; Open-Meteo 14,610 | 14,610 | matched 12,801; NOAA-only 0; Open-Meteo-only 1,809 |
| Monthly comparison outer merge | `[city, month]` | Many-to-one validated (source-specific climatology to Wikipedia) | Climatology 228; Wikipedia 120 | 228 | both 228; climatology-only 0; Wikipedia-only 0 |

For the daily outer merge: `output rows = matched + NOAA-only + Open-Meteo-only`. For the monthly merge, many-to-one means NOAA and Open-Meteo climatologies for the same city/month each compare with the same Wikipedia row.

## Daily matches per city

| city | matched | noaa_only | openmeteo_only |
| --- | --- | --- | --- |
| Cairo | 0 | 0 | 1461 |
| Alexandria | 1384 | 0 | 77 |
| Aswan | 1422 | 0 | 39 |
| Hurghada | 1409 | 0 | 52 |
| Mersa Matruh | 1405 | 0 | 56 |
| Siwa | 1449 | 0 | 12 |
| Dakhla | 1403 | 0 | 58 |
| Kharga | 1442 | 0 | 19 |
| El Arish | 1430 | 0 | 31 |
| Minya | 1457 | 0 | 4 |

The counts equal the expected 12,801 matched, 0 NOAA-only, and 1,809 Open-Meteo-only rows. Cairo contributes 1,461 Open-Meteo-only rows; the other 348 are dates with no cleaned NOAA daily row in the other cities.

## Monthly comparison

Differences are `2005-2008 climatology minus Wikipedia`; positive values mean the 2005-2008 value is higher. The output retains source-specific coverage counts/flags, Wikipedia `source_period`, footnotes, and merge indicators. Different normal periods are compared descriptively, not treated as equivalent measurement periods.

## NOAA minus Open-Meteo TMAX bias (matched days only)

Only rows matched on `[city, date]` with non-missing TMAX in both sources are used. Cairo has no NOAA series.

| city | n_valid_paired_days | noaa_mean_tmax_c | openmeteo_mean_tmax_c | noaa_minus_openmeteo_tmax_c |
| --- | --- | --- | --- | --- |
| Cairo | 0 |  |  |  |
| Alexandria | 1202 | 25.440433 | 24.445674 | 0.994759 |
| Aswan | 1232 | 34.587906 | 33.159497 | 1.428409 |
| Hurghada | 1174 | 30.23833 | 28.335945 | 1.902385 |
| Mersa Matruh | 1243 | 24.618021 | 24.4321 | 0.185921 |
| Siwa | 1403 | 30.408553 | 27.860513 | 2.54804 |
| Dakhla | 1360 | 32.761544 | 30.602574 | 2.158971 |
| Kharga | 1391 | 33.223436 | 30.406111 | 2.817326 |
| El Arish | 1355 | 27.022214 | 25.227454 | 1.79476 |
| Minya | 1399 | 29.86619 | 29.5995 | 0.26669 |

Positive values indicate higher NOAA TMAX on paired days; negative values indicate higher Open-Meteo TMAX. These are descriptive mean differences, not proof of a systematic instrument bias.

Possible causes, stated only as hypotheses, include station-versus-grid spatial representation, elevation or local microclimate differences, and differences between station observations and Open-Meteo's model/reanalysis-based estimates. This integration does not test those hypotheses.
