# Changelog

Raw files keep the same layout in every version, so `--rebuild-only` regenerates the tables in the current format for the whole history.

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
