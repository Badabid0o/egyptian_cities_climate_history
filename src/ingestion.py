"""
Ingestion stage: snapshot NOAA station files, Open-Meteo daily data, and
one Wikipedia page per approved city. Raw files are immutable, dated, hashed,
and listed in MANIFEST.csv. Wikipedia values are not parsed at this stage.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import logging
import re
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests
import yaml
from bs4 import BeautifulSoup

PROJECT_ROOT = Path(__file__).resolve().parent.parent
with (PROJECT_ROOT / "config.yaml").open(encoding="utf-8") as handle:
    CONFIG = yaml.safe_load(handle)

PERIOD_START = CONFIG["project"]["period_start"]
PERIOD_END = CONFIG["project"]["period_end"]
CACHE_DIR = PROJECT_ROOT / CONFIG["paths"]["raw_dir"] / "cache" / "ingestion"
LOGGER = logging.getLogger("ingestion")
SUMMARY_FIELDS = [
    "city", "noaa_station_id", "noaa_status", "noaa_raw_file", "noaa_raw_rows",
    "openmeteo_status", "openmeteo_raw_file", "openmeteo_rows",
    "openmeteo_start", "openmeteo_end", "openmeteo_timezone",
    "wikipedia_status", "wikipedia_url", "wikipedia_final_url",
    "wikipedia_raw_file", "wikipedia_html_lines", "wikipedia_climate_table",
    "wikipedia_climate_table_count",
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def configure_logging(output_root: Path) -> None:
    log_path = output_root / CONFIG["paths"]["logs_dir"] / "pipeline.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s UTC - %(levelname)s - %(message)s")
    formatter.converter = time.gmtime
    logging.basicConfig(
        level=logging.INFO,
        handlers=[logging.FileHandler(log_path), logging.StreamHandler(sys.stdout)],
        format="%(message)s",
        force=True,
    )
    for handler in logging.getLogger().handlers:
        handler.setFormatter(formatter)


@dataclass
class FetchResult:
    url: str
    final_url: str
    retrieved_at_utc: str
    content: bytes
    from_cache: bool
    metadata: dict[str, Any]


class ResponseCache:
    """Permanent response cache: later runs never refetch a saved snapshot."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)

    def _paths(self, url: str) -> tuple[Path, Path]:
        key = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return self.directory / f"{key}.body", self.directory / f"{key}.json"

    def load(self, url: str) -> FetchResult | None:
        body_path, metadata_path = self._paths(url)
        if not body_path.exists() or not metadata_path.exists():
            return None
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        return FetchResult(
            url=url,
            final_url=metadata["final_url"],
            retrieved_at_utc=metadata["retrieved_at_utc"],
            content=body_path.read_bytes(),
            from_cache=True,
            metadata=metadata,
        )

    def save(self, url: str, final_url: str, content: bytes) -> FetchResult:
        body_path, metadata_path = self._paths(url)
        metadata = {
            "source_url": url,
            "final_url": final_url,
            "retrieved_at_utc": utc_now_iso(),
            "response_sha256": sha256_bytes(content),
        }
        body_path.write_bytes(content)
        metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        return FetchResult(url, final_url, metadata["retrieved_at_utc"], content, False, metadata)

    def remember_raw(self, url: str, raw_file: str, raw_sha256: str, rows: int) -> None:
        _, metadata_path = self._paths(url)
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        metadata.update({"raw_file": raw_file, "raw_sha256": raw_sha256, "raw_rows": rows})
        metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")


