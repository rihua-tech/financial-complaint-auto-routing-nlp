"""Local aggregate-only acceptance test. Run python -m scripts.verify_v1_parity."""

from collections import Counter
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
import warnings

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import f1_score
from sklearn.model_selection import StratifiedGroupKFold

from src.inference import ComplaintRouter

ROOT = Path(__file__).resolve().parents[1]
# Independent locks from reports/2025_validation_protocol.md and Notebook 11.
MODEL = ("models/best_tfidf_classifier.joblib", 3_392_109,
         "4514e7e49e305e408e2eaaf296d8607b33e9320547685339eff263e4dda0c94a")
DATA = ("data/processed/cfpb_complaints_2024_cleaned.csv", 54_908_639,
        "b115eb0c4a20a881a6a45bfb74cb7d715a726537372baa7d68f09d657cdfd919")
ARCHIVE = ("models/v1_v2_2024_comparison/final_test_outputs.npz", 407_858,
           "86e22f40174b3c8f897ad64bf0888064f1f377ef0f7b884b0e8b326c7fae51d2")
# Notebook 05 at fddca32, cell 4. One digest of the *entire* ordered vector
# of fold-0 positions in the remediated frame, encoded as little-endian int64.
ORDER = "d7f17d71a3a4072c2a4135e70ea09ef73460efd5d58fbe29fa8efc9330241634"
TEXT = "clean_complaint_text"
EXPECTED_REASONS = {
    "low_top_score_and_low_score_margin": 1029,
    "low_score_margin": 412,
    "low_top_score": 76,
}


class VerificationError(Exception):
    """Only constant, non-row-specific diagnostics may be printed."""


def require(condition, message):
    if not condition:
        raise VerificationError(message)


def verified_bytes(spec):
    name, size, digest = spec
    path = ROOT / name
    require(path.is_file() and path.stat().st_size == size, f"Missing or wrong size: {name}")
    data = path.read_bytes()
    require(sha256(data).hexdigest() == digest, f"SHA-256 mismatch: {name}")
    return BytesIO(data)


def reconstruct(data, labels):
    frame = pd.read_csv(data, usecols=[TEXT, "product"])
    require(len(frame) == 50_000 and not frame.isna().any().any(), "Invalid cleaned source")
    normalized = frame[TEXT].map(lambda value: " ".join(value.strip().split()))
    require(normalized.ne("").all() and frame["product"].str.strip().ne("").all(), "Blank source")
    frame["group"] = normalized.map(lambda value: sha256(value.encode("utf-8")).hexdigest())
    counts = frame.groupby("group", sort=False)["product"].nunique()
    conflicts = counts[counts > 1].index
    eligible = frame["product"].isin(labels) & ~frame["group"].isin(conflicts)
    clean = frame[eligible].drop_duplicates(["group", "product"], keep="first").reset_index(drop=True)
    require(len(clean) == 33_042 and clean.group.is_unique, "Remediation mismatch")
    splitter = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)
    dev, test = next(splitter.split(clean[TEXT], clean["product"], groups=clean.group))
    require((len(dev), len(test)) == (26_433, 6609), "Partition sizes changed")
    require(set(clean.group.iloc[dev]).isdisjoint(clean.group.iloc[test]), "Group overlap")
    require(all(set(clean["product"].iloc[i]) == set(labels) for i in (dev, test)), "Class scope")
    require(sha256(test.astype("<i8").tobytes()).hexdigest() == ORDER, "Test order changed")
    print("Source 50000 / unique 33042 / development 26433 / test 6609 / overlap 0 / order OK")
    return clean.iloc[test]


def mismatches(actual, expected, *, numeric=False):
    """Count affected rows. Float64 scores use absolute tolerance 1e-12 only."""
    a, b = np.asarray(actual), np.asarray(expected)
    require(a.shape == b.shape, "Array shape mismatch")
    same = np.isclose(a, b, rtol=0, atol=1e-12) if numeric else np.equal(a, b)
    return int(np.count_nonzero(~same.reshape(len(a), -1).all(axis=1)))


def reference_routes(labels, scores):
    """Reconstruct Notebook 05, cell 12, from the finite batch score matrix."""
    # argmax selects the first maximum in pipeline class order, even on a tie.
    prediction = np.asarray(labels, dtype=object)[np.argmax(scores, axis=1)]
    ordered = np.sort(scores, axis=1)
    top, second = ordered[:, -1], ordered[:, -2]
    margin = top - second
    top_passed = top >= 0.08
    margin_passed = margin >= 0.73
    auto = top_passed & margin_passed & (margin > 0)
    # Reasons are reconstructed here. Notebook 10 saved only the routing flag.
    reasons = np.select(
        [margin == 0, ~top_passed & ~margin_passed, ~top_passed, ~margin_passed],
        ["tied_top_scores", "low_top_score_and_low_score_margin", "low_top_score", "low_score_margin"],
        default=None,
    )
    return {
        "prediction": prediction,
        "top_score": top,
        "second_score": second,
        "score_margin": margin,
        "threshold checks": np.column_stack((top_passed, margin_passed)),
        "routing_decision": np.where(auto, "auto_route", "human_review"),
        "review_reason": reasons,
    }


