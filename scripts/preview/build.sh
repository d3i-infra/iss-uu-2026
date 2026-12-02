#!/bin/bash
# Build the try-out site (GitHub Pages): one VITE_STANDALONE preview bundle per
# desktop study platform under <outDir>/<platform>/, the mobile-tiktok task under
# <outDir>/tiktok/ (in a try-out host page), plus the landing page.
# Used by .github/workflows/preview-all-platforms.yml and `pnpm preview:pages`.
# Usage: bash scripts/preview/build.sh [outDir]   (default: preview)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO_ROOT"

PREVIEW_DIR="${1:-preview}"
CONFIGS_DIR="packages/python/port/configs"

platforms=()
for config_file in "$CONFIGS_DIR"/*_config.json; do
  [ -f "$config_file" ] || continue
  basename="${config_file##*/}"
  platform="${basename%_config.json}"
  # Test-only platforms (Playwright fault injection, multi-file suite) and the
  # non-normative example ship a tracked config but are not study platforms.
  # TikTok runs only as the mobile-tiktok task (built below), never on desktop.
  case "$platform" in
    e2etest|e2etest_multifile|example|tiktok) continue ;;
  esac
  platforms+=("$platform")
done

echo "Found ${#platforms[@]} desktop platform(s): ${platforms[*]}"

rm -rf "$PREVIEW_DIR"
mkdir -p "$PREVIEW_DIR"

export VITE_STANDALONE=true
for platform in "${platforms[@]}"; do
  echo "::group::Building $platform"
  VITE_PLATFORM="$platform" pnpm run build
  mkdir -p "$PREVIEW_DIR/$platform"
  cp -r packages/data-collector/dist/* "$PREVIEW_DIR/$platform/"
  echo "::endgroup::"
done

echo "::group::Building mobile-tiktok"
pnpm --filter @eyra/mobile-tiktok build
mkdir -p "$PREVIEW_DIR/tiktok/app"
cp -r packages/mobile-tiktok/dist/* "$PREVIEW_DIR/tiktok/app/"
# The release dist must not carry a fake host (ADR-0041); drop a stale copy
# left by the package's Playwright run.
rm -f "$PREVIEW_DIR/tiktok/app/fake-host.html"
cp scripts/preview/tiktok-host.html "$PREVIEW_DIR/tiktok/index.html"
echo "::endgroup::"

node scripts/preview/render-index.mjs "$PREVIEW_DIR/index.html" tiktok "${platforms[@]}"

echo "Preview directory contents:"
ls -la "$PREVIEW_DIR"
