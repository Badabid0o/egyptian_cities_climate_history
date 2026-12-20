"""
Discovery Stage: Download NOAA GHCN-Daily station list and inventory,
list Egyptian stations, and measure each one's real 2005-2008 coverage
for TMAX, TMIN and PRCP.
"""
import argparse
import csv
import hashlib
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
import requests
import yaml
from rapidfuzz import process, fuzz
from tqdm import tqdm

# Add project root to path for config import
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Load configuration
with open(PROJECT_ROOT / "config.yaml", "r") as f:
    CONFIG = yaml.safe_load(f)

# Setup logging
log_dir = Path(CONFIG["paths"]["logs_dir"])
log_dir.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s UTC - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(log_dir / "pipeline.log"),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

# Constants from config
PERIOD_START = CONFIG["project"]["period_start"]
PERIOD_END = CONFIG["project"]["period_end"]
COUNTRY_CODE = CONFIG["noaa"]["country_code"]
ELEMENTS = CONFIG["noaa"]["elements"]
RAW_DIR = Path(CONFIG["paths"]["raw_dir"])
MANIFEST_FILE = Path(CONFIG["paths"]["manifest_file"])
STATION_COVERAGE_FILE = Path(CONFIG["paths"]["station_coverage_file"])
STATION_CITY_MATCH_FILE = Path(CONFIG["paths"]["station_city_match_file"])
CACHE_DIR = Path(CONFIG["cache"]["dir"])
CACHE_ENABLED = CONFIG["cache"]["enabled"]
REQUEST_TIMEOUT = CONFIG["noaa"]["request"]["timeout_seconds"]
MAX_RETRIES = CONFIG["noaa"]["request"]["max_retries"]
RETRY_BACKOFF = CONFIG["noaa"]["request"]["retry_backoff_factor"]
USER_AGENT = CONFIG["noaa"]["request"]["user_agent"]
FUZZY_THRESHOLD = CONFIG["thresholds"]["fuzzy_match_threshold"]
TARGET_CITIES = CONFIG["project"]["target_cities"]
MANUAL_STATION_APPROVALS = {
    str(name).strip().upper(): city
    for name, city in (CONFIG.get("station_city_manual_approvals") or {}).items()
}


class ManifestManager:
    """Manage the raw data manifest CSV."""

    def __init__(self, manifest_path: Path):
        self.manifest_path = manifest_path
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.manifest_path.exists():
            self._create_manifest()

    def _create_manifest(self):
        """Create empty manifest with headers."""
        df = pd.DataFrame(columns=[
            "file", "source_url", "retrieved_at_utc", "sha256", "rows", "notes"
        ])
        df.to_csv(self.manifest_path, index=False)

    def add_entry(self, file_path: Path, source_url: str, rows: int, notes: str = ""):
        """Add a new entry to the manifest."""
        sha256_hash = self._compute_sha256(file_path)
        retrieved_at = datetime.now(timezone.utc).isoformat(timespec='seconds')

        new_row = pd.DataFrame([{
            "file": file_path.name,
            "source_url": source_url,
            "retrieved_at_utc": retrieved_at,
            "sha256": sha256_hash,
            "rows": rows,
            "notes": notes
        }])

        if self.manifest_path.exists():
            manifest_df = pd.read_csv(self.manifest_path)
            manifest_df = pd.concat([manifest_df, new_row], ignore_index=True)
        else:
            manifest_df = new_row

        manifest_df.to_csv(self.manifest_path, index=False)
        logger.info(f"Manifest updated: {file_path.name} ({sha256_hash[:16]}...)")

    def _compute_sha256(self, file_path: Path) -> str:
        """Compute SHA256 hash of a file."""
        sha256 = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                sha256.update(chunk)
        return sha256.hexdigest()


