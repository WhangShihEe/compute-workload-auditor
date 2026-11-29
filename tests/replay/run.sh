#!/usr/bin/env bash
# Tests of the replay page (replay/, docs/replay-page.md).
#
#   tests/replay/run.sh            the page's logic, and every exported event log
#                                  under event-logs/ against the export contract
#   tests/replay/run.sh --browser  the above, plus the page itself in headless
#                                  Chromium: under a subpath, at phone width, in
#                                  an iframe, and with a newly exported set
#
# The first part runs under node if it is installed, else in the node image
# with docker, and is skipped if there is neither; tests/run.sh runs it.
# --browser always runs in the Playwright image with docker, and fetches the
# playwright package from npm (about a minute the first time).
# REPLAY_SHOTS=<dir> keeps screenshots of the browser check in <dir>.
#
# Run it after exporting event logs for the page: it fails on a log or an
# index the page could not show.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
node_image=node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a
playwright_version=1.49.1
playwright_image=mcr.microsoft.com/playwright:v$playwright_version-noble@sha256:70e367e0cbf60340a5b5fd562f6247a34eb3196efab9f88a3dd56482d9fe09d2

echo "== replay: logic and exported event logs"
cd "$repo"
tests=(replay/test/*.test.js)
if command -v node >/dev/null; then
    node --test "${tests[@]}"
elif command -v docker >/dev/null; then
    docker run --rm -v "$repo":/repo:ro -w /repo "$node_image" node --test "${tests[@]}"
else
    echo "skip - needs node or docker"
    exit 0
fi

if [ "${1:-}" = "--browser" ]; then
    echo "== replay: the page in headless Chromium"
    command -v docker >/dev/null || { echo "FAIL - the browser check needs docker"; exit 1; }
    mounts=(-v "$repo":/repo:ro)
    shots=
    if [ -n "${REPLAY_SHOTS:-}" ]; then
        mkdir -p "$REPLAY_SHOTS"
        mounts+=(-v "$(cd "$REPLAY_SHOTS" && pwd)":/shots)
        shots=/shots
    fi
    docker run --rm --ipc=host --user "$(id -u):$(id -g)" -e HOME=/tmp -e SHOTS="$shots" \
        -e PLAYWRIGHT_VERSION="$playwright_version" "${mounts[@]}" "$playwright_image" bash -c '
            set -e
            mkdir -p /tmp/pw && cd /tmp/pw
            npm install --silent --no-audit --no-fund "playwright@$PLAYWRIGHT_VERSION" >/dev/null
            NODE_PATH=/tmp/pw/node_modules node /repo/tests/replay/browser_check.js /repo $SHOTS'
fi
echo "replay tests passed"