def check_records(predictions, reference, scores, truth, labels, saved):
    """Compare by position, never sorting or joining on predicted values."""
    ids = {name: i for i, name in enumerate(labels)}
    predicted = [p.predicted_category for p in predictions]
    actual_scores = np.array([p.scores for p in predictions])
    results = {
        "pipeline prediction": mismatches(predicted, reference["prediction"]),
        "pipeline scores": mismatches(actual_scores, scores, numeric=True),
    }
    for field in ("top_score", "second_score", "score_margin", "routing_decision", "review_reason"):
        results[field] = mismatches(
            [getattr(p, field) for p in predictions], reference[field],
            numeric=field in {"top_score", "second_score", "score_margin"},
        )
    results["threshold checks"] = mismatches(
        [(p.top_passed, p.margin_passed) for p in predictions],
        reference["threshold checks"],
    )
    # Notebook 10 stores these three arrays as float32. Require exact agreement
    # after that single cast. Never round or recompute the saved routing flags.
    arrays = {
        "true_labels": [ids[y] for y in truth],
        "v1_predicted_labels": [ids.get(y, -1) for y in predicted],
        "v1_decision_scores": actual_scores.astype(np.float32),
        "v1_top_score": np.array([p.top_score for p in predictions], dtype=np.float32),
        "v1_score_margin": np.array([p.score_margin for p in predictions], dtype=np.float32),
        "v1_auto_route": [p.routing_decision == "auto_route" for p in predictions],
    }
    for key, values in arrays.items():
        results[key] = mismatches(values, saved[key])
    for name, count in results.items():
        print(f"{name} mismatches: {count}")
    require(not any(results.values()), "Record-level parity failed")


def check_benchmark(predictions, truth, labels):
    predicted = np.array([p.predicted_category for p in predictions])
    auto = np.array([p.routing_decision == "auto_route" for p in predictions])
    correct = predicted == truth
    counts = (len(truth), auto.sum(), (~auto).sum(), (auto & correct).sum(), (auto & ~correct).sum())
    require(counts == (6609, 5092, 1517, 4839, 253), "Benchmark counts changed")
    macro = f1_score(truth, predicted, average="macro", labels=labels, zero_division=0)
    coverage, accuracy = auto.mean(), correct[auto].mean()
    require(tuple(round(v, 4) for v in (macro, coverage, accuracy)) == (0.7671, 0.7705, 0.9503),
            "Benchmark metrics changed")
    reasons = Counter(p.review_reason for p in predictions if p.routing_decision == "human_review")
    require(reasons == EXPECTED_REASONS, "Human-review breakdown changed")
    print("Test / auto / review / correct auto / incorrect auto:", *counts)
    print(f"Macro F1 {macro:.4f} / coverage {coverage:.2%} / routed accuracy {accuracy:.2%}")
    print("Reviews:", dict(reasons))


def verify():
    model, data, archive = map(verified_bytes, (MODEL, DATA, ARCHIVE))
    print("Verified all three artifact sizes and SHA-256 digests")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        pipeline = joblib.load(model)
    labels = pipeline.classes_
    require(len(labels) == 8, "Class count")
    test = reconstruct(data, labels)
    texts, truth = test[TEXT], test["product"].to_numpy()
    # Original batch path consumes already cleaned text. No deployment code here.
    scores = pipeline.decision_function(texts)
    require(scores.shape == (6609, 8) and np.isfinite(scores).all(), "Invalid score matrix")
    reference = reference_routes(labels, scores)
    require(np.array_equal(pipeline.predict(texts), reference["prediction"]),
            "Batch pipeline labels differ from Notebook 05 argmax")
    router = ComplaintRouter()
    predictions = [router.route(text) for text in texts]
    with np.load(archive, allow_pickle=False) as saved:
        check_records(predictions, reference, scores, truth, labels, saved)
    check_benchmark(predictions, truth, labels)
    print("PASS: frozen V1 parity")


if __name__ == "__main__":
    try:
        verify()
    except VerificationError as exc:
        sys.exit(f"FAIL: {exc}")
    except Exception as exc:
        sys.exit(f"FAIL: {type(exc).__name__} during verification (details suppressed)")
