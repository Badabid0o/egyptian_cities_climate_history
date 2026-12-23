# Schedule and Retry Plan

The scheduled job runs the offline pipeline from the frozen raw snapshot. It does **not** download data, edit `data/raw/`, or add manifest entries. A data refresh is a separate, deliberate operation that creates new dated raw files and a new manifest.

Assumptions:

- Project root: `/opt/team_11_egyptian_cities_climate_history` (replace with the deployment path).
- Virtual environment: `.venv` in the project root.
- All schedule times are UTC. The pipeline itself writes UTC timestamps.
- The job runs weekly, on Monday at 02:00 UTC, as a regression check. The pipeline is deterministic for a fixed raw snapshot.

## Cron plan (Linux/macOS)

Create `/etc/cron.d/egypt-climate-pipeline`:

```cron
SHELL=/bin/bash
CRON_TZ=UTC
0 2 * * 1 climuser cd /opt/team_11_egyptian_cities_climate_history && .venv/bin/python -m src.pipeline >> logs/scheduler.log 2>&1
```

`CRON_TZ=UTC` keeps the trigger in UTC. The per-user equivalent (`crontab -e`) omits the `climuser` field:

```cron
CRON_TZ=UTC
0 2 * * 1 cd /opt/team_11_egyptian_cities_climate_history && .venv/bin/python -m src.pipeline >> logs/scheduler.log 2>&1
```

Before enabling the job, run it once by hand and confirm the last line of `logs/pipeline.log` is `PIPELINE PASS` and that `data/raw/MANIFEST.csv` is unchanged.

## Windows Task Scheduler plan

Task Scheduler triggers use local time. The example below runs at 04:00 Africa/Cairo, which is 02:00 UTC during standard time. Egypt observes daylight saving time, so a fixed local trigger shifts by one hour relative to UTC for part of the year; either adjust the trigger twice a year or run the cron entry under WSL.

Create `run_pipeline.bat` in the project root:

```bat
@echo off
setlocal
cd /d C:\climate\team_11_egyptian_cities_climate_history
.venv\Scripts\python.exe -m src.pipeline >> logs\scheduler.log 2>&1
exit /b %ERRORLEVEL%
```

Register a weekly task:

```bat
schtasks /Create /TN "EgyptClimatePipeline" /TR "C:\climate\team_11_egyptian_cities_climate_history\run_pipeline.bat" /SC WEEKLY /D MON /ST 04:00 /F
```

The equivalent Task Scheduler XML uses a weekly calendar trigger:

```xml
<Trigger>
  <CalendarTrigger>
    <StartBoundary>2026-12-14T04:00:00</StartBoundary>
    <Enabled>true</Enabled>
    <ScheduleByWeek>
      <DaysOfWeek><Monday /></DaysOfWeek>
      <WeeksInterval>1</WeeksInterval>
    </ScheduleByWeek>
  </CalendarTrigger>
</Trigger>
```

Do not enable Task Scheduler's generic "restart on failure" for this job: it would also retry deterministic failures such as a hash mismatch. Use the exit-code-aware wrapper below.

## Retry plan

The pipeline's exit codes distinguish deterministic integrity failures from retryable execution failures:

| Exit code | Meaning | Retry? | Action |
|---:|---|---|---|
| 0 | All stages passed | No | Record success; archive the log line. |
| 2 | Manifest missing, malformed, or hash mismatch | **No** | Stop. Restore the raw file from version control/backup; if the source changed, create a new dated snapshot and update the manifest deliberately. Never edit a raw file in place. |
| 3 | Raw tree or manifest changed during the run | **No** | Stop. Find the writer (a stage or a person) and restore the raw snapshot before rerunning. |
| 4 | A processing stage failed | Yes | Retry up to 3 attempts with 15/30/60-minute backoff. If it persists, inspect the stage log and fix the code/config. |
| 5 | Data dictionary or final-output check failed | **No** | Fix the dictionary or the stage that produced the columns; rerun after the fix. |

A portable retry wrapper:

```bash
#!/usr/bin/env bash
set -u
cd /opt/team_11_egyptian_cities_climate_history
for attempt in 1 2 3; do
  .venv/bin/python -m src.pipeline
  status=$?
  if [ "$status" -eq 0 ]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) PIPELINE PASS attempt=$attempt"
    exit 0
  fi
  # Integrity and schema failures are deterministic: do not retry.
  if [ "$status" -eq 2 ] || [ "$status" -eq 3 ] || [ "$status" -eq 5 ]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) PIPELINE STOP exit=$status attempt=$attempt" >&2
    exit "$status"
  fi
  delay=$((attempt * 900))
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) PIPELINE RETRY exit=$status attempt=$attempt delay=${delay}s" >&2
  sleep "$delay"
done
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) PIPELINE FAILED after 3 attempts" >&2
exit 1
```

For Windows, the same policy can be implemented in the batch file:

```bat
@echo off
setlocal
cd /d C:\climate\team_11_egyptian_cities_climate_history
set ATTEMPT=1
:run
.venv\Scripts\python.exe -m src.pipeline
set CODE=%ERRORLEVEL%
if %CODE%==0 exit /b 0
if %CODE%==2 exit /b %CODE%
if %CODE%==3 exit /b %CODE%
if %CODE%==5 exit /b %CODE%
if %ATTEMPT% GEQ 3 exit /b %CODE%
timeout /t 900 /nobreak >nul
set /a ATTEMPT+=1
goto run
```

## Monitoring, logs and data refresh

- **Success check:** search the tail of `logs/pipeline.log` for `PIPELINE PASS`; the parent also prints `FINAL <dataset>: rows=<n> columns=<n>` for each final CSV.
- **Failure alert:** send the exit code, the last 50 lines of `logs/pipeline.log`, and the failing stage name to the team's agreed channel. A hash mismatch is an integrity incident, not a transient error.
- **Log retention:** rotate `logs/pipeline.log` and `logs/scheduler.log` weekly and keep at least eight weeks. The pipeline appends to `logs/pipeline.log`; scheduled stdout/stderr goes to `logs/scheduler.log`.
- **Disk and environment checks:** confirm free space, the virtual environment, and the pinned `requirements.txt` before the run. Do not upgrade dependencies in the scheduled job.
- **Data refresh (manual, quarterly or when a source changes):** run the discovery/ingestion step with network access, save new dated raw files, record `source_url`, `retrieved_at_utc`, `sha256` and `rows`, verify the new manifest, then run `python -m src.pipeline`. If a source is dead, switch to an equivalent source and document it in `reports/source_evaluation.md`; do not silently repair or overwrite old raw files.
- **Defense rerun:** use the same command (`python -m src.pipeline`) from a fresh clone and fresh virtual environment. The final row counts and columns must match the README.