class CacheManager:
    """Simple file-based cache for HTTP responses."""

    def __init__(self, cache_dir: Path, enabled: bool = True, max_age_days: int = 7):
        self.cache_dir = cache_dir
        self.enabled = enabled
        self.max_age_days = max_age_days
        if enabled:
            cache_dir.mkdir(parents=True, exist_ok=True)

    def _cache_key(self, url: str) -> str:
        """Generate a safe filename from URL."""
        return hashlib.md5(url.encode()).hexdigest()

    def get(self, url: str) -> Optional[bytes]:
        """Get cached response if valid."""
        if not self.enabled:
            return None

        cache_file = self.cache_dir / f"{self._cache_key(url)}.cache"
        if not cache_file.exists():
            return None

        # Check age
        mtime = datetime.fromtimestamp(cache_file.stat().st_mtime, tz=timezone.utc)
        age = datetime.now(timezone.utc) - mtime
        if age.days > self.max_age_days:
            return None

        logger.info(f"Cache hit: {url}")
        return cache_file.read_bytes()

    def set(self, url: str, content: bytes):
        """Save response to cache."""
        if not self.enabled:
            return

        cache_file = self.cache_dir / f"{self._cache_key(url)}.cache"
        cache_file.write_bytes(content)


class HTTPClient:
    """HTTP client with retries, timeouts, and caching."""

    def __init__(self, timeout: int, max_retries: int, backoff: float, user_agent: str, cache: CacheManager):
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.user_agent = user_agent
        self.cache = cache
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent})

    def get(self, url: str) -> requests.Response:
        """GET request with retries and caching."""
        # Try cache first
        cached = self.cache.get(url)
        if cached is not None:
            # Create a mock response object
            response = requests.Response()
            response._content = cached
            response.status_code = 200
            response.url = url
            return response

        last_exception = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self.session.get(url, timeout=self.timeout)
                response.raise_for_status()

                # Cache successful response
                self.cache.set(url, response.content)
                return response

            except requests.RequestException as e:
                last_exception = e
                if attempt < self.max_retries:
                    wait_time = self.backoff ** attempt
                    logger.warning(f"Attempt {attempt + 1} failed for {url}: {e}. Retrying in {wait_time}s...")
                    import time
                    time.sleep(wait_time)
                else:
                    logger.error(f"All retries exhausted for {url}: {e}")

        raise last_exception


