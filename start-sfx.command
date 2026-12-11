#!/bin/bash
set -e
cd "$(dirname "$0")"
export PVS_PORT=8011
# Reuse the local speech checkout's data when it exists. An explicit
# override wins, and other installations use Vajin's usual data directory.
speech_data="$PWD/../vajin-speech-models/.qa-data"
if [ -z "${PVS_DATA_DIR:-}" ] && [ -f "$speech_data/studio.sqlite3" ]; then
  export PVS_DATA_DIR="$(cd "$speech_data" && pwd -P)"
fi
exec ./start.command
