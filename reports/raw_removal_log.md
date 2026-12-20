# Raw Removal Log

**Date of removal:** 2026-12-12
**Approved by:** project owner (explicit approval on 2026-12-12)
**Scope of change:** deletion of out-of-scope Israeli station raw files and their `MANIFEST.csv` rows only.

## 1. Reason for removal

`src/discovery.py::parse_station_list` selected Egyptian stations using **two** filters:

1. the country prefix (`station_id` starts with `EG` or `EM`), and
2. a geographic bounding box (latitude 22–32, longitude 25–35).

The bounding box also captured stations in neighbouring countries that fall inside the rectangle.
Six Israeli stations (`IS*`, `ISE*`, `ISM*`) near the Sinai border matched it and were therefore
downloaded, manifested, and listed in the discovery reports even though they are outside this
project's scope (Egyptian target cities only).

None of the six stations was ever selected for a target city: all six were `no_match` with an empty
`matched_city`, and the nine approved `noaa_station_id` values are all `EG*`/`EM*` stations. The
effect of the defect was limited to cosmetic discovery-report rows and to 18 extra manifested raw
CSVs. The final datasets were never affected.

The bounding box was removed in commit `bb78a86` ("Fix discovery station selection and inventory
column offsets"); station selection is now country-prefix-only. The files listed below are the
leftovers of the old behaviour and were removed so that a fresh discovery run can no longer
reproduce them.

## 2. Tracked raw files removed from `data/raw/` (18 files)

Each file below was git-tracked, existed on disk, and its SHA-256 matched its `MANIFEST.csv` row
exactly at the moment of removal. Each file appeared in **exactly one** manifest row; that row was
removed with it.

| # | `MANIFEST.csv` line (before removal) | File | SHA-256 | Rows |
|---|---|---|---|---|
| 1 | 27 | `IS000009972_data_20261211_090539.csv` | `f4a51db383a0963a201f6f00239628fa6aa4107953cb541fddf2a8649348d01e` | 27493 |
| 2 | 28 | `IS000051690_data_20261211_090540.csv` | `1b612b409c83f78a0df2ac3d8d0873d0d8d9569f7aca690ad592e3e1589ceffc` | 34670 |
| 3 | 29 | `ISE00100485_data_20261211_090541.csv` | `2409b6740dcbc26c1b6d8fe9950b0c0afa63e0673d55cbdc60130cd39751f832` | 3530 |
| 4 | 30 | `ISE00105694_data_20261211_090542.csv` | `d3717bb1d8e147ba1660d81ea6b5c40ccf2fdfe4b0c75ce770ecd9e32e2af31c` | 23509 |
| 5 | 31 | `ISE00175515_data_20261211_090542.csv` | `6ca361fec61b8457e0f69e55d12d6f3af0393b0a2834ead9e322c6bf6c574d90` | 12152 |
| 6 | 32 | `ISM00040190_data_20261211_090543.csv` | `1d56f016615d90a3c75dcee280c1949fb5cf5adbb776ab5f94194794bb371e70` | 6808 |
| 7 | 58 | `IS000009972_data_20261211_090742.csv` | `f4a51db383a0963a201f6f00239628fa6aa4107953cb541fddf2a8649348d01e` | 27493 |
| 8 | 59 | `IS000051690_data_20261211_090742.csv` | `1b612b409c83f78a0df2ac3d8d0873d0d8d9569f7aca690ad592e3e1589ceffc` | 34670 |
| 9 | 60 | `ISE00100485_data_20261211_090742.csv` | `2409b6740dcbc26c1b6d8fe9950b0c0afa63e0673d55cbdc60130cd39751f832` | 3530 |
| 10 | 61 | `ISE00105694_data_20261211_090742.csv` | `d3717bb1d8e147ba1660d81ea6b5c40ccf2fdfe4b0c75ce770ecd9e32e2af31c` | 23509 |
| 11 | 62 | `ISE00175515_data_20261211_090742.csv` | `6ca361fec61b8457e0f69e55d12d6f3af0393b0a2834ead9e322c6bf6c574d90` | 12152 |
| 12 | 63 | `ISM00040190_data_20261211_090742.csv` | `1d56f016615d90a3c75dcee280c1949fb5cf5adbb776ab5f94194794bb371e70` | 6808 |
| 13 | 89 | `IS000009972_data_20261211_091802.csv` | `f4a51db383a0963a201f6f00239628fa6aa4107953cb541fddf2a8649348d01e` | 27493 |
| 14 | 90 | `IS000051690_data_20261211_091802.csv` | `1b612b409c83f78a0df2ac3d8d0873d0d8d9569f7aca690ad592e3e1589ceffc` | 34670 |
| 15 | 91 | `ISE00100485_data_20261211_091803.csv` | `2409b6740dcbc26c1b6d8fe9950b0c0afa63e0673d55cbdc60130cd39751f832` | 3530 |
| 16 | 92 | `ISE00105694_data_20261211_091803.csv` | `d3717bb1d8e147ba1660d81ea6b5c40ccf2fdfe4b0c75ce770ecd9e32e2af31c` | 23509 |
| 17 | 93 | `ISE00175515_data_20261211_091803.csv` | `6ca361fec61b8457e0f69e55d12d6f3af0393b0a2834ead9e322c6bf6c574d90` | 12152 |
| 18 | 94 | `ISM00040190_data_20261211_091803.csv` | `1d56f016615d90a3c75dcee280c1949fb5cf5adbb776ab5f94194794bb371e70` | 6808 |

All 18 rows carried `source_url = https://www.ncei.noaa.gov/data/global-historical-climatology-network-daily/access/<STATION_ID>.csv`
and `notes = "Station <STATION_ID> daily data"`.

**Manifest rows removed:** exactly 18 (one per file above). Manifest entry count **123 → 105**.

## 3. Gitignored network-cache files removed from `data/raw/cache/` (6 files)

These files are **not** part of the tracked raw snapshot: `data/raw/cache/` is listed in `.gitignore`
(line 4) and `git ls-files data/raw/cache/` returns 0 files. They were HTTP-download cache copies
produced by the same faulty discovery run and were removed separately, on explicit approval, so that
an offline rerun cannot reuse stale Israeli station data.

| # | File | SHA-256 | Git-tracked? |
|---|---|---|---|
| 1 | `data/raw/cache/IS000009972_data.csv` | `f4a51db383a0963a201f6f00239628fa6aa4107953cb541fddf2a8649348d01e` | No (gitignored) |
| 2 | `data/raw/cache/IS000051690_data.csv` | `1b612b409c83f78a0df2ac3d8d0873d0d8d9569f7aca690ad592e3e1589ceffc` | No (gitignored) |
| 3 | `data/raw/cache/ISE00100485_data.csv` | `2409b6740dcbc26c1b6d8fe9950b0c0afa63e0673d55cbdc60130cd39751f832` | No (gitignored) |
| 4 | `data/raw/cache/ISE00105694_data.csv` | `d3717bb1d8e147ba1660d81ea6b5c40ccf2fdfe4b0c75ce770ecd9e32e2af31c` | No (gitignored) |
| 5 | `data/raw/cache/ISE00175515_data.csv` | `6ca361fec61b8457e0f69e55d12d6f3af0393b0a2834ead9e322c6bf6c574d90` | No (gitignored) |
| 6 | `data/raw/cache/ISM00040190_data.csv` | `1d56f016615d90a3c75dcee280c1949fb5cf5adbb776ab5f94194794bb371e70` | No (gitignored) |

Because these files are untracked and ignored, their deletion does **not** appear in any git commit
and does not affect the `MANIFEST.csv` entry count. Cache directory contents went from 61 files to 55.

## 4. What was *not* removed

* The 9 approved NOAA station files (`noaa_EGM00062318_*.csv`, `noaa_EG0000624*.csv`, …) — untouched.
* The 10 `openmeteo_*_2005-01-01_2008-12-31_*.json` files and the 11 `wikipedia_*_*.html` files — untouched.
* The 3 `ghcnd_stations_*.txt` and 3 `ghcnd_inventory_*.txt` source snapshots — untouched. The
  inventory file is the full NOAA master list and legitimately contains `IS*` lines as source text;
  it is not a per-station download and is not filtered.
* `data/final/*.csv`, `data/interim/*.csv`, `reports/*` (other than this log) — untouched by the
  removal step.

## 5. Post-removal verification

| Check | Result |
|---|---|
| `MANIFEST.csv` entries | 105 |
| Manifest rows whose file is missing | 0 |
| Manifest rows whose SHA-256 mismatches the file on disk | 0 |
| Files under `data/raw/` (excluding `cache/`) not listed in the manifest | 0 |
| Manifest entries pointing at a missing file | 0 |
| Git diff on `data/raw/MANIFEST.csv` | 18 deletions, 0 insertions |
| Tracked files matching `IS*` anywhere in the repository | 0 |
| Files matching `IS*` under `data/raw/cache/` | 0 |