class HTTPClient:
    """Requests with timeouts, exponential retries, cache, and Wikipedia delay."""

    def __init__(self, name: str, request_config: dict[str, Any], cache: ResponseCache,
                 offline: bool, min_interval_seconds: float = 0.0, no_cache: bool = False):
        self.name = name
        self.timeout = request_config["timeout_seconds"]
        self.max_retries = request_config["max_retries"]
        self.backoff = request_config["retry_backoff_factor"]
        self.cache = cache
        self.offline = offline
        self.no_cache = no_cache
        self.min_interval_seconds = min_interval_seconds
        self.last_live_request: float | None = None
        self.network_requests = 0
        self.cache_hits = 0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": request_config["user_agent"]})

    def _wait_for_wikipedia(self, url: str) -> None:
        if urlparse(url).hostname != "en.wikipedia.org" or self.last_live_request is None:
            return
        elapsed = time.monotonic() - self.last_live_request
        remaining = self.min_interval_seconds - elapsed
        if remaining > 0:
            time.sleep(remaining)

    def get(self, url: str) -> FetchResult:
        cached = None if self.no_cache else self.cache.load(url)
        if cached is not None:
            self.cache_hits += 1
            LOGGER.info("CACHE %-10s %s", self.name, url)
            return cached
        if self.offline:
            raise RuntimeError(f"Offline mode: no cached response for {url}")

        retryable_statuses = {429, 500, 502, 503, 504}
        for attempt in range(self.max_retries + 1):
            self._wait_for_wikipedia(url)
            self.network_requests += 1
            try:
                response = self.session.get(url, timeout=self.timeout)
                self.last_live_request = time.monotonic()
                if response.status_code in retryable_statuses:
                    raise requests.HTTPError(f"Retryable HTTP {response.status_code}", response=response)
                response.raise_for_status()
                if self.no_cache:
                    retrieved_at = utc_now_iso()
                    result = FetchResult(url, response.url, retrieved_at, response.content, False, {
                        "source_url": url, "final_url": response.url,
                        "retrieved_at_utc": retrieved_at,
                        "response_sha256": sha256_bytes(response.content),
                    })
                else:
                    result = self.cache.save(url, response.url, response.content)
                LOGGER.info("FETCH %-10s %s", self.name, url)
                return result
            except requests.RequestException as exc:
                self.last_live_request = time.monotonic()
                if attempt >= self.max_retries:
                    raise
                delay = self.backoff ** attempt
                LOGGER.warning("Retry %d/%d for %s in %.1fs: %s",
                               attempt + 1, self.max_retries, url, delay, exc)
                time.sleep(delay)
        raise RuntimeError(f"Unreachable retry state for {url}")


@dataclass
class RawRecord:
    path: Path
    sha256: str
    rows: int
    reused: bool


class RawArchive:
    def __init__(self, output_root: Path, cache: ResponseCache, sample_mode: bool):
        self.output_root = output_root
        self.raw_dir = output_root / CONFIG["paths"]["raw_dir"]
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = output_root / CONFIG["paths"]["manifest_file"]
        self.cache = cache
        self.sample_mode = sample_mode
        self.saved_count = 0
        self.reused_count = 0
        if not self.manifest_path.exists():
            self.manifest_path.touch()

    def _unique_path(self, prefix: str, extension: str) -> Path:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        path = self.raw_dir / f"{prefix}_{timestamp}.{extension}"
        counter = 1
        while path.exists():
            path = self.raw_dir / f"{prefix}_{timestamp}_{counter}.{extension}"
            counter += 1
        return path

    def _append_manifest(self, record: RawRecord, source_url: str,
                         retrieved_at_utc: str, notes: str) -> None:
        row = {
            "file": record.path.name,
            "source_url": source_url,
            "retrieved_at_utc": retrieved_at_utc,
            "sha256": record.sha256,
            "rows": record.rows,
            "notes": notes,
        }
        needs_header = self.manifest_path.stat().st_size == 0
        with self.manifest_path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(row))
            if needs_header:
                writer.writeheader()
            writer.writerow(row)

    def save(self, fetched: FetchResult, prefix: str, extension: str,
             content: bytes, rows: int, notes: str) -> RawRecord:
        # Normal reruns reuse the exact raw snapshot and do not append duplicates.
        raw_file = fetched.metadata.get("raw_file")
        if not self.sample_mode and raw_file:
            path = self.raw_dir / Path(raw_file).name
            if not path.exists():
                raise RuntimeError(f"Cached raw reference is missing: {path}")
            actual_hash = sha256_file(path)
            if actual_hash != fetched.metadata.get("raw_sha256"):
                raise RuntimeError(f"Raw hash mismatch for {path}")
            self.reused_count += 1
            LOGGER.info("RAW REUSE   %s", path.name)
            return RawRecord(path, actual_hash, int(fetched.metadata["raw_rows"]), True)

        path = self._unique_path(prefix, extension)
        digest = sha256_bytes(content)
        with path.open("xb") as handle:  # Exclusive creation: raw is never overwritten.
            handle.write(content)
        record = RawRecord(path, digest, rows, False)
        self._append_manifest(record, fetched.url, fetched.retrieved_at_utc, notes)
        self.saved_count += 1
        if not self.sample_mode:
            self.cache.remember_raw(fetched.url, path.name, digest, rows)
        LOGGER.info("RAW SAVE    %s sha256=%s rows=%d", path.name, digest, rows)
        return record

    def verify_manifest(self) -> dict[str, Any]:
        result: dict[str, Any] = {"total": 0, "matched": 0, "missing": [], "mismatched": []}
        if self.manifest_path.stat().st_size == 0:
            return result
        with self.manifest_path.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                result["total"] += 1
                path = self.raw_dir / Path(row["file"]).name
                if not path.exists():
                    result["missing"].append(row["file"])
                elif sha256_file(path) != row["sha256"]:
                    result["mismatched"].append(row["file"])
                else:
                    result["matched"] += 1
        return result


