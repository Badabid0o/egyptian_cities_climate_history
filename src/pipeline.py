"""
One-command offline pipeline for the Egyptian Cities Climate History project.

Run from the project root:
    python -m src.pipeline

The pipeline verifies every raw-file manifest hash, runs all offline processing
stages, verifies raw immutability again, and checks the final data dictionary.
It never downloads files or adds manifest entries.
"""
from __future__ import annotations

import csv
import hashlib
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
with (PROJECT_ROOT / "config.yaml").open(encoding="utf-8") as handle:
    CONFIG = yaml.safe_load(handle)
RAW_DIR = PROJECT_ROOT / CONFIG["paths"]["raw_dir"]
MANIFEST_PATH = PROJECT_ROOT / CONFIG["paths"]["manifest_file"]
FINAL_DIR = PROJECT_ROOT / CONFIG["paths"]["final_dir"]
LOGS_DIR = PROJECT_ROOT / CONFIG["paths"]["logs_dir"]
DICTIONARY_PATH = FINAL_DIR / "data_dictionary.csv"
STAGES = [
    ("cleaning", "src.cleaning"),
    ("scraping", "src.scraping"),
    ("transformation", "src.transformation"),
    ("integration", "src.integration"),
    ("validation", "src.validation"),
    ("visualization", "src.visualization"),
]
LOGGER = logging.getLogger("pipeline")


class PipelineFailure(RuntimeError):
    def __init__(self, message: str, exit_code: int):
        super().__init__(message)
        self.exit_code = exit_code


@dataclass
class ManifestVerification:
    entries: int
    unique_files: int
    verified_entries: int
    mismatches: list[tuple[str, str, str]]


@dataclass
class RawSnapshot:
    manifest_sha256: str
    manifest_entries: int
    relative_files: tuple[str, ...]


def configure_logging() -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s UTC - %(levelname)s - %(message)s")
    formatter.converter = time.gmtime
    logging.basicConfig(level=logging.INFO, handlers=[
        logging.FileHandler(LOGS_DIR / "pipeline.log"),
        logging.StreamHandler(sys.stdout),
    ], force=True)
    for handler in logging.getLogger().handlers:
        handler.setFormatter(formatter)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_manifest(manifest_path: Path = MANIFEST_PATH,
                    raw_dir: Path = RAW_DIR) -> ManifestVerification:
    """Hash every manifest entry and collect all mismatches, missing files, and bad paths."""
    with manifest_path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or not {"file", "sha256"}.issubset(reader.fieldnames):
            raise PipelineFailure("MANIFEST.csv must contain file and sha256 columns", 2)
        rows = list(reader)
    if not rows:
        raise PipelineFailure("MANIFEST.csv contains no entries", 2)

    hash_cache: dict[str, str] = {}
    mismatches: list[tuple[str, str, str]] = []
    resolved_raw = raw_dir.resolve()
    for row in rows:
        filename = row["file"]
        expected = row["sha256"].strip().lower()
        path = (raw_dir / filename).resolve()
        if raw_dir.resolve() not in path.parents:
            mismatches.append((filename, expected, "unsafe path outside data/raw"))
            continue
        if not path.is_file():
            mismatches.append((filename, expected, "MISSING"))
            continue
        key = str(path)
        if key not in hash_cache:
            hash_cache[key] = sha256_file(path)
        actual = hash_cache[key]
        if actual != expected:
            mismatches.append((filename, expected, actual))
    return ManifestVerification(len(rows), len(hash_cache), len(rows) - len(mismatches), mismatches)


def capture_raw_snapshot() -> RawSnapshot:
    # Only data/raw/cache is excluded; it is a gitignored network cache, not snapshot data.
    cache_dir = RAW_DIR / "cache"
    relative_files = sorted(str(path.relative_to(RAW_DIR)) for path in RAW_DIR.rglob("*")
                            if path.is_file() and not path.is_relative_to(cache_dir))
    with MANIFEST_PATH.open("rb") as handle:
        manifest_sha = hashlib.sha256(handle.read()).hexdigest()
    with MANIFEST_PATH.open("r", encoding="utf-8") as handle:
        manifest_entries = sum(1 for _ in handle) - 1
    return RawSnapshot(manifest_sha, manifest_entries, tuple(relative_files))


def ensure_raw_unchanged(before: RawSnapshot) -> None:
    after = capture_raw_snapshot()
    if after.manifest_sha256 != before.manifest_sha256:
        raise PipelineFailure("MANIFEST.csv changed during the offline pipeline", 3)
    if after.manifest_entries != before.manifest_entries:
        raise PipelineFailure("Manifest entry count changed during the offline pipeline", 3)
    added = sorted(set(after.relative_files) - set(before.relative_files))
    removed = sorted(set(before.relative_files) - set(after.relative_files))
    if added or removed:
        raise PipelineFailure(
            f"Raw tree changed during the offline pipeline; added={added[:5]}, removed={removed[:5]}",
            3,
        )


