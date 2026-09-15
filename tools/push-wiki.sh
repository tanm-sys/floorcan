#!/usr/bin/env bash
# Publishes wiki/*.md to the GitHub wiki (which is a separate git repo:
# <repo>.wiki.git). GitHub creates that repo lazily — if this 404s, open
# https://github.com/tanm-sys/floorcan/wiki once in a browser, click
# "Create the first page", save anything, then run this script again.
set -e
WIKI=/tmp/floorcan-wiki
rm -rf "$WIKI"
git clone https://github.com/tanm-sys/floorcan.wiki.git "$WIKI"
cp "$(dirname "$0")/../wiki/"*.md "$WIKI/"
cd "$WIKI"
git add -A
git commit -m "sync wiki from main repo" || { echo "nothing to publish"; exit 0; }
git push origin master
echo "wiki published -> https://github.com/tanm-sys/floorcan/wiki"
