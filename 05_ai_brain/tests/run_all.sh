#!/bin/sh
# Layer 5 unit tests + the full-stack test (needs 04_speech_engines + 02 tools next to this folder)
set -e
cd "$(dirname "$0")/.."
python3 tests/test_brain.py
python3 ../04_speech_engines/tests/e2e_ai_test.py
