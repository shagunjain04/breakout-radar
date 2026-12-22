# Recorded fixtures

These files come from Apple's live services and anchor the tests to real response shapes rather than assumptions.

`live_in_2026-12-22/` holds the first live India capture, taken by the scheduled workflow at 16:06 UTC on 22 December 2026 and committed to the project's repository. It is unchanged: the India Top Free chart with 100 apps, the Top Paid chart with 98, the facts for all 198 apps and the run's manifest. A golden test runs the whole radar on it.

`live_in_2026-12-22_1637/` holds the second live India capture, taken by a forced manual rerun at 16:37 UTC on 22 December 2026 and committed to the project's repository as the published snapshot for that day. It is unchanged, with the same layout as the first capture. Because 31 minutes separate the two captures, comparing them measures intraday noise rather than real movement, and a test pins the result.

`apple_gb_top_free_2026-12-22.json` was fetched from `https://rss.marketingtools.apple.com/api/v2/gb/apps/top-free/50/apps.json` at 05:49 UTC on 22 December 2026. The feed header is unchanged. The results keep ranks 1 to 12 and add ranks 38 and 41, which carry non-ASCII punctuation. Those two characters are stored as JSON escapes, which decode to the same text. The India capture later confirmed that the two feeds share one schema.

`itunes_robots_2026-12-22.txt` is the robots file at `https://itunes.apple.com/robots.txt`, recorded on 22 December 2026 from a search index copy. The directives and their order are unchanged, and only the line breaks were restored.

The recordings showed three differences from earlier assumptions. The chart feed has no `artistId` or `contentAdvisoryRating` fields, the top 10 entries of every chart have an empty `genres` list, and the `updated` value matches the time the response was served.
