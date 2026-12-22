# breakout-radar

breakout-radar logs India's App Store top charts every day so that fast-rising consumer apps can be spotted before they are obvious. This repository holds the first stage, a logger that builds the history every later signal depends on. Chart velocity needs history, and history cannot be collected after the fact, so the logger comes first.

## What it logs

Each run saves three things under `data/`.

- The India Top Free and Top Paid charts are saved byte for byte as Apple served them, in `data/raw/<date>/`.
- A slim set of public facts for every charted app, such as rating counts, current version and supported languages, is saved from Apple's documented Lookup API.
- Two tidy tables, `data/charts.csv` and `data/app_metrics.csv`, are rebuilt from the raw files on every run.

Dates are India dates (IST). Each day also gets an `in-manifest.json` file that records the source URL, capture time and app count for every chart.

## Set it up

1. Create a new public repository on your personal GitHub account and push these files to it.
2. Open the Actions tab and enable workflows if GitHub asks.
3. Select "Log App Store charts", then "Run workflow", to take today's snapshot straight away.
4. Open the finished run and read its summary, which shows each chart's status, the app count and how many apps have Lookup facts.
5. Leave it running. The workflow now runs at 07:47 and 19:47 IST on its own.

If the commit step fails with a permissions error, open Settings, then Actions, then General, and set Workflow permissions to "Read and write permissions".

## Data dictionary

`data/charts.csv` has one row per app, per chart, per day. The `date_ist`, `country`, `chart` and `rank` columns locate each row, where rank 1 is the top of the chart. The `app_id`, `name`, `developer`, `release_date` and `url` columns describe the app as the chart listed it. The `feed_genres` column holds the genres the feed lists, which Apple often leaves empty, so `primary_genre` in the metrics table is the reliable genre. The `feed_timestamp_utc` column is the time Apple stamps on the response, which matches the time it was served rather than the last chart change, and `captured_at_utc` is when the logger saved it.

`data/app_metrics.csv` has one row per charted app, per day, whenever Apple returned facts for it. The `rating_count` and `avg_rating` columns cover all versions, while `rating_count_current_version` and `avg_rating_current_version` cover the latest release only. The `version` and `current_version_release_date` columns show how often an app ships. The `languages` column lists the app's supported languages as two-letter codes separated by `|`. The remaining columns, such as `developer_id`, `primary_genre`, `price` and `content_rating`, come straight from Apple's Lookup API.

Both tables share the key `date_ist`, `country` and `app_id`. They write dates as YYYY-MM-DD, timestamps as ISO 8601 UTC and App Store links without tracking parameters, so the two tables join cleanly. The run summary reports how many of the day's charted apps have facts, which makes any gap between the tables visible.

## Design choices

- **Official sources only.** Charts come from Apple's public marketing-tools feed and app facts come from Apple's documented Lookup API. The logger does not scrape web pages, log in anywhere or call unofficial endpoints.
- **Robots rules are honoured.** Before using a host, the logger reads its robots.txt and applies RFC 9309, including the `*` and `$` patterns. Python's built-in parser ignores those patterns on Python 3.11 and 3.12 and ranks competing wildcard rules differently on newer releases, so the logger carries one consistent matcher. If a robots file cannot be read, the logger stays off that host for the run, as the RFC requires.
- **Raw first, tables second.** Raw chart files are never edited, and the CSV tables are always rebuilt from them. A parsing fix or a schema change therefore applies to the whole history with `--rebuild-only`.
- **Facts, not creative text.** The repository stores ranks, counts and metadata only. App descriptions, release notes and screenshots belong to their developers, so they are not republished here.
- **No lost days.** Snapshots are idempotent per chart and per IST date. The evening run only fills what the morning run missed, and apps Apple cannot find are settled for the day, so a second run makes no requests and commits nothing when the first one finished cleanly.
- **A bad entry never costs a day.** A feed with a few unusable entries is kept and those entries are skipped, while the remaining ranks still follow Apple's positions. A feed where more than 10 percent of entries are unusable is treated as broken.
- **Polite by default.** Lookup calls are batched 50 apps at a time with a 4-second pause, which stays well inside Apple's guidance of roughly 20 calls per minute.
- **Failures are loud.** A missing chart fails the workflow run, so GitHub sends an email. Enrichment problems only raise warnings, because the chart snapshot is the asset that cannot be recovered later.
- **Zero runtime dependencies.** The logger uses only the Python standard library. Development tools are pinned to exact versions, actions are pinned to full commit SHAs, and Dependabot waits two weeks before proposing a routine version update.

