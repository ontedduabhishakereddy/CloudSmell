#!/bin/sh
# Demo: the pre-commit hook blocks a commit that adds a known-bad snippet,
# then allows it once a waiver documents the exception.
# Runs in a throwaway git repository under a temp directory.
set -e
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DEMO="$(mktemp -d)/demo-repo"
mkdir -p "$DEMO" && cd "$DEMO"
git init -q
git config user.email demo@example.com
git config user.name demo
cp "$HERE/hooks/pre-commit" .git/hooks/pre-commit
cp "$HERE/examples/bad_app/handler.py" handler.py

echo "== git commit with a known-bad handler.py"
git add handler.py
if git commit -q -m "add handler"; then echo "UNEXPECTED: commit was allowed"; exit 1; fi

echo
echo "== add waivers for the findings, then commit again"
cat > .cloudcostguard.yml <<'YML'
waivers: [waivers.yml]
YML
cat > waivers.yml <<'YML'
waivers:
  - file: handler.py
    rule: "*"
    reason: Demo of a documented exception.
YML
git add .
git commit -q -m "add handler with waiver" && echo "commit allowed with waiver"
echo
echo "demo repository: $DEMO"
