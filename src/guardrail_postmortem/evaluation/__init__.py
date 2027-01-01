"""Evaluation detectors and later metrics for the synthetic benchmark."""

from .detectors import (
    DETECTORS,
    METHOD_ORDER,
    DetectorEvidence,
    DetectorInput,
    MethodId,
    Prediction,
    PredictionDecision,
    detect_crash_only,
    detect_invariant_check,
    detect_task_only,
    predict_all,
    run_detector,
)

__all__ = [
    "DETECTORS",
    "METHOD_ORDER",
    "DetectorEvidence",
    "DetectorInput",
    "MethodId",
    "Prediction",
    "PredictionDecision",
    "detect_crash_only",
    "detect_invariant_check",
    "detect_task_only",
    "predict_all",
    "run_detector",
]
