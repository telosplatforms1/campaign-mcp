#!/bin/sh
# Build a local wheel by default. Only --draft writes to GitHub.
set -eu
cd "$(git rev-parse --show-toplevel)"
case "$*" in ""|--draft) ;; *) echo 'Usage: sh scripts/worker-release.sh [--draft]' >&2; exit 2;; esac
repo=telosplatforms1/campaign-mcp
sha=$(git rev-parse HEAD)
[ -z "$(git status --porcelain)" ] || { echo "Use a clean checkout" >&2; exit 1; }
build=$(mktemp -d)
git archive -o "$build/source.tar" "$sha"
cd "$build"
tar -xf source.tar
version=$(python3 -c 'import tomllib, pathlib
v = tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]["version"]
if f"BASE = \"{v}\"" not in pathlib.Path("src/campaign_mcp/updates.py").read_text().splitlines():
    raise SystemExit("Check updates.BASE")
print(v)')
uv sync --locked
uv run --locked --with pytest python -m pytest -q
uv build --wheel
wheel="dist/campaign_mcp-$version-py3-none-any.whl"
uv run --locked python -c 'from campaign_mcp import updates
import hashlib, pathlib, sys
body = pathlib.Path(sys.argv[1]).read_bytes()
updates._test(updates.BASE, hashlib.sha256(body).hexdigest(), body)' "$wheel"
echo "$build/$wheel"
[ "$*" = --draft ] || exit 0
[ "$(git ls-remote "https://github.com/$repo.git" refs/heads/main | cut -f1)" = "$sha" ] || { echo "Release from main HEAD only" >&2; exit 1; }
[ "$(gh api repos/$repo/immutable-releases --jq .enabled)" = true ] || { echo "Enable immutable releases first" >&2; exit 1; }
gh release create "v$version" "$wheel" --repo "$repo" --target "$sha" --draft --generate-notes --title "Distribution Factory $version"
