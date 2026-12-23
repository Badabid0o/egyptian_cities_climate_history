# Wikipedia Scraping Report

The scraper ran offline against manifested cached HTML. It selected mean daily maximum, mean daily minimum, and precipitation rows; precipitation-days rows were excluded. Dual-unit cells were checked for metric position, retaining °C and mm rather than assuming the first number was always metric.

The numeric parser supports ASCII and Unicode minus signs, bracketed/dagger footnotes, comma/space/narrow-space thousands separators, and both metric-first and metric-second cells. Unparsed or missing cells remain null and are listed in `data/rejected/wikipedia_rejected.csv`; no values were imputed.

## Hurghada selection

Both tables were parsed. The selected table is **Hurghada International Airport, 1991–2020 normals**, because it is the newer, airport-specific normal period and aligns with the 1991–2020 period used by most other selected city tables. The **1961–1990** table is retained only in `reports/hurghada_table_comparison.csv`; periods were not blended.

## Missing values by city

        city  tmax_c  tmin_c  rain_mm  total_missing_cells
  Alexandria       0       0        0                    0
       Aswan       0       0        0                    0
       Cairo       0       0        0                    0
      Dakhla       0       0        0                    0
    El Arish       0       0        0                    0
    Hurghada       0       0        0                    0
      Kharga       0       0        0                    0
Mersa Matruh       0       0        0                    0
       Minya       0       0        0                    0
        Siwa       0       0        0                    0

Accepted monthly rows: 120. Rejected cells/rows: 0.
