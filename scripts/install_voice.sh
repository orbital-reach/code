#!/usr/bin/env bash
#
# The station's natural voice: Piper, for LISTEN on the mission pages (D-033,
# docs/sound.md section 6). Without it the sound node reads with espeak-ng,
# which sounds robotic.
#
# Everything goes in ${XDG_DATA_HOME:-~/.local/share}/arm_station_voice:
#   venv/     Piper and onnxruntime, from pip. No apt package exists for
#             Ubuntu 24.04, and a venv keeps them away from ROS's Python
#   voices/   the voices, from Hugging Face (rhasspy/piper-voices)
# Never under the workspace: nothing here is source, and colcon must not see it.
# No sudo. Needs the internet once; Piper runs offline after.
#
# Safe to re-run: pip and the voice download both skip what is already there.
#
# Usage:
#   scripts/install_voice.sh                      # Piper and the voices below
#   scripts/install_voice.sh en_GB-alba-medium    # ...and another voice too
#
# Then restart the station. The sound node uses en_US-ljspeech-medium unless
# ~/.config/arm_station/voice names another (or `espeak`).
set -euo pipefail

PIPER_VERSION=1.8.0
# Only voices whose recordings are free to use: public domain, and trained
# from scratch rather than fine-tuned from lessac, whose dataset is licensed
# only to whoever registers for it. Checked from each MODEL_CARD 2026-10-13.
VOICES=(en_US-ljspeech-medium en_US-ljspeech-high en_US-kristin-medium)

HOME_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/arm_station_voice"
VENV="$HOME_DIR/venv"

mkdir -p "$HOME_DIR/voices"
if [ ! -x "$VENV/bin/python" ]; then
  echo "making the venv: $VENV"
  /usr/bin/python3 -m venv "$VENV"
fi
if [ "$("$VENV/bin/python" -c 'import importlib.metadata as m; print(m.version("piper-tts"))' 2>/dev/null)" != "$PIPER_VERSION" ]; then
  echo "installing piper-tts $PIPER_VERSION"
  "$VENV/bin/pip" install --quiet --upgrade pip
  "$VENV/bin/pip" install --quiet "piper-tts==$PIPER_VERSION"
else
  echo "piper-tts $PIPER_VERSION is already installed"
fi

echo "voices: ${VOICES[*]} $*"
"$VENV/bin/python" -m piper.download_voices --download-dir "$HOME_DIR/voices" \
  "${VOICES[@]}" "$@"

echo "done: $(ls "$HOME_DIR/voices" | grep -c '\.onnx$') voice(s) in $HOME_DIR/voices"
