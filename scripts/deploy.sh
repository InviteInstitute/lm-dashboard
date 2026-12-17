#!/usr/bin/env bash
# Deploy the latest to this prod server via docker compose: pull, rebuild the
# images, and roll the stack (db + api + daemon), then verify /healthz. The schema
# is created by the API on startup (db.init_db), so there is no separate migration
# step for new tables. Refuses to run over uncommitted changes to tracked files --
# commit, stash, or discard them first so a pull never silently clobbers edits.
#
# Prereqs on this host: GitHub CLI with Actions read access, Docker Compose, a `.env` with
# POSTGRES_PASSWORD, and `.env.mirror` with the app secrets (see .env.example).
set -euo pipefail

# A push webhook arrives before CI. The docs bot can then append a docs-only
# commit without a run. Check the last revision that affects the tested build.
wait_for_checks() {
  local sha="$1" api="repos/InviteInstitute/lm-dashboard/actions" run="" jobs
  for _ in {1..12}; do
    run=$(gh api "$api/workflows/ci.yml/runs?branch=main&event=push&head_sha=$sha&per_page=1" \
      --jq '.workflow_runs[0].id // empty') || return 1
    [ -n "$run" ] && break
    sleep 5
  done
  [ -n "$run" ] || return 1
  timeout 20m gh run watch "$run" --repo InviteInstitute/lm-dashboard --compact --interval 15 --exit-status || return 1
  # A skipped job can leave the overall workflow green.
  jobs=$(gh api "$api/runs/$run/jobs" --jq '[.jobs[] | select(.conclusion == "success") | .name] | sort | join(" ")') || return 1
  [[ " $jobs " == *" backend "* && " $jobs " == *" frontend "* ]]
}

# The main function is called on the script's last line. Bash parses
# a function completely before running it, so the `git pull` below can rewrite
# this file mid-deploy without bash going on to read the new file's bytes at the
# old offset (which skips or garbles whatever the pulled commit changed).
main() {
SELF=$(readlink -f "$0")
cd "$(dirname "$SELF")/.."

echo "Deploying LM Dashboard (docker compose) ..."

if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Working tree has uncommitted changes to tracked files -- aborting:"
  git status --short
  exit 1
fi

BEFORE=$(git rev-parse HEAD)
git pull --ff-only
AFTER=$(git rev-parse HEAD)
if [ "$BEFORE" = "$AFTER" ]; then
  echo "Already up to date ($AFTER)."
else
  echo "Updated $BEFORE -> $AFTER"
  # A pulled change to this script only takes effect if the new version runs,
  # so a new deploy step ships on its first deploy, not the next one. The rerun
  # pulls nothing, so it cannot loop.
  if ! git diff --quiet "$BEFORE" "$AFTER" -- scripts/deploy.sh; then
    echo "scripts/deploy.sh changed in this pull -- re-running the new version ..."
    DASHBOARD_BUILD_PENDING=1 exec "$SELF" "$@"
  fi
  # The docs workflow pushes a docs-only commit after most merges. Rolling the stack for it
  # would restart the daemon, which starts a new session and empties every card in the
  # middle of a class, and the image doesn't hold the docs anyway.
  # A restarted deploy may already have pulled application changes.
  if [ "${DASHBOARD_BUILD_PENDING:-0}" != 1 ] && git diff --quiet "$BEFORE" "$AFTER" -- . ':(exclude)docs' ':(exclude)README.md' \
    ':(exclude)zensical.toml' ':(exclude).github'; then
    echo "Only the docs changed, so the running stack stays as it is."
    exit 0
  fi
fi

# Leave the running containers alone if GitHub is unavailable, the run is
# missing, or any required job failed. A second push can arrive while the
# webhook holds the deploy lock. In that case check the new revision too.
revision=$(git log -1 --first-parent --format=%H "$AFTER" -- . ':(exclude)docs' \
  ':(exclude)README.md' ':(exclude)zensical.toml')
test -n "$revision"
echo "Waiting for dashboard CI at $revision ..."
passed=false
if wait_for_checks "$revision"; then passed=true; fi
git fetch --quiet origin main
latest=$(git rev-parse FETCH_HEAD)
if [ "$latest" != "$AFTER" ]; then
  if ! git diff --quiet "$AFTER" "$latest" -- . ':(exclude)docs' ':(exclude)README.md' ':(exclude)zensical.toml'; then
    echo "The branch changed while checks ran. Checking the new build."
    DASHBOARD_BUILD_PENDING=1 exec "$SELF" "$@"
  fi
  git merge --ff-only "$latest"
fi
if [ "$passed" != true ]; then
  echo "No successful backend and frontend checks for $revision. The running release stays in place."
  exit 1
fi

# The trigger/learner-model engine is the agent-lm-packages git submodule under
# vendor/. Sync it to the commit the pull just recorded, or the image builds
# against stale vendored code (a fresh host would ship the wrong engine).
git submodule update --init --recursive

echo "Building + rolling the stack ..."
# Build first, then recreate the app containers explicitly. Compose's in-place
# recreate has occasionally left orphaned, hash-prefixed api/daemon containers
# that collide on the next roll: the old container keeps serving while `up`
# prints a name conflict yet still exits 0, so the deploy silently ships stale
# code. Removing the app containers first guarantees the new images take effect.
# The db keeps running throughout (its data lives in a named volume).
docker compose -f compose.yml build
docker compose -f compose.yml rm -sf api daemon
docker compose -f compose.yml up -d --remove-orphans

echo "Waiting for the API to come back up ..."
for _ in $(seq 1 30); do
  curl -s -o /dev/null http://127.0.0.1:8000/healthz && break
  sleep 1
done

code=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/healthz)
if [ "$code" = "200" ]; then
  echo "Deploy OK -- /healthz = 200"
else
  echo "WARNING: /healthz returned $code -- check: docker compose -f compose.yml logs api"
  exit 1
fi

docker compose -f compose.yml ps
echo "Polling is per-board and gated by the dead-man switch (a board is only polled while its dashboard is open)."
}

main "$@"; exit
