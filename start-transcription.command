#!/bin/zsh
set -e
cd "$(dirname "$0")"
shared="$PWD/../vajin-speech-models/.qa-data"
if [[ -z "${PVS_DATA_DIR:-}" && -f "$shared/studio.sqlite3" ]]; then
  export PVS_DATA_DIR="$(cd "$shared" && pwd -P)"
  # Preserve the projects created by the original transcription preview.
  if [[ -d "$PWD/.qa-data/transcription" ]]; then
    export VAJIN_TRANSCRIPTION_DIR="${VAJIN_TRANSCRIPTION_DIR:-$PWD/.qa-data/transcription}"
  fi
fi
export PVS_PORT=8019
existing="$PWD/../vajin-sfx/.venv/bin/python"
if [[ ! -x "$PWD/.venv/bin/python" && -x "$existing" ]]; then
  export VAJIN_SPEECH_ENV="${VAJIN_SPEECH_ENV:-$PWD/../vajin-sfx/.venv}"
fi
if [[ -z "${VAJIN_CTC_PYTHON:-}" && -x "$existing" ]] && "$existing" -c 'from transformers import Wav2Vec2ForCTC, Wav2Vec2FeatureExtractor' 2>/dev/null; then
  export VAJIN_CTC_PYTHON="$existing"
fi
exec .venv-web/bin/python scripts/launcher.py start "$@"