def noaa_content(content: bytes, sample_size: int) -> tuple[bytes, int]:
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "DATE" not in reader.fieldnames:
        raise ValueError("NOAA response has no DATE column")
    if not sample_size:
        return content, sum(1 for _ in reader)

    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=reader.fieldnames, lineterminator="\n")
    writer.writeheader()
    count = 0
    for row in reader:
        if PERIOD_START <= row["DATE"] <= PERIOD_END:
            writer.writerow(row)
            count += 1
            if count == sample_size:
                break
    return output.getvalue().encode("utf-8"), count


def parse_openmeteo(content: bytes) -> tuple[dict[str, Any], int]:
    payload = json.loads(content)
    if payload.get("error"):
        raise ValueError(f"Open-Meteo error: {payload.get('reason', 'unknown')}")
    daily = payload.get("daily", {})
    variables = ["time", *CONFIG["open_meteo"]["daily_variables"]]
    if any(variable not in daily for variable in variables):
        raise ValueError("Open-Meteo response is missing requested daily arrays")
    rows = len(daily["time"])
    if any(len(daily[variable]) != rows for variable in variables):
        raise ValueError("Open-Meteo daily arrays have different lengths")
    if payload.get("timezone") != "GMT" or payload.get("utc_offset_seconds") != 0:
        raise ValueError("Open-Meteo response is not explicitly GMT/UTC")
    return payload, rows


def validate_openmeteo_period(payload: dict[str, Any], rows: int) -> None:
    expected_rows = (date.fromisoformat(PERIOD_END) - date.fromisoformat(PERIOD_START)).days + 1
    times = payload["daily"]["time"]
    if rows != expected_rows or not times or times[0] != PERIOD_START or times[-1] != PERIOD_END:
        raise ValueError(f"Open-Meteo period mismatch: expected {expected_rows} daily records")


def openmeteo_sample(content: bytes, sample_size: int) -> tuple[bytes, int]:
    payload, rows = parse_openmeteo(content)
    if not sample_size:
        return content, rows
    for key, values in payload["daily"].items():
        if isinstance(values, list):
            payload["daily"][key] = values[:sample_size]
    sampled = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    return sampled, len(payload["daily"]["time"])


def detect_climate_tables(content: bytes) -> int:
    """Detect tables only; do not extract climate values."""
    soup = BeautifulSoup(content, "html.parser")
    count = 0
    for table in soup.find_all("table"):
        text = " ".join(table.stripped_strings).lower()
        caption = table.find("caption")
        caption_text = " ".join(caption.stripped_strings).lower() if caption else ""
        month_headers = all(month in text for month in ("jan", "feb", "dec"))
        climate_metrics = "average high" in text and ("average low" in text or "daily mean" in text)
        if "climate data" in caption_text or "climate data for" in text or (month_headers and climate_metrics):
            count += 1
    return count


def empty_summary(city: dict[str, Any]) -> dict[str, Any]:
    row = {field: "" for field in SUMMARY_FIELDS}
    row.update({
        "city": city["name"],
        "noaa_station_id": city["noaa_station_id"] or "",
        "wikipedia_url": city["wikipedia_url"],
    })
    if not city["noaa_station_id"]:
        row["noaa_status"] = "not_applicable_open_meteo_only"
    return row