def download_file(client: HTTPClient, url: str, dest_dir: Path, prefix: str) -> Tuple[Path, int]:
    """Download a file and save with dated name."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"{prefix}_{timestamp}.txt"
    filepath = dest_dir / filename

    logger.info(f"Downloading {url} -> {filepath}")
    response = client.get(url)
    filepath.write_bytes(response.content)

    # Count lines (rows)
    rows = len(response.content.decode('utf-8', errors='ignore').strip().split('\n'))
    return filepath, rows


def parse_station_list(filepath: Path) -> pd.DataFrame:
    """Parse NOAA GHCN-Daily station list (fixed-width format)."""
    # Format per NOAA documentation:
    # ID (11), LAT (9), LON (10), ELEV (7), STATE (3), NAME (30), ...
    colspecs = [(0, 11), (11, 20), (20, 30), (30, 37), (37, 40), (40, 70), (70, 73), (73, 75), (75, 79)]
    names = ["station_id", "latitude", "longitude", "elevation", "state", "name", "gsn_flag", "hcn_crn_flag", "wmo_id"]

    df = pd.read_fwf(filepath, colspecs=colspecs, names=names, header=None, dtype=str)
    df = df.map(lambda x: x.strip() if isinstance(x, str) else x)

    # Filter for Egypt by country prefix only (station_id starts with "EG" or "EM").
    # A coordinate bounding box is deliberately NOT used: it also captures stations
    # in neighbouring countries that fall inside the rectangle (e.g. Israeli "IS*"
    # stations near the Sinai border), which are outside this project's scope.
    egypt_df = df[df["station_id"].str.startswith(("EG", "EM"))].copy()

    logger.info(f"Found {len(egypt_df)} Egyptian stations from station list")
    return egypt_df


def parse_inventory(filepath: Path) -> pd.DataFrame:
    """Parse NOAA GHCN-Daily inventory file."""
    # Format: STATION_ID (11), LAT (9), LON (10), ELEMENT (4), FIRST_YEAR (4), LAST_YEAR (4)
    # Fixed-width layout (verified against data/raw/ghcnd_inventory_*.txt):
    #   [0:11] id, [11:20] lat, [20:30] lon, [31:35] element, [36:40] first year, [41:45] last year
    #   (columns 30, 35 and 40 are single separator spaces)
    colspecs = [(0, 11), (11, 20), (20, 30), (31, 35), (36, 40), (41, 45)]
    names = ["station_id", "latitude", "longitude", "element", "first_year", "last_year"]

    df = pd.read_fwf(filepath, colspecs=colspecs, names=names, header=None, dtype=str)
    df = df.map(lambda x: x.strip() if isinstance(x, str) else x)

    # Filter for Egyptian stations and needed elements
    egypt_df = df[df["station_id"].str.startswith(("EG", "EM"))].copy()
    egypt_df = egypt_df[egypt_df["element"].isin(ELEMENTS)].copy()
    egypt_df["first_year"] = pd.to_numeric(egypt_df["first_year"], errors='coerce')
    egypt_df["last_year"] = pd.to_numeric(egypt_df["last_year"], errors='coerce')

    logger.info(f"Found {len(egypt_df)} inventory entries for Egyptian stations")
    return egypt_df


def count_coverage_in_period(filepath: Path) -> Dict[str, int]:
    """Count actual numeric, non-missing days; never stringify NaN as present."""
    df = pd.read_csv(filepath)
    if "DATE" not in df.columns:
        raise ValueError(f"Unexpected format for {filepath.name}: no DATE column")
    df["DATE"] = pd.to_datetime(df["DATE"], format="%Y-%m-%d", errors="coerce")
    df = df.dropna(subset=["DATE"])
    period_df = df[df["DATE"].between(PERIOD_START, PERIOD_END)]
    counts = {}
    for elem in ELEMENTS:
        if elem not in period_df.columns:
            counts[elem] = 0
            continue
        values = pd.to_numeric(period_df[elem], errors="coerce")
        values = values.mask(values == -9999)
        counts[elem] = int(values.notna().sum())
    return counts


def measure_actual_coverage(client: HTTPClient, station_id: str, manifest: ManifestManager) -> Dict[str, int]:
    """Download station data and count actual days for TMAX, TMIN, PRCP in 2005-2008."""
    url = CONFIG["noaa"]["station_data_url_template"].format(station_id=station_id)
    cache_file = CACHE_DIR / f"{station_id}_data.csv"

    # Check cache first
    if CACHE_ENABLED and cache_file.exists():
        logger.info(f"Using cached data for {station_id}")
        content = cache_file.read_bytes()
        rows = len(content.decode('utf-8', errors='ignore').strip().split('\n')) - 1  # minus header
    else:
        try:
            response = client.get(url)
            content = response.content
            rows = len(response.content.decode('utf-8', errors='ignore').strip().split('\n')) - 1
            if CACHE_ENABLED:
                cache_file.write_bytes(content)
        except requests.RequestException as e:
            logger.warning(f"Failed to download {station_id}: {e}")
            return {"TMAX": 0, "TMIN": 0, "PRCP": 0, "total_rows": 0}

    # Save raw download with dated name
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    raw_filename = f"{station_id}_data_{timestamp}.csv"
    raw_filepath = RAW_DIR / raw_filename
    raw_filepath.write_bytes(content)
    manifest.add_entry(raw_filepath, url, rows, f"Station {station_id} daily data")

    try:
        counts = count_coverage_in_period(raw_filepath)
        counts["total_rows"] = rows
        return counts
    except Exception as e:
        logger.error(f"Error parsing {station_id}: {e}")
        return {"TMAX": 0, "TMIN": 0, "PRCP": 0, "total_rows": rows}


def fuzzy_match_stations_to_cities(stations_df: pd.DataFrame, cities: List[str], threshold: int) -> pd.DataFrame:
    """Match station names to city names using fuzzy matching."""
    results = []

    for _, station in stations_df.iterrows():
        station_name = station["station_name"]
        manual_city = MANUAL_STATION_APPROVALS.get(str(station_name).strip().upper())
        if manual_city:
            results.append({
                "station_id": station["station_id"],
                "station_name": station_name,
                "latitude": station["latitude"],
                "longitude": station["longitude"],
                "elevation": station["elevation"],
                "matched_city": manual_city,
                "match_score": 0,
                "status": "manual_approved"
            })
            continue

        best_match = process.extractOne(
            station_name,
            cities,
            scorer=fuzz.WRatio,
            score_cutoff=threshold
        )

        if best_match:
            city, score, _ = best_match
            results.append({
                "station_id": station["station_id"],
                "station_name": station_name,
                "latitude": station["latitude"],
                "longitude": station["longitude"],
                "elevation": station["elevation"],
                "matched_city": city,
                "match_score": score,
                "status": "matched"
            })
        else:
            # Try partial match on station name containing city name
            for city in cities:
                if city.lower() in station_name.lower():
                    results.append({
                        "station_id": station["station_id"],
                        "station_name": station_name,
                        "latitude": station["latitude"],
                        "longitude": station["longitude"],
                        "elevation": station["elevation"],
                        "matched_city": city,
                        "match_score": 100,
                        "status": "substring_match"
                    })
                    break
            else:
                results.append({
                    "station_id": station["station_id"],
                    "station_name": station_name,
                    "latitude": station["latitude"],
                    "longitude": station["longitude"],
                    "elevation": station["elevation"],
                    "matched_city": None,
                    "match_score": 0,
                    "status": "no_match"
                })

    return pd.DataFrame(results)


def latest_snapshot(prefix: str) -> Path:
    """Return the most recently retrieved manifested raw snapshot whose name starts with prefix."""
    with MANIFEST_FILE.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    candidates = [row for row in rows if row["file"].startswith(prefix)]
    if not candidates:
        raise FileNotFoundError(f"No manifested raw file starts with {prefix}")
    selected = max(candidates, key=lambda row: (row["retrieved_at_utc"], row["file"]))
    return RAW_DIR / selected["file"]


def regenerate_coverage_from_cache() -> None:
    """Rebuild the discovery reports from raw snapshots and cached station CSVs.

    No downloads and no manifest writes: the station set is rebuilt from the manifested
    GHCN-Daily station list and inventory snapshots, and the measured coverage is read
    from the cached per-station CSV files.
    """
    manifest_hash_before = hashlib.sha256(MANIFEST_FILE.read_bytes()).hexdigest()
    review_path = STATION_CITY_MATCH_FILE
    old_reviews = pd.read_csv(review_path) if review_path.exists() else pd.DataFrame()
    old_reviews = old_reviews.set_index("station_id") if not old_reviews.empty else old_reviews

    stations_df = parse_station_list(latest_snapshot("ghcnd_stations_"))
    inventory_df = parse_inventory(latest_snapshot("ghcnd_inventory_"))
    station_inventory = inventory_df.groupby("station_id").agg({
        "element": list,
        "first_year": "min",
        "last_year": "max"
    }).reset_index()
    stations_df = stations_df.merge(station_inventory, on="station_id", how="left")

    coverage_data = []
    for _, station in stations_df.iterrows():
        station_id = station["station_id"]
        cache_file = CACHE_DIR / f"{station_id}_data.csv"
        if cache_file.exists():
            counts = count_coverage_in_period(cache_file)
        else:
            logger.warning("Cached station file missing; coverage set to zero: %s", cache_file)
            counts = {element: 0 for element in ELEMENTS}
        elements = station.get("element", [])
        coverage_data.append({
            "station_id": station_id,
            "station_name": station["name"],
            "latitude": station["latitude"],
            "longitude": station["longitude"],
            "elevation": station["elevation"],
            "inventory_first_year": station.get("first_year", None),
            "inventory_last_year": station.get("last_year", None),
            "inventory_elements": ",".join(elements) if isinstance(elements, list) else "",
            "actual_TMAX_days": counts["TMAX"],
            "actual_TMIN_days": counts["TMIN"],
            "actual_PRCP_days": counts["PRCP"],
            "total_days": counts["TMAX"] + counts["TMIN"] + counts["PRCP"],
        })
    coverage_df = pd.DataFrame(coverage_data)

    coverage_df["usable"] = (
        (coverage_df["actual_TMAX_days"] >= CONFIG["thresholds"]["min_coverage_days_total"]) &
        (coverage_df["actual_TMIN_days"] >= CONFIG["thresholds"]["min_coverage_days_total"]) &
        (coverage_df["total_days"] >= CONFIG["thresholds"]["min_total_coverage_days"])
    )
    matches_df = fuzzy_match_stations_to_cities(coverage_df, TARGET_CITIES, FUZZY_THRESHOLD)
    matches_df["review_note"] = ""
    approved_stations = {city["noaa_station_id"]: city["name"] for city in CONFIG["cities"]
                         if city["noaa_station_id"]}
    for index, row in matches_df.iterrows():
        station_id = row["station_id"]
        if not old_reviews.empty and station_id in old_reviews.index:
            matches_df.at[index, "review_note"] = old_reviews.at[station_id, "review_note"] \
                if pd.notna(old_reviews.at[station_id, "review_note"]) else ""
        if station_id in approved_stations:
            old_status = old_reviews.at[station_id, "status"] if not old_reviews.empty and station_id in old_reviews.index else ""
            matches_df.at[index, "matched_city"] = approved_stations[station_id]
            if old_status == "manual_approved" or row.get("status") == "manual_approved":
                matches_df.at[index, "status"] = "manual_approved"
                matches_df.at[index, "match_score"] = 0
            else:
                matches_df.at[index, "status"] = "approved_config"
                matches_df.at[index, "match_score"] = 100

    coverage_with_matches = coverage_df.drop(columns=["matched_city", "match_score", "status"], errors="ignore").merge(
        matches_df[["station_id", "matched_city", "match_score", "status"]], on="station_id", how="left"
    )
    coverage_with_matches.to_csv(STATION_COVERAGE_FILE, index=False)
    matches_df.to_csv(STATION_CITY_MATCH_FILE, index=False)
    manifest_hash_after = hashlib.sha256(MANIFEST_FILE.read_bytes()).hexdigest()
    if manifest_hash_before != manifest_hash_after:
        raise AssertionError("Coverage-only regeneration modified MANIFEST.csv")
    logger.info("Regenerated coverage from cache; manifest unchanged (%s)", manifest_hash_after)
    display_cols = ["station_id", "station_name", "matched_city", "status",
                    "actual_TMAX_days", "actual_TMIN_days", "actual_PRCP_days", "usable"]
    print(coverage_with_matches[coverage_with_matches["matched_city"].isin(TARGET_CITIES)][display_cols].to_string(index=False))


def main():
    """Main discovery pipeline."""
    logger.info("=" * 60)
    logger.info("Starting Discovery Stage")
    logger.info(f"Period: {PERIOD_START} to {PERIOD_END}")
    logger.info("=" * 60)

    # Initialize components
    manifest = ManifestManager(MANIFEST_FILE)
    cache = CacheManager(CACHE_DIR, CACHE_ENABLED, CONFIG["cache"]["max_age_days"])
    client = HTTPClient(REQUEST_TIMEOUT, MAX_RETRIES, RETRY_BACKOFF, USER_AGENT, cache)

    # Step 1: Download station list
    logger.info("Downloading NOAA GHCN-Daily station list...")
    station_list_path, station_rows = download_file(
        client, CONFIG["noaa"]["station_list_url"], RAW_DIR, "ghcnd_stations"
    )
    manifest.add_entry(station_list_path, CONFIG["noaa"]["station_list_url"], station_rows, "Station list")

    # Step 2: Download inventory
    logger.info("Downloading NOAA GHCN-Daily inventory...")
    inventory_path, inventory_rows = download_file(
        client, CONFIG["noaa"]["inventory_url"], RAW_DIR, "ghcnd_inventory"
    )
    manifest.add_entry(inventory_path, CONFIG["noaa"]["inventory_url"], inventory_rows, "Inventory")

    # Step 3: Parse Egyptian stations
    logger.info("Parsing Egyptian stations...")
    stations_df = parse_station_list(station_list_path)
    inventory_df = parse_inventory(inventory_path)

    if stations_df.empty:
        logger.error("No Egyptian stations found!")
        return

    # Step 4: Get inventory info for each station
    station_inventory = inventory_df.groupby("station_id").agg({
        "element": list,
        "first_year": "min",
        "last_year": "max"
    }).reset_index()

    stations_df = stations_df.merge(station_inventory, on="station_id", how="left")

    # Step 5: Measure actual coverage for each station
    logger.info("Measuring actual 2005-2008 coverage for each station...")
    coverage_data = []

    for _, station in tqdm(stations_df.iterrows(), total=len(stations_df), desc="Checking coverage"):
        station_id = station["station_id"]
        counts = measure_actual_coverage(client, station_id, manifest)

        # Check inventory-reported years
        inv_first = station.get("first_year", None)
        inv_last = station.get("last_year", None)

        coverage_data.append({
            "station_id": station_id,
            "station_name": station["name"],
            "latitude": station["latitude"],
            "longitude": station["longitude"],
            "elevation": station["elevation"],
            "inventory_first_year": inv_first,
            "inventory_last_year": inv_last,
            "inventory_elements": ",".join(station.get("element", [])) if isinstance(station.get("element"), list) else "",
            "actual_TMAX_days": counts.get("TMAX", 0),
            "actual_TMIN_days": counts.get("TMIN", 0),
            "actual_PRCP_days": counts.get("PRCP", 0),
            "total_days": counts.get("TMAX", 0) + counts.get("TMIN", 0) + counts.get("PRCP", 0),
        })

    coverage_df = pd.DataFrame(coverage_data)

    # Step 6: Determine usability
    min_element_days_total = CONFIG["thresholds"]["min_coverage_days_total"]
    min_total_days = CONFIG["thresholds"]["min_total_coverage_days"]

    coverage_df["usable"] = (
        (coverage_df["actual_TMAX_days"] >= min_element_days_total) &
        (coverage_df["actual_TMIN_days"] >= min_element_days_total) &
        (coverage_df["total_days"] >= min_total_days)
    )

    # Step 7: Fuzzy match to cities
    logger.info("Matching stations to cities...")
    matches_df = fuzzy_match_stations_to_cities(coverage_df, TARGET_CITIES, FUZZY_THRESHOLD)

    # Merge coverage with matches
    coverage_with_matches = coverage_df.merge(
        matches_df[["station_id", "matched_city", "match_score", "status"]],
        on="station_id",
        how="left"
    )

    # Step 8: Save station coverage report
    STATION_COVERAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    coverage_with_matches.to_csv(STATION_COVERAGE_FILE, index=False)
    logger.info(f"Saved station coverage to {STATION_COVERAGE_FILE}")

    # Step 9: Save station-city matches for review
    STATION_CITY_MATCH_FILE.parent.mkdir(parents=True, exist_ok=True)
    matches_df.to_csv(STATION_CITY_MATCH_FILE, index=False)
    logger.info(f"Saved station-city matches for review to {STATION_CITY_MATCH_FILE}")

    # Step 10: Propose cities
    logger.info("\n" + "=" * 60)
    logger.info("PROPOSED CITIES AND STATIONS")
    logger.info("=" * 60)

    for city in TARGET_CITIES:
        city_stations = coverage_with_matches[coverage_with_matches["matched_city"] == city]
        usable_stations = city_stations[city_stations["usable"] == True]

        if not usable_stations.empty:
            best = usable_stations.loc[usable_stations["total_days"].idxmax()]
            logger.info(f"✓ {city}: Station {best['station_id']} ({best['station_name']}) - "
                        f"TMAX: {best['actual_TMAX_days']}, TMIN: {best['actual_TMIN_days']}, "
                        f"PRCP: {best['actual_PRCP_days']} days")
        else:
            # Check if any station matched but not usable
            if not city_stations.empty:
                best = city_stations.loc[city_stations["total_days"].idxmax()]
                logger.warning(f"⚠ {city}: Station {best['station_id']} ({best['station_name']}) - "
                               f"TMAX: {best['actual_TMAX_days']}, TMIN: {best['actual_TMIN_days']}, "
                               f"PRCP: {best['actual_PRCP_days']} days (INSUFFICIENT COVERAGE)")
            else:
                logger.warning(f"✗ {city}: NO STATION FOUND - Will use Open-Meteo only")

    logger.info("\nDiscovery stage complete!")
    logger.info(f"Manifest: {MANIFEST_FILE}")
    logger.info(f"Coverage report: {STATION_COVERAGE_FILE}")
    logger.info(f"Match review: {STATION_CITY_MATCH_FILE}")

    # Print coverage table
    print("\n" + "=" * 100)
    print("STATION COVERAGE TABLE (2005-2008)")
    print("=" * 100)
    display_cols = ["station_id", "station_name", "matched_city", "match_score", "status",
                    "actual_TMAX_days", "actual_TMIN_days", "actual_PRCP_days", "usable"]
    print(coverage_with_matches[display_cols].to_string(index=False))


def cli() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--regenerate-coverage", action="store_true",
                        help="Offline: rebuild coverage from cached station CSVs without manifest writes")
    args = parser.parse_args()
    if args.regenerate_coverage:
        regenerate_coverage_from_cache()
    else:
        main()


if __name__ == "__main__":
    cli()