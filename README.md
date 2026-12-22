# breakout-radar

breakout-radar watches India's App Store top charts every day and turns them into a browsable radar of breakout consumer apps. It builds a daily history that cannot be collected after the fact, then publishes a report that names the apps worth a look and says why.

After the first run, start with the [latest radar reports](reports/README.md) and the [app registry](data/apps.csv), which GitHub shows as a searchable table.

## What it produces

Each run updates a small repository of its own, which GitHub renders as pages and tables, so it reads well on a phone with nothing to host.

- `reports/<date>.md` is the daily radar. It opens with a one-line headline and a shortlist of apps worth a look with the signals behind each pick. It then maps every Indian private company on the charts with its rank, age, ratings and signals, and lists new entrants, big climbers and fallers, returns, dropouts and the fastest rating growth.
- `reports/README.md` indexes every report, newest first, with each day's headline.
- `data/apps.csv` is the app registry, with one row for every app the radar has ever seen, its chart history, its latest facts and its signals.
- `data/charts.csv` and `data/app_metrics.csv` are the tidy tables behind the radar, keyed on `date_ist`, `country` and `app_id`.
- `data/raw/<date>/` holds the charts byte for byte as Apple served them, plus the public facts saved for each app and a manifest that records the source and capture time.

Add a `watchlist.csv` next to the data folder, with `app_id` and `label` columns, to track particular apps. Each report then gains a watchlist section that follows those apps on and off the charts, and the registry records their labels.

## Set it up

1. Create a new public repository on your personal GitHub account and push these files to it.
2. Open the Actions tab and enable workflows if GitHub asks.
3. Select "Log App Store charts", then "Run workflow", to take today's snapshot straight away.
4. Open the finished run and read its summary, which shows each chart's status, the radar headline and the top picks.
5. Leave it running. The workflow now runs at 07:47 and 19:47 IST on its own, and each run takes a few seconds.

If the commit step fails with a permissions error, open Settings, then Actions, then General, and set Workflow permissions to "Read and write permissions".

To run anything locally, start with `make doctor`. It creates a virtual environment on first use, then checks Python, the data folder and Apple's live endpoints in a few seconds, and prints a fix for anything that fails.

## Commands

- `breakout-radar run` takes today's snapshot, then rebuilds the tables and the radar. A bare `breakout-radar` call does the same, and `--force` re-fetches a day that is already saved.
- `breakout-radar rebuild` rebuilds the tables and the radar from saved data without touching the network, which applies any logic change to the whole history.
- `breakout-radar doctor` checks this machine and Apple's endpoints and writes no data.

Run them as `make run`, `make rebuild` and `make doctor`, or as `PYTHONPATH=src python3 -m breakout_radar <command>`.

## Reading the radar

Every signal is simple enough to state in one sentence, and the report shows which ones fired for each app. They were tuned on the first live India capture of 22 December 2026, and they point at apps worth a look, not at verdicts.

- **Indian private company** means the seller or developer name ends in Private Limited, Pvt Ltd or LLP, which marks a privately held Indian company. Listed companies, government bodies and foreign entities are left out on purpose.
- **Emerging** means the app is under two years old and has between 1,000 and 100,000 ratings. On the first live capture, this separated young startups from new apps launched by incumbents, which pass 100,000 ratings within months.
- **Very early** means the app is under two years old, is on Top Free and has fewer than 1,000 ratings. On the published capture, this caught Glatro, a six-month-old fashion app at 76 with 2 ratings. A launch campaign that buys installs looks the same, so it is a prompt to check rather than proof of traction. Top Paid is left out, because so few people buy apps that a handful of purchases can chart one, as an 8-rating utility at 27 showed.
- **Mentions AI** means the app's name or description uses terms such as AI, GPT, LLM, chatbot or generative. The description is read in memory and never stored, and only the matched terms are kept.
- **Available in Indian languages** counts the languages of India that the app supports.
- **New to the charts** means the app appears in the history for the first time.
- **Climbed** and **fell** compare each app's rank with the previous capture. A climb counts only when the rank at least halves and gains 5 places, such as 60 to 30, and a fall only when the rank at least doubles and loses 10 places. Ranks move a lot within hours: between two live captures 31 minutes apart on 22 December 2026, half of the Top Free chart moved 5 places or more. Plain cut-offs of 5 and 10 places flagged 13 percent of those apps as climbers and 20 percent as fallers, while the current rule flagged 5 percent and none.
- **Dropped off the charts** lists apps that left from the top 75. Every app that left between those two captures was ranked 82 or lower, so exits from the bottom quarter are routine churn.
- **Rating growth** compares rating counts with the previous capture. Apps with fewer than 50 ratings are left out, because small bases swing wildly.

