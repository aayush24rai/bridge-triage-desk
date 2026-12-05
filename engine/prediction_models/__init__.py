"""Prediction models as inputs to consider for triage (deterioration, pricing, priority, dashboard).

Run from the repository root:

    python -m engine.prediction_models
    # or
    python engine/prediction_models/run.py

Data path: set TRIAGE_RAW to the folder that contains DERIVED_bridges.csv
(default: data/raw/Grokathon-main/data/bridges/ or engine/triage_desk/paths.raw_dir()).
Outputs: engine/prediction_models/out/ (or PRED_OUT).
"""

__all__ = ["pipeline"]


def pipeline():
    from .run import pipeline as _pipeline
    return _pipeline()
