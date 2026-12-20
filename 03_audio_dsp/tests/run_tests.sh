#!/bin/sh
# Build the C tool, make synthetic signals, run every test, draw plots.
set -e
cd "$(dirname "$0")"
make -C ../tools
python3 make_signals.py
python3 evaluate.py
python3 make_plots.py
