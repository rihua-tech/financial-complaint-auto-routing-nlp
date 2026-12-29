from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
from unittest import TestCase, mock

import numpy as np

from scripts.verify_v1_parity import check_records, reference_routes, VerificationError
from src.inference import ComplaintRouter, Prediction
from src.routing_rules import route_from_scores


class ParityTests(TestCase):
    def test_serving_matches_reference_on_ties_and_locked_boundaries(self):
        labels = ["z", "a", "b"]
        scores = np.array([
            [1., 0., 1.], [-1., 0., 0.], [1., 1., 1.],
            [-.65, -1., .08], [np.nextafter(.08, 0), -1., -2.],
            [.73, 0., -1.], [np.nextafter(.73, 0), 0., -1.],
        ])
        ref = reference_routes(labels, scores)
        for i, row in enumerate(scores):
            with self.subTest(row=i):
                result = route_from_scores(labels, row, min_top_score=.08, min_score_margin=.73)
                self.assertEqual(result["predicted_label"], ref["prediction"][i])
                for key in ("top_score", "second_score", "score_margin", "routing_decision", "review_reason"):
                    self.assertEqual(result[key], ref[key][i])

    def test_notebook_thresholds_and_review_reasons(self):
        scores = np.array([
            [-.65, -1., .08],   # Both exactly at the inclusive minimum.
            [.079999, -.8, -1.],
            [-1., .08, -.649999],
            [.01, -.2, .07],
        ])
        ref = reference_routes(["z", "a", "b"], scores)
        self.assertEqual(ref["prediction"].tolist(), ["b", "z", "a", "b"])
        self.assertEqual(ref["top_score"][0], .08)
        self.assertEqual(ref["second_score"][0], -.65)
        self.assertEqual(ref["score_margin"][0], .73)
        self.assertEqual(ref["threshold checks"].tolist(),
                         [[True, True], [False, True], [True, False], [False, False]])
        self.assertEqual(ref["routing_decision"].tolist(), ["auto_route"] + ["human_review"] * 3)
        self.assertEqual(ref["review_reason"].tolist(), [
            None, "low_top_score", "low_score_margin", "low_top_score_and_low_score_margin",
        ])

    def test_notebook_ties_use_first_maximum_and_require_review(self):
        ref = reference_routes(["z", "a", "b"], np.array([[1., 0., 1.], [-1., 0., 0.]]))
        self.assertEqual(ref["prediction"].tolist(), ["z", "a"])
        self.assertEqual(ref["score_margin"].tolist(), [0., 0.])
        self.assertEqual(ref["routing_decision"].tolist(), ["human_review"] * 2)
        self.assertEqual(ref["review_reason"].tolist(), ["tied_top_scores"] * 2)

    def test_wrong_serving_decision_detected_even_if_archive_agrees_with_it(self):
        labels = ["a", "b"]
        scores = np.array([[.5, .25]])
        pipeline = mock.Mock(classes_=labels)
        pipeline.decision_function.return_value = scores
        wrong = dict(predicted_label="a", top_score=.5, second_score=.25, score_margin=.25,
                     routing_decision="auto_route", review_reason=None)
        with mock.patch("src.inference.load_pipeline", return_value=pipeline), \
                mock.patch("src.inference.route_from_scores", return_value=wrong) as serve:
            prediction = ComplaintRouter().route("fixture")
            ref = reference_routes(labels, scores)
            serve.assert_called_once()
        saved = {
            "true_labels": [0], "v1_predicted_labels": [0], "v1_decision_scores": scores,
            "v1_top_score": [.5], "v1_score_margin": [.25], "v1_auto_route": [True],
        }
        with redirect_stdout(StringIO()) as output, self.assertRaises(VerificationError):
            check_records([prediction], ref, scores, ["a"], labels, saved)
        self.assertIn("routing_decision mismatches: 1", output.getvalue())
        self.assertIn("review_reason mismatches: 1", output.getvalue())
        self.assertIn("v1_auto_route mismatches: 0", output.getvalue())

    def test_equal_totals_do_not_imply_parity(self):
        auto = Prediction("a", "auto_route", None, 1., 0., 1., (1., 0.), True, True)
        review = Prediction("b", "human_review", "low_score_margin", .5, .25, .25, (.25, .5), True, False)
        scores = np.array([auto.scores, review.scores])
        ref = reference_routes(["a", "b"], scores)
        saved = {
            "true_labels": [0, 0], "v1_predicted_labels": [0, 1],
            "v1_decision_scores": scores.astype(np.float32), "v1_top_score": [1., .5],
            "v1_score_margin": [1., .25], "v1_auto_route": [True, False],
        }

        def check(rows):
            with redirect_stdout(StringIO()):
                check_records(rows, ref, scores, ["a", "a"], ["a", "b"], saved)

        check([auto, review])
        # Both true labels are a. Swapping still gives one correct auto and one review.
        with self.assertRaises(VerificationError):
            check([review, auto])
        with self.assertRaises(VerificationError):
            check([auto, replace(review, review_reason="low_top_score")])
        with self.assertRaises(VerificationError):
            check([replace(auto, scores=(1., 1e-9)), review])
        with self.assertRaises(VerificationError):
            check([auto, replace(review, margin_passed=True)])
        saved["v1_auto_route"] = [False, True]
        with self.assertRaises(VerificationError):
            check([auto, review])