An app is **worth a look** when it is an Indian private company with momentum, meaning it is new, it climbed or its ratings grew at least 5 percent. Emerging apps rank first, then very early apps, then new apps, then apps that mention AI, then those with more Indian languages, then the biggest climbs. On a first capture, movement cannot be measured, so only emerging and very early Indian private companies qualify. On the published capture of 22 December 2026, that shortlist was Supernova AI Spoken English, Story TV, Ownly and Glatro.

## Data dictionary

`data/charts.csv` has one row per app, per chart, per day. The `date_ist`, `country`, `chart` and `rank` columns locate each row, where rank 1 is the top. The `app_id`, `name`, `developer`, `release_date` and `url` columns describe the app as the chart listed it. The `feed_genres` column holds the genres the feed lists, which Apple leaves empty for the top 10 apps of every chart, so `primary_genre` in the metrics table is the reliable genre. The `feed_timestamp_utc` column is the time Apple stamps on the response, and `captured_at_utc` is when the logger saved it.

`data/app_metrics.csv` has one row per charted app, per day, whenever Apple returned facts for it. The `rating_count` and `avg_rating` columns cover all versions, while the `_current_version` columns cover the latest release only. The `version` and `current_version_release_date` columns show how often an app ships. The last three columns are derived from Apple's fields: `indian_private_company`, `indian_languages` and `ai_terms`.

`data/apps.csv` has one row per app ever charted. The `first_seen`, `last_seen` and `days_on_chart` columns trace its chart history, `best_rank` and `best_chart` record its peak, and `on_latest_chart`, `latest_rank` and `latest_chart` describe the newest capture. The signal columns repeat the radar's rules, and `watchlist_label` shows any label from the watchlist. On a day without data, such as an outage, the registry keeps describing the newest capture rather than claiming every app left the charts.

All tables write dates as YYYY-MM-DD and timestamps as ISO 8601 UTC, and they link apps without tracking parameters, so they join cleanly.

## Design choices

- **Official sources only.** Charts come from Apple's public marketing-tools feed and app facts come from Apple's documented Lookup API. The logger does not scrape web pages, log in anywhere or call unofficial endpoints.
- **Robots rules are honoured.** Before using a host, the logger reads its robots.txt and applies RFC 9309, including the `*` and `$` patterns. Python's built-in parser ignores those patterns on Python 3.11 and 3.12 and ranks competing wildcard rules differently on newer releases, so the logger carries one consistent matcher.
- **Raw first, everything else derived.** Raw files are never edited. The tables, reports and registry are rebuilt from them on every run, so a logic change flows through the whole history.
- **Facts, not creative text.** The repository stores ranks, counts and metadata only. App descriptions, release notes and screenshots belong to their developers, so they are never stored.
- **No lost days.** Snapshots are idempotent per chart and per IST date. The evening run only fills what the morning run missed, and a second run makes no requests when the first one finished cleanly.
- **Fast and polite.** A normal day needs two Lookup calls of 100 apps, which a token bucket sends at once while keeping the average under Apple's guidance of roughly 20 calls per minute. Transient errors retry after 2 and 6 seconds, and certificate errors fail at once, because retrying cannot fix them.
- **Failures are loud and specific.** A missing chart fails the workflow run, so GitHub sends an email, and every error names its real cause and a fix.
- **Zero runtime dependencies.** The logger uses only the Python standard library. Development tools are pinned, actions are pinned to full commit SHAs, and Dependabot waits two weeks before proposing a routine update.

## How it was verified

- **On live data.** The first scheduled run on 22 December 2026 saved India's Top Free chart with 100 apps, the Top Paid chart with 98 and facts for all 198 apps. A forced rerun 31 minutes later saved a second capture, which is the one published. Both captures are golden test fixtures, alongside Apple's live UK feed and the live iTunes robots file, so every change is checked against real responses. Because nothing real changes in 31 minutes, the pair also measures noise: a test requires the radar to report no falls, no dropouts and only 9 climbs across both charts between them. `tests/fixtures/recorded/PROVENANCE.md` records the sources.
- **In a controlled environment.** `make simulate` replays the scheduled workflow by running its own shell steps, unchanged, in a scrubbed environment against local servers that answer like Apple. It covers a first run, an evening catch-up, a forced rerun, a failing primary host, a Lookup closed by robots rules, a morning outage and the evening recovery, then checks the reports, the registry and the data quality. The whole replay takes about 3 seconds, and CI runs it on every push.
- **With strict checks.** The source and tests pass mypy in strict mode, the unit suite covers every line and branch on Python 3.11 to 3.14, and CI fails if coverage drops below 95 percent.