## How it was verified

- **Against Apple's real responses.** The tests include Apple's live UK chart feed and the live iTunes robots file, both recorded on 22 December 2026. They confirm that the logger reads the real schema and that Apple's robots rules allow the exact Lookup call the logger makes. `tests/fixtures/recorded/PROVENANCE.md` records the sources.
- **In a controlled environment.** `make simulate` replays the scheduled workflow by running its own shell steps, unchanged, in a scrubbed environment against local servers that answer like Apple. It covers a first run, an evening catch-up, a forced rerun, a failing primary host, a Lookup closed by robots rules, a morning outage and the evening recovery, then checks the data quality of the result. CI runs it on every push.
- **With strict checks.** The source and tests pass mypy in strict mode, the unit suite covers every line and branch on Python 3.11 to 3.14, and CI fails if coverage drops below 95 percent.

## Known limits

- The build environment could not reach Apple's India feed, so the recorded contract fixture is the UK feed, which shares its schema. The first scheduled run is the first live test of the India storefront.
- The Lookup fields were checked against published client code for the API rather than a recorded live response.
- The charts cover iOS only. Most Indian smartphones run Android, so these charts over-represent urban and higher-income users. They are an early signal for that segment rather than a view of the whole market.
- Apple caps each chart at 100 apps, so climbers below the top 100 stay invisible until they break in.
- Top Grossing, the cleanest revenue signal, is not offered by Apple's modern feed. Monetization will have to be inferred later from listings and reviews.
- Rating counts are for the India storefront and move with a lag. They work as a trend signal, not as a download count.
- GitHub can start scheduled runs late, and it can pause scheduled workflows in a public repository after 60 days without activity. The daily data commits should keep the repository active, but the Actions tab is the place to check if snapshots stop.
- Raw files measured about 270 KB a day in the controlled run, or roughly 100 MB a year, which Git handles comfortably.

## Project structure

The package uses the src layout, so tests always run against the package itself rather than stray files in the working directory. Each module has one job.

- `src/breakout_radar/cli.py` parses the command line and turns it into validated settings.
- `src/breakout_radar/config.py` defines the frozen `Settings` object and every default in one place.
- `src/breakout_radar/pipeline.py` runs one snapshot from start to finish and returns a typed report.
- `src/breakout_radar/sources/` wraps the external endpoints, with one module for Apple's chart feed and one for the Lookup API.
- `src/breakout_radar/enrichment.py` adds Lookup facts for the day and fetches only what is still unsettled.
- `src/breakout_radar/robots.py` applies RFC 9309 robots rules.
- `src/breakout_radar/http_client.py` handles retries, timeouts and size limits behind a small protocol that tests can replace with a fake.
- `src/breakout_radar/storage.py` owns every file path and writes files atomically.
- `src/breakout_radar/tables.py` rebuilds the CSV tables from the raw files and aligns their formats.
- `src/breakout_radar/github_actions.py` writes log annotations, the run summary and step outputs.
- `src/breakout_radar/models.py`, `errors.py` and `timeutils.py` hold the shared result types, the exception hierarchy and the IST date helpers.
- `tests/` mirrors the package with one test module per source module. Shared fakes live in `tests/support.py`, Apple-shaped servers live in `tests/fake_apple.py`, and the workflow replay lives in `tests/simulate_workflow.py`.
- `tests/fixtures/recorded/` holds Apple's real responses, and the other fixtures follow the same schema.
- `scripts/commit_data.sh` commits each snapshot, which keeps the workflow file short and lets the script be checked on its own.
- `.github/workflows/` holds the scheduled logger and the CI pipeline, and `.github/dependabot.yml` keeps the pinned versions current.

## Development

The logger needs Python 3.11 or newer and nothing else. The development tools are listed in `requirements-dev.txt`.

```
make install-dev   # install the pinned development tools
make check         # lint, type-check, test with coverage and replay the workflow, as CI does
make simulate      # replay the scheduled workflow in a controlled environment
make run           # take today's snapshot locally
make help          # list every command
```

Without make, prefix commands with `PYTHONPATH=src`, for example `PYTHONPATH=src python3 -m breakout_radar --rebuild-only`. Installing the package with `pip install -e .` also provides a `breakout-radar` command. `CHANGELOG.md` lists what changed in each version.

## Next stages

The next stages will flag fast climbers and new entrants, score each candidate against a fixed rubric, filter by stage and fit, and send a weekly digest. Each of them needs a few days of history, which this logger starts collecting from its first run.
