# Changelog

Raw files keep the same layout in every version, so `--rebuild-only` regenerates the tables in the current format for the whole history.

## 0.5.0 - 22 December 2026

- The radar is tuned on the first live India capture. Picks now require an Indian private company, meaning a seller name ending in Private Limited, Pvt Ltd or LLP, because global launches and listed incumbents are not early-stage investments.
- A new emerging signal marks apps under two years old with 1,000 to 100,000 ratings. On the live capture it separated Supernova AI Spoken English, Story TV and Ownly from new apps launched by incumbents.
- AI mentions now also come from app names, so they work even for days captured before descriptions were scanned.
- Each report maps every Indian private company on the charts, with rank, change, age, ratings and signals.
- An optional `watchlist.csv` next to the data folder adds a watchlist section to every report and labels those apps in the registry.
- The metrics table gains an `indian_languages` column, `indian_entity` becomes `indian_private_company`, and the registry gains `indian_languages`, `emerging` and `watchlist_label`.
- The first live capture is a golden test fixture, and the README now reports live facts, such as Apple leaving genres empty for the top 10 apps of every chart.

## 0.4.0 - 22 December 2026

- Each run now publishes a radar: a daily Markdown report that names the apps worth a look and why, an index of every report, and an app registry in `data/apps.csv` that GitHub shows as a searchable table.
- The metrics table gains two derived columns, `indian_entity` and `ai_terms`. AI terms are read from each description in memory, and the description itself is still never stored.
- The command line now has `run`, `rebuild` and `doctor` commands. A bare call still runs, so the workflow is unchanged, and `rebuild` replaces the `--rebuild-only` flag.
- `doctor` checks Python, the data folder and Apple's live endpoints in seconds, and prints a fix for each failure.
- Runs are much faster. A normal day needs two Lookup calls of 100 apps, sent at once by a token bucket instead of fixed 4-second pauses, so a run takes under a second against local servers and the workflow replay takes about 3 seconds instead of over a minute.
- Certificate errors, as on corporate networks that re-sign HTTPS, now fail at once with the cause and a fix. Before, the logger retried them for 20 seconds per host and then reported a misleading robots error.
- Old Pythons now get a one-line message instead of a traceback, and `make setup` builds a virtual environment, which avoids the "externally-managed-environment" error.
- On a day without data, the registry keeps describing the newest capture instead of marking every app as off the charts.
- Reports go to a folder next to the data folder by default, so runs and tests never write into the working directory.

## 0.3.0 - 22 December 2026

- The chart table now matches Apple's real feed, as recorded on 22 December 2026. It drops `developer_id`, `primary_genre` and `content_rating`, which the feed never carries, and renames `genres` to `feed_genres` and `feed_updated` to `feed_timestamp_utc`.
- The metrics table gains `country` and `developer`, so both tables share the key `date_ist`, `country` and `app_id`.
- Both tables write dates as YYYY-MM-DD, timestamps as ISO 8601 UTC, and App Store links without tracking parameters.
- Apps that Apple cannot find are now settled for the day. Before this fix, every catch-up run asked for them again and committed an unchanged file with a new timestamp.
- A feed with a few unusable entries is kept, with those entries skipped and later ranks unchanged, instead of costing the whole day.
- The run summary reports how many of the day's charted apps have Lookup facts.
- A workflow simulation replays the scheduled workflow against local Apple-shaped servers, and CI runs it on every push.

## 0.2.0 - 22 December 2026

- Reorganised into a src-layout package with one module per responsibility, typed results, strict type checking and full test coverage.

## 0.1.0 - 22 December 2026

- First version of the daily chart logger.
