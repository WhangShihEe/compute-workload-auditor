#!/usr/bin/env bash
# Publish the replay page as a static site on the `gh-pages` branch.
#
#   replay/publish.sh           build the site and commit it to the local gh-pages branch
#   replay/publish.sh --push    ... and push that branch to origin
#
# The site is the page at its root (index.html and the files beside it) with
# the exported event logs in event-logs/ next to it, so GitHub Pages can serve
# the branch as it is ("Deploy from a branch": gh-pages, / (root)). Nothing
# else of the repository is on that branch.
#
# The branch is built without touching the working tree: the site is put
# together in a temporary folder and committed on top of the branch's tip, so
# publishing again is an ordinary push, never a forced one.
set -euo pipefail

push=0
[ "${1:-}" = "--push" ] && push=1

repo=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
cd "$repo"

site=$(mktemp -d)
index=$(mktemp)
cleanup() { rm -rf -- "$site" "$index"; }
trap cleanup EXIT

# The page, without its tests and without this script.
cp replay/index.html replay/replay.css replay/replay-core.js replay/diagram.js \
    replay/explorer.js replay/replay.js replay/examples.json "$site/"
cp -r replay/fonts "$site/fonts"
# The event logs sit beside the page on the site, not one folder up.
sed -i 's|data-event-logs="../event-logs/"|data-event-logs="event-logs/"|' "$site/index.html"
grep -q 'data-event-logs="event-logs/"' "$site/index.html" || { echo "publish: could not point the page at event-logs/" >&2; exit 1; }
cp -r event-logs "$site/event-logs"
# Stamp the page's own files with a version, so a browser that has an older
# copy of a script or the stylesheet fetches the new one.
version=$(cat "$site"/*.js "$site"/*.css | sha1sum | cut -c1-10)
sed -i -E "s#(href|src)=\"(replay\\.css|replay-core\\.js|diagram\\.js|explorer\\.js|replay\\.js)\"#\\1=\"\\2?v=$version\"#" "$site/index.html"
grep -q "replay.js?v=$version" "$site/index.html" || { echo "publish: could not stamp the page's files" >&2; exit 1; }
# Serve the files as they are: no Jekyll.
: > "$site/.nojekyll"

source_commit=$(git rev-parse --short HEAD)
if [ -n "$(git status --porcelain -- replay event-logs)" ]; then source_commit="$source_commit plus uncommitted changes"; fi

# Commit the folder as a tree on top of gh-pages, through a throwaway index.
git fetch -q origin gh-pages 2>/dev/null || true
parent=$(git rev-parse -q --verify refs/remotes/origin/gh-pages || git rev-parse -q --verify refs/heads/gh-pages || true)
rm -f -- "$index"
GIT_INDEX_FILE="$index" git --work-tree="$site" add -A
tree=$(GIT_INDEX_FILE="$index" git write-tree)
if [ -n "$parent" ] && [ "$(git rev-parse "$parent^{tree}")" = "$tree" ]; then
    echo "publish: gh-pages already has this site ($parent)"
    commit=$parent
else
    commit=$(git commit-tree "$tree" ${parent:+-p "$parent"} -m "Publish the replay page from $source_commit")
    echo "publish: built $(find "$site" -type f | wc -l) files as commit $(git rev-parse --short "$commit")"
fi
git update-ref refs/heads/gh-pages "$commit"

if [ "$push" = 1 ]; then
    git push origin refs/heads/gh-pages:refs/heads/gh-pages
    echo "publish: pushed gh-pages"
else
    echo "publish: not pushed; run with --push to publish"
fi
