"""Offline unit checks. Only the fixture below learns from synthetic data."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
import warnings

import numpy as np
from sklearn.exceptions import InconsistentVersionWarning
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC

from src import inference as service
from src.routing_rules import route_from_scores
from src.text_cleaning import clean_complaint_text


def fixture():
    words = "checking card report debt transfer mortgage student vehicle".split()
    texts = [f"{word} {word} {suffix}" for word in words for suffix in ("issue", "problem")]
    classifier = Pipeline([
        ("tfidf", TfidfVectorizer()),
        ("classifier", LinearSVC(C=100, random_state=42)),
    ])
    return classifier.fit(texts, np.repeat(service.V1_CLASSES, 2))


class FrozenTests(TestCase):
    def test_notebook_cleaning(self):
        self.assertEqual(clean_complaint_text(" See HTTPS://x.co/a \n\t www.bank.com  My CARD, closed! "), "See My CARD, closed!")
        self.assertEqual(clean_complaint_text(" \twww.example.org\n  "), "")
        self.assertEqual(clean_complaint_text("A\u2003B: it's $10."), "A B: it's $10.")

    def test_missing_wrong_size_and_wrong_hash_never_unpickle(self):
        with TemporaryDirectory() as tmp, mock.patch.object(service.joblib, "load") as load:
            path = Path(tmp) / "fake"
            with self.assertRaisesRegex(RuntimeError, "missing"):
                service.ComplaintRouter(path)
            path.write_bytes(b"bad")
            with self.assertRaisesRegex(RuntimeError, "size"):
                service.ComplaintRouter(path)
            path.write_bytes(bytes(service.MODEL_BYTES))
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                service.ComplaintRouter(path)
            load.assert_not_called()

    def test_verified_bytes_and_warning(self):
        def incompatible(data):
            self.assertEqual(data.read(), b"fixture")
            warnings.warn(InconsistentVersionWarning(
                estimator_name="fixture", current_sklearn_version="1", original_sklearn_version="0"
            ))

        with TemporaryDirectory() as tmp, mock.patch.multiple(
            service, MODEL_BYTES=7, MODEL_SHA256=sha256(b"fixture").hexdigest()
        ), mock.patch.object(service.joblib, "load", side_effect=incompatible):
            path = Path(tmp) / "fake"
            path.write_bytes(b"fixture")
            with self.assertRaisesRegex(RuntimeError, "Incompatible"):
                service.ComplaintRouter(path)

    def test_pipeline_checks(self):
        model = fixture()
        with self.assertRaisesRegex(RuntimeError, "dimensions"):
            service.validate_pipeline(model)
        for invalid in (None, Pipeline([("wrong", LinearSVC())]),
                        Pipeline([("tfidf", LinearSVC()), ("classifier", LinearSVC())])):
            with self.assertRaises(RuntimeError):
                service.validate_pipeline(invalid)
        with mock.patch.object(service, "FEATURES", len(model[0].vocabulary_)):
            service.validate_pipeline(model)
            model[1].classes_ = model[1].classes_[::-1]
            with self.assertRaisesRegex(RuntimeError, "order"):
                service.validate_pipeline(model)

    def test_unknown_vocabulary_keeps_intercepts_and_locked_review(self):
        pipeline = fixture()
        with mock.patch.object(service, "load_pipeline", return_value=pipeline):
            router = service.ComplaintRouter()
        prediction = router.route("zzzqqq")
        scores = pipeline.decision_function(["zzzqqq"])[0]
        expected = route_from_scores(pipeline.classes_, scores, min_top_score=.08, min_score_margin=.73)
        self.assertEqual(prediction.scores, tuple(scores))
        self.assertEqual(prediction.review_reason, expected["review_reason"])
        self.assertEqual(prediction.predicted_category, expected["predicted_label"])
        self.assertEqual(prediction.routing_decision, expected["routing_decision"])

    def test_exact_and_near_thresholds(self):
        pipeline = mock.Mock(classes_=service.V1_CLASSES)
        with mock.patch.object(service, "load_pipeline", return_value=pipeline):
            router = service.ComplaintRouter()
        for top, second, passed, margin in (
            (.08, -.65, True, True), (.079999, -.8, False, True),
            (.08, -.649999, True, False), (.08, .08, True, False),
        ):
            pipeline.decision_function.return_value = [[top, second] + [-2] * 6]
            result = router.route("fixture")
            self.assertEqual((result.top_passed, result.margin_passed), (passed, margin))
            self.assertEqual(result.routing_decision, "auto_route" if passed and margin else "human_review")
