#!/bin/bash
# `pnpm start`: the desktop (Pyodide) flow for every platform except TikTok,
# which runs only as the mobile-tiktok app (ADR-0042).
set -e

if [ "${VITE_PLATFORM:-}" = "tiktok" ]; then
  ./check-deps.sh
  echo "TikTok runs as the mobile-tiktok app: http://localhost:3100/fake-host.html"
  exec pnpm --filter @eyra/mobile-tiktok exec vite --open /fake-host.html
fi

exec pnpm run start:desktop
