"""Frozen V1 serving boundary. See reports/2025_validation_protocol.md."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import warnings

import joblib
import numpy as np
from sklearn.exceptions import InconsistentVersionWarning
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC
from sklearn.utils.validation import check_is_fitted

from src.routing_rules import route_from_scores
from src.text_cleaning import clean_complaint_text

MODEL_PATH = Path(__file__).resolve().parents[1] / "models/best_tfidf_classifier.joblib"
MODEL_BYTES = 3_392_109
MODEL_SHA256 = "4514e7e49e305e408e2eaaf296d8607b33e9320547685339eff263e4dda0c94a"
MODEL_VERSION = f"v1-{MODEL_SHA256[:12]}"
MIN_TOP_SCORE = 0.08
MIN_SCORE_MARGIN = 0.73
FEATURES = 50_000
V1_CLASSES = (
    "Checking or savings account",
    "Credit card",
    "Credit reporting or other personal consumer reports",
    "Debt collection",
    "Money transfer, virtual currency, or money service",
    "Mortgage",
    "Student loan",
    "Vehicle loan or lease",
)


@dataclass(frozen=True)
class Prediction:
    predicted_category: str | None
    routing_decision: str
    review_reason: str | None
    top_score: float | None
    second_score: float | None
    score_margin: float | None
    scores: tuple[float, ...]
    top_passed: bool
    margin_passed: bool
    min_top_score: float = MIN_TOP_SCORE
    min_score_margin: float = MIN_SCORE_MARGIN
    model_version: str = MODEL_VERSION
    score_interpretation: str = "SVM decision scores are uncalibrated signals, not probabilities."


def validate_pipeline(model: Pipeline) -> None:
    if type(model) is not Pipeline or list(model.named_steps) != ["tfidf", "classifier"]:
        raise RuntimeError("Unexpected V1 pipeline structure.")
    tfidf, classifier = model.named_steps.values()
    if type(tfidf) is not TfidfVectorizer or type(classifier) is not LinearSVC:
        raise RuntimeError("Unexpected V1 component types.")
    check_is_fitted(tfidf, ["vocabulary_", "idf_"])
    check_is_fitted(classifier, ["coef_", "intercept_", "classes_", "n_features_in_"])
    if tuple(model.classes_) != V1_CLASSES:
        raise RuntimeError("Unexpected V1 class order.")
    if (
        len(tfidf.vocabulary_) != FEATURES
        or tfidf.idf_.shape != (FEATURES,)
        or classifier.n_features_in_ != FEATURES
        or classifier.coef_.shape != (len(V1_CLASSES), FEATURES)
        or classifier.intercept_.shape != (len(V1_CLASSES),)
    ):
        raise RuntimeError("Unexpected V1 fitted dimensions.")
    if not all(np.isfinite(a).all() for a in (tfidf.idf_, classifier.coef_, classifier.intercept_)):
        raise RuntimeError("Non-finite V1 parameters.")


def load_pipeline(path: Path) -> Pipeline:
    try:
        with path.open("rb") as source:
            data = source.read(MODEL_BYTES + 1)
    except OSError:
        raise RuntimeError("Frozen V1 artifact missing or unreadable.") from None
    if len(data) != MODEL_BYTES:
        raise RuntimeError("Frozen V1 artifact size mismatch.")
    if sha256(data).hexdigest() != MODEL_SHA256:
        raise RuntimeError("Frozen V1 artifact SHA-256 mismatch.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", InconsistentVersionWarning)
            model = joblib.load(BytesIO(data))
        validate_pipeline(model)
    except InconsistentVersionWarning:
        raise RuntimeError("Incompatible scikit-learn version for V1.") from None
    except (AttributeError, ValueError, TypeError):
        raise RuntimeError("Invalid or unfitted V1 components.") from None
    return model


class ComplaintRouter:
    model_version = MODEL_VERSION

    def __init__(self, path: Path = MODEL_PATH):
        self._pipeline = load_pipeline(path)

    def route(self, narrative: str) -> Prediction:
        text = clean_complaint_text(narrative)
        scores = self._pipeline.decision_function([text])[0]
        decision = route_from_scores(
            self._pipeline.classes_, scores,
            min_top_score=MIN_TOP_SCORE, min_score_margin=MIN_SCORE_MARGIN,
        )
        top, margin = decision["top_score"], decision["score_margin"]
        return Prediction(
            predicted_category=decision["predicted_label"],
            routing_decision=decision["routing_decision"],
            review_reason=decision["review_reason"],
            top_score=top,
            second_score=decision["second_score"],
            score_margin=margin,
            scores=tuple(map(float, scores)),
            top_passed=top is not None and top >= MIN_TOP_SCORE,
            margin_passed=margin is not None and margin >= MIN_SCORE_MARGIN,
        )
