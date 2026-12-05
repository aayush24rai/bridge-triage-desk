#!/bin/bash
# Run the Person B triage engine from a checkout of this repo.
# Requires: event data unzipped into data/raw/ (or TRIAGE_RAW pointing at the
# DERIVED_bridges.csv folder) and Python packages pandas and openpyxl.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"
python3 triage.py
python3 test_determinism.py
echo "native outputs: $HERE/out"
echo "UI outputs (bridges.json, review.xlsx): $(python3 -c 'from paths import context_out_dir; print(context_out_dir())')"
# Prediction models (deterioration, pricing, priority inputs) - optional, reads triage outputs
python3 "$HERE/../prediction_models/run.py" || echo "prediction models skipped (see engine/prediction_models/README.md)"
