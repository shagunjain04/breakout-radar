#!/usr/bin/env bash
# Commits new files under data/ and reports/ and pushes them to the branch that triggered the run.
# Usage: scripts/commit_data.sh [YYYY-MM-DD]
set -euo pipefail

snapshot_date="${1:-$(TZ=Asia/Kolkata date +%F)}"
branch="${GITHUB_REF_NAME:?GITHUB_REF_NAME must be set}"

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

# A failed first run may not have created reports/ yet, so add only folders that exist.
paths=()
for path in data reports; do
  if [ -e "$path" ]; then
    paths+=("$path")
  fi
done
if [ "${#paths[@]}" -gt 0 ]; then
  git add -- "${paths[@]}"
fi

if git diff --cached --quiet; then
  echo "No new data to commit."
  exit 0
fi

git commit --quiet --message "data: snapshot for ${snapshot_date} IST"
git pull --quiet --rebase --autostash origin "${branch}"
git push --quiet origin "HEAD:${branch}"
echo "Committed and pushed the snapshot for ${snapshot_date}."