def write_summary(output_root: Path, rows: list[dict[str, Any]]) -> Path:
    path = output_root / CONFIG["paths"]["ingestion_summary_file"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def print_summary(rows: list[dict[str, Any]]) -> None:
    print("\nPER-CITY INGESTION SUMMARY")
    print(f"{'City':<15} {'NOAA rows':>10} {'OM rows':>8} {'GMT':>5} {'Wiki climate tables':>20} {'Status':>10}")
    print("-" * 76)
    for row in rows:
        noaa_rows = row["noaa_raw_rows"] if row["noaa_status"] == "ok" else "—"
        om_rows = row["openmeteo_rows"] if row["openmeteo_status"] == "ok" else "—"
        timezone_value = row["openmeteo_timezone"] or "—"
        tables = row["wikipedia_climate_table_count"] if row["wikipedia_status"] == "ok" else "—"
        status = "ok" if all(row[key] in ("ok", "not_applicable_open_meteo_only")
                             for key in ("noaa_status", "openmeteo_status", "wikipedia_status")) else "ERROR"
        print(f"{row['city']:<15} {str(noaa_rows):>10} {str(om_rows):>8} "
              f"{timezone_value:>5} {str(tables):>20} {status:>10}")


def parse_args() -> argparse.Namespace:
    city_names = [city["name"] for city in CONFIG["cities"]]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Fail rather than make any network request")
    parser.add_argument("--sample-size", type=int, default=0,
                        help="Write at most N NOAA/Open-Meteo records per city to a temporary output tree")
    parser.add_argument("--sample-dir", type=Path, help="Sample output directory; default: a new /tmp/opencode directory")
    parser.add_argument("--no-cache", action="store_true",
                        help="Sample mode only: fetch online without reading or modifying the project cache")
    parser.add_argument("--cities", nargs="+", choices=city_names, default=city_names,
                        help="Optional subset of approved city names")
    args = parser.parse_args()
    if args.sample_size < 0 or (args.sample_dir and not args.sample_size):
        parser.error("--sample-dir requires a positive --sample-size")
    if args.no_cache and (not args.sample_size or args.offline):
        parser.error("--no-cache requires positive --sample-size and cannot be combined with --offline")
    return args


def main() -> int:
    args = parse_args()
    sample_mode = args.sample_size > 0
    if sample_mode:
        if args.sample_dir:
            output_root = args.sample_dir.resolve()
            output_root.mkdir(parents=True, exist_ok=True)
        else:
            Path("/tmp/opencode").mkdir(parents=True, exist_ok=True)
            output_root = Path(tempfile.mkdtemp(prefix="egypt_climate_sample_", dir="/tmp/opencode"))
    else:
        output_root = PROJECT_ROOT
    configure_logging(output_root)
    LOGGER.info("Starting ingestion; output=%s; period=%s to %s; sample_size=%d; offline=%s",
                output_root, PERIOD_START, PERIOD_END, args.sample_size, args.offline)

    cache = ResponseCache(CACHE_DIR)
    archive = RawArchive(output_root, cache, sample_mode)
    noaa_client = HTTPClient("NOAA", CONFIG["noaa"]["request"], cache, args.offline, no_cache=args.no_cache)
    meteo_client = HTTPClient("Open-Meteo", CONFIG["open_meteo"]["request"], cache, args.offline, no_cache=args.no_cache)
    wiki_client = HTTPClient("Wikipedia", CONFIG["wikipedia"]["request"], cache, args.offline,
                             CONFIG["wikipedia"]["request"]["rate_limit_seconds"], no_cache=args.no_cache)
    clients = [noaa_client, meteo_client, wiki_client]
    selected_cities = [city for city in CONFIG["cities"] if city["name"] in args.cities]
    summaries: list[dict[str, Any]] = []
    failures: list[str] = []

    robots_parser: RobotFileParser | None = None
    if any(city["wikipedia_url"] for city in selected_cities):
        robots_url = f"{CONFIG['wikipedia']['base_url']}/robots.txt"
        try:
            fetched = wiki_client.get(robots_url)
            robots_text = fetched.content.decode("utf-8", errors="replace")
            archive.save(fetched, "wikipedia_robots", "txt", fetched.content,
                         len(fetched.content.splitlines()), "Wikipedia robots.txt used for permission checks")
            robots_parser = RobotFileParser()
            robots_parser.set_url(robots_url)
            robots_parser.parse(robots_text.splitlines())
            crawl_delay = robots_parser.crawl_delay(CONFIG["wikipedia"]["request"]["user_agent"])
            if crawl_delay:
                wiki_client.min_interval_seconds = max(wiki_client.min_interval_seconds, crawl_delay)
            LOGGER.info("Wikipedia robots.txt loaded; minimum live-request interval=%.1fs",
                        wiki_client.min_interval_seconds)
        except Exception as exc:
            failures.append(f"Wikipedia robots.txt: {exc}")
            LOGGER.error("Wikipedia robots.txt failed: %s", exc)

    for city in selected_cities:
        name = city["name"]
        slug = slugify(name)
        summary = empty_summary(city)

        station_id = city["noaa_station_id"]
        if station_id:
            url = CONFIG["noaa"]["station_data_url_template"].format(station_id=station_id)
            try:
                fetched = noaa_client.get(url)
                content, rows = noaa_content(fetched.content, args.sample_size)
                record = archive.save(fetched, f"noaa_{station_id}", "csv", content, rows,
                                      f"NOAA GHCN-Daily station {station_id}; city={name}; full source snapshot")
                summary.update({"noaa_status": "ok", "noaa_raw_file": record.path.name,
                                "noaa_raw_rows": rows})
            except Exception as exc:
                summary["noaa_status"] = f"error: {exc}"
                failures.append(f"{name} NOAA: {exc}")
                LOGGER.error("%s NOAA ingestion failed: %s", name, exc)

        params = {
            "latitude": city["latitude"],
            "longitude": city["longitude"],
            "start_date": PERIOD_START,
            "end_date": PERIOD_END,
            "daily": ",".join(CONFIG["open_meteo"]["daily_variables"]),
            "timezone": CONFIG["open_meteo"]["timezone"],
        }
        url = requests.Request("GET", CONFIG["open_meteo"]["base_url"], params=params).prepare().url
        try:
            fetched = meteo_client.get(url)
            full_payload, full_rows = parse_openmeteo(fetched.content)
            validate_openmeteo_period(full_payload, full_rows)
            content, rows = openmeteo_sample(fetched.content, args.sample_size)
            record = archive.save(fetched, f"openmeteo_{slug}_{PERIOD_START}_{PERIOD_END}", "json",
                                  content, rows, f"Open-Meteo daily tmax/tmin/rain_sum; city={name}; timezone=GMT")
            saved_payload, _ = parse_openmeteo(content)
            summary.update({
                "openmeteo_status": "ok", "openmeteo_raw_file": record.path.name,
                "openmeteo_rows": rows, "openmeteo_start": saved_payload["daily"]["time"][0],
                "openmeteo_end": saved_payload["daily"]["time"][-1],
                "openmeteo_timezone": saved_payload["timezone"],
            })
        except Exception as exc:
            summary["openmeteo_status"] = f"error: {exc}"
            failures.append(f"{name} Open-Meteo: {exc}")
            LOGGER.error("%s Open-Meteo ingestion failed: %s", name, exc)

        wiki_url = city["wikipedia_url"]
        try:
            if robots_parser is None:
                raise RuntimeError("robots.txt unavailable; page not fetched")
            if not robots_parser.can_fetch(CONFIG["wikipedia"]["request"]["user_agent"], wiki_url):
                summary["wikipedia_status"] = "skipped_robots_txt"
                failures.append(f"{name} Wikipedia: disallowed by robots.txt")
                LOGGER.warning("%s Wikipedia page is disallowed by robots.txt", name)
            else:
                fetched = wiki_client.get(wiki_url)
                lines = len(fetched.content.splitlines())
                record = archive.save(fetched, f"wikipedia_{slug}", "html", fetched.content, lines,
                                      f"Wikipedia page snapshot; city={name}; climate values not parsed")
                table_count = detect_climate_tables(fetched.content)
                summary.update({
                    "wikipedia_status": "ok", "wikipedia_final_url": fetched.final_url,
                    "wikipedia_raw_file": record.path.name, "wikipedia_html_lines": lines,
                    "wikipedia_climate_table": "yes" if table_count else "no",
                    "wikipedia_climate_table_count": table_count,
                })
                LOGGER.info("%s Wikipedia climate table present=%s count=%d",
                            name, bool(table_count), table_count)
        except Exception as exc:
            summary["wikipedia_status"] = f"error: {exc}"
            failures.append(f"{name} Wikipedia: {exc}")
            LOGGER.error("%s Wikipedia ingestion failed: %s", name, exc)

        summaries.append(summary)

    summary_path = write_summary(output_root, summaries)
    verification = archive.verify_manifest()
    network_requests = sum(client.network_requests for client in clients)
    cache_hits = sum(client.cache_hits for client in clients)
    stats = (f"network_requests={network_requests} cache_hits={cache_hits} "
             f"raw_saved={archive.saved_count} raw_reused={archive.reused_count} "
             f"manifest_hashes={verification['matched']}/{verification['total']} "
             f"missing={len(verification['missing'])} mismatched={len(verification['mismatched'])}")
    LOGGER.info("INGESTION RUN STATS %s", stats)
    LOGGER.info("Summary written to %s", summary_path)
    print_summary(summaries)
    print(f"\n{stats}")
    print(f"Summary: {summary_path}")

    if verification["missing"] or verification["mismatched"]:
        failures.append("Manifest hash verification failed")
    if failures:
        LOGGER.error("Ingestion completed with %d failure(s)", len(failures))
        for failure in failures:
            print(f"ERROR: {failure}", file=sys.stderr)
        return 1
    LOGGER.info("Ingestion completed successfully")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
