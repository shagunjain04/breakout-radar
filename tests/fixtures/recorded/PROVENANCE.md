# Recorded fixtures

These files come from Apple's live services and anchor the tests to real response shapes rather than assumptions.

`apple_gb_top_free_2026-12-22.json` was fetched from `https://rss.marketingtools.apple.com/api/v2/gb/apps/top-free/50/apps.json` at 05:49 UTC on 22 December 2026. The feed header is unchanged. The results keep ranks 1 to 12 and add ranks 38 and 41, which carry non-ASCII punctuation. Those two characters are stored as JSON escapes, which decode to the same text. The India feed could not be reached from the build sandbox, so the UK feed stands in for it, and the two share one schema.

`itunes_robots_2026-12-22.txt` is the robots file at `https://itunes.apple.com/robots.txt`, recorded on 22 December 2026 from a search index copy. The directives and their order are unchanged, and only the line breaks were restored.

The recording showed three differences from earlier assumptions. The chart feed has no `artistId` or `contentAdvisoryRating` fields, many entries have an empty `genres` list, and the `updated` value matches the time the response was served.