## Troubleshooting

- **"needs Python 3.11 or newer".** macOS ships an older Python. Run `make setup`, which uses uv if it is installed and otherwise looks for Python 3.11 or newer.
- **"externally-managed-environment".** Recent macOS and Linux Pythons refuse global installs. The make commands install into `.venv` instead, so use them rather than plain `pip install`.
- **"could not verify the TLS certificate".** A corporate network that re-signs HTTPS traffic blocks Python. Point `SSL_CERT_FILE` at your company's certificate bundle, or let GitHub Actions run the logger, which is unaffected.
- **A re-run fails at "Commit new data".** Versions before 0.5.1 re-ran old runs on their original commit, which collided with newer snapshots. Upgrade, or use Run workflow, which always starts from the newest data.
- **Windows.** The commands assume a Unix shell, so use WSL.

## Known limits

- The charts cover iOS only. Most Indian smartphones run Android, so these charts over-represent urban and higher-income users.
- The Indian private company rule misses Indian founders who sell through a foreign entity, such as Meesho Inc., and the AI rule counts words rather than substance.
- The emerging rule uses rating counts as a proxy for scale, so a young app from an incumbent with few ratings can still pass it.
- Apple's charts are noisy within the day. Top Paid reshuffles fastest, with 14 of its apps replaced within 31 minutes, and the feed can briefly leave out a large app: WhatsApp was missing from the first capture and at 26 in the second, 31 minutes later. A single day's move is a prompt to check, and moves that hold for several days are the stronger signal.
- Apple caps each chart at 100 apps and sometimes returns fewer, as with 98 Top Paid apps on 22 December 2026. Top Grossing is not offered by the modern feed, so monetization has to be inferred later.
- Rating counts are for the India storefront and move with a lag. They work as a trend signal, not as a download count.
- GitHub can pause scheduled workflows in a public repository after 60 days without activity. The daily commits should keep it active, but the Actions tab is the place to check if snapshots stop.
- Raw files took about 335 KB on the first live day, or roughly 120 MB a year, which Git handles comfortably.

## Project structure

The package uses the src layout, and each module has one job.

- `src/breakout_radar/cli.py` parses the `run`, `rebuild` and `doctor` commands into validated settings.
- `src/breakout_radar/config.py` defines the frozen `Settings` object and every default in one place.
- `src/breakout_radar/pipeline.py` runs one snapshot from start to finish and returns a typed report.
- `src/breakout_radar/sources/` wraps Apple's chart feed and Lookup API, one module each.
- `src/breakout_radar/enrichment.py` adds Lookup facts and fetches only what is still unsettled.
- `src/breakout_radar/robots.py` applies RFC 9309 robots rules.
- `src/breakout_radar/http_client.py` handles retries, timeouts, size limits, certificate errors and the rate limiter.
- `src/breakout_radar/storage.py` owns every file path and writes files atomically.
- `src/breakout_radar/tables.py` rebuilds the CSV tables and aligns their formats.
- `src/breakout_radar/signals.py` holds the radar's transparent heuristics.
- `src/breakout_radar/radar.py` turns the tables into daily signals, picks, the Indian company landscape, the watchlist and the registry.
- `src/breakout_radar/publish.py` writes the reports, the index and the registry.
- `src/breakout_radar/doctor.py` checks a machine and Apple's endpoints.
- `src/breakout_radar/github_actions.py` writes log annotations, the run summary and step outputs.
- `src/breakout_radar/models.py`, `errors.py` and `timeutils.py` hold shared result types, the exception hierarchy and the IST date helpers.
- `tests/` mirrors the package with one test module per source module. Shared fakes live in `tests/support.py`, Apple-shaped servers in `tests/fake_apple.py` and the workflow replay in `tests/simulate_workflow.py`.
- `scripts/commit_data.sh` commits each snapshot, and `scripts/bootstrap.sh` creates the virtual environment.

## Development

The logger needs Python 3.11 or newer and nothing else. Every make command creates `.venv` with the pinned tools on first use.

```
make check      # lint, type-check, test with coverage and replay the workflow, as CI does
make simulate   # replay the scheduled workflow in a controlled environment
make help       # list every command
```

`CHANGELOG.md` lists what changed in each version.

## Next stage

The next stage adds judgement on top of the signals. A language model will score each shortlisted app against a fixed rubric, covering whether AI is the product or a feature, who pays and how, retention cues and fit for mass-market India, with evidence and a confidence level for every score.