def verify_data_dictionary(dictionary_path: Path = DICTIONARY_PATH,
                           final_dir: Path = FINAL_DIR) -> None:
    """Require exactly one dictionary row for every final-dataset column."""
    if not dictionary_path.is_file():
        raise PipelineFailure(f"Missing data dictionary: {dictionary_path}", 5)
    dictionary = pd.read_csv(dictionary_path)
    required = {"dataset", "column"}
    if not required.issubset(dictionary.columns):
        raise PipelineFailure("data_dictionary.csv must contain dataset and column", 5)
    actual = {}
    for path in sorted(final_dir.glob("*.csv")):
        if path.name == dictionary_path.name:
            continue
        actual[path.name] = list(pd.read_csv(path, nrows=0).columns)
    documented = {dataset: set(group["column"].astype(str))
                  for dataset, group in dictionary.groupby("dataset")}
    problems = []
    for dataset, columns in actual.items():
        expected = set(columns)
        observed = documented.get(dataset, set())
        missing = sorted(expected - observed)
        extra = sorted(observed - expected)
        if missing or extra:
            problems.append(f"{dataset}: missing={missing}, extra={extra}")
    unexpected = sorted(set(documented) - set(actual))
    if unexpected:
        problems.append(f"dictionary names unknown datasets: {unexpected}")
    if problems:
        raise PipelineFailure("Data dictionary coverage failed: " + "; ".join(problems), 5)


def run_stage(name: str, module: str, raw_before: RawSnapshot) -> None:
    LOGGER.info("STAGE START %s", name)
    environment = os.environ.copy()
    environment["PYTHONUNBUFFERED"] = "1"
    environment["TZ"] = "UTC"
    command = [sys.executable, "-m", module]
    completed = subprocess.run(command, cwd=PROJECT_ROOT, env=environment, check=False)
    ensure_raw_unchanged(raw_before)
    if completed.returncode != 0:
        raise PipelineFailure(
            f"Stage '{name}' failed with exit code {completed.returncode}; later stages were not run",
            4,
        )
    LOGGER.info("STAGE PASS %s", name)


def build_run_summary() -> dict[str, object]:
    summary: dict[str, object] = {}
    for path in sorted(FINAL_DIR.glob("*.csv")):
        if path.name == "data_dictionary.csv":
            continue
        frame = pd.read_csv(path, nrows=0)
        rows = len(pd.read_csv(path, usecols=[frame.columns[0]]))
        summary[path.name] = {"rows": rows, "columns": len(frame.columns),
                              "column_names": list(frame.columns)}
    return summary


def main() -> int:
    configure_logging()
    LOGGER.info("PIPELINE START offline=True project=%s", PROJECT_ROOT)
    raw_before = capture_raw_snapshot()
    verification = verify_manifest()
    if verification.mismatches:
        for filename, expected, actual in verification.mismatches[:10]:
            LOGGER.error("HASH MISMATCH file=%s expected=%s actual=%s", filename, expected, actual)
        raise PipelineFailure(
            f"Manifest verification failed for {len(verification.mismatches)} entry/entries; "
            "no processing stage was run",
            2,
        )
    LOGGER.info("Manifest verified: entries=%d files=%d mismatches=0",
                verification.entries, verification.unique_files)

    for name, module in STAGES:
        run_stage(name, module, raw_before)

    ensure_raw_unchanged(raw_before)
    verification_after = verify_manifest()
    if verification_after.mismatches:
        raise PipelineFailure("Manifest hashes failed verification after the pipeline", 2)
    verify_data_dictionary()
    LOGGER.info("Raw integrity preserved: manifest_entries=%d files=%d manifest_sha256=%s",
                raw_before.manifest_entries, len(raw_before.relative_files),
                raw_before.manifest_sha256)

    summary = build_run_summary()
    for dataset, details in summary.items():
        LOGGER.info("FINAL %s rows=%d columns=%d", dataset, details["rows"], details["columns"])
        print(f"FINAL {dataset}: rows={details['rows']} columns={details['columns']}")
    LOGGER.info("PIPELINE PASS stages=%d final_datasets=%d", len(STAGES), len(summary))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except PipelineFailure as error:
        LOGGER.error("PIPELINE FAILED: %s", error)
        print(f"PIPELINE FAILED: {error}", file=sys.stderr)
        raise SystemExit(error.exit_code)
