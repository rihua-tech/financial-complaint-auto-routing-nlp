from contextlib import redirect_stderr, redirect_stdout
import io
import json
from unittest import TestCase, mock

from fastapi.testclient import TestClient

from app.examples import EXAMPLES
from app.main import app, MAX_BODY
from src.inference import MODEL_VERSION, V1_CLASSES


class DemoTests(TestCase):
    def setUp(self):
        self.pipeline = mock.Mock(classes_=V1_CLASSES)
        self.loader = self.enterContext(mock.patch("src.inference.load_pipeline", return_value=self.pipeline))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.client = self.enterContext(TestClient(app))

    def post(self, **fields):
        return self.client.post("/v1/route", json=fields)

    def assert_security_headers(self, response, status):
        self.assertEqual(response.status_code, status)
        # DemoGuard applies this policy to every HTTP response, including static files.
        expected = {
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; "
                                       "frame-ancestors 'none'; form-action 'none'",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
            "Cache-Control": "no-store",
        }
        for name, value in expected.items():
            self.assertEqual(response.headers.get(name), value, name)
        self.assertNotIn("access-control-allow-origin", response.headers)
        self.assertNotIn("strict-transport-security", response.headers)

    def test_security_headers_on_success_and_missing_endpoints(self):
        self.pipeline.decision_function.return_value = [[1] + [-1] * 7]
        self.assert_security_headers(self.post(example_id="mortgage_01"), 200)
        for path in ("/health", "/v1/examples", "/openapi.json", "/", "/static/app.js",
                     "/static/styles.css", "/static/InterVariable.woff2"):
            with self.subTest(path=path):
                self.assert_security_headers(self.client.get(path), 200)
        self.assert_security_headers(self.client.get("/missing"), 404)

    def test_static_index_redirects_once_to_root(self):
        page = self.client.get("/static/index.html", follow_redirects=True)
        self.assertEqual(len(page.history), 1)
        redirect = page.history[0]
        self.assert_security_headers(redirect, 307)
        self.assertEqual(redirect.headers["location"], "/")
        self.assert_security_headers(page, 200)
        self.assertEqual(page.url.path, "/")
        self.assertEqual(page.content, self.client.get("/", follow_redirects=False).content)

    def test_security_headers_on_rejected_requests(self):
        path = "/v1/route"
        self.assert_security_headers(self.post(example_id="unknown"), 422)
        self.assert_security_headers(self.post(text="unsupported"), 422)
        self.assert_security_headers(self.client.post(path, content=b"x", headers={
            "content-type": "text/plain",
        }), 415)
        for body, status in ((b"{", 400), (b"x" * 513, 413), (iter([b"x" * 512, b"x"]), 413)):
            with self.subTest(status=status, body_type=type(body).__name__):
                response = self.client.post(path, content=body, headers={"content-type": "application/json"})
                self.assert_security_headers(response, status)
        self.pipeline.decision_function.assert_not_called()

    def test_static_health_and_catalog(self):
        self.assertEqual(self.client.get("/health").json()["status"], "ok")
        page = self.client.get("/")
        self.assertIn("Financial Complaint Router", page.text)
        self.assertNotIn("<textarea", page.text)
        self.assertIn("frame-ancestors 'none'", page.headers["content-security-policy"])
        self.assertNotIn("access-control-allow-origin", page.headers)
        for filename in ("app.js", "styles.css", "InterVariable.woff2"):
            self.assertEqual(self.client.get("/static/" + filename).status_code, 200)
        examples = self.client.get("/v1/examples").json()
        self.assertEqual([x["example_id"] for x in examples], list(EXAMPLES))
        self.assertTrue(8 <= len(examples) <= 12)
        self.assertEqual(self.client.get("/models/best_tfidf_classifier.joblib").status_code, 404)
        self.loader.assert_called_once()

    def test_both_outcomes_fresh_inference_and_minimal_logging(self):
        self.pipeline.decision_function.side_effect = [
            [[1] + [-1] * 7], [[.1, .09] + [-1] * 6],
        ]
        first = self.post(example_id="mortgage_01").json()
        second = self.post(example_id="mortgage_01").json()
        self.assertEqual(first["routing_decision"], "auto_route")
        self.assertTrue(first["margin_passed"])
        self.assertNotIn("scores", first)
        self.assertEqual(second["routing_decision"], "human_review")
        self.assertEqual(second["review_reason"], "low_score_margin")
        self.assertTrue(second["top_passed"])
        self.assertFalse(second["margin_passed"])
        self.pipeline.decision_function.assert_called_with([EXAMPLES["mortgage_01"][1]])
        self.loader.assert_called_once()
        logs = self.output.getvalue().splitlines()
        self.assertEqual(len(logs), 2)
        for line in logs:
            self.assertEqual(set(json.loads(line)), {"event", "status", "outcome", "latency_ms", "model_version"})
            self.assertNotIn("mortgage", line.lower())

    def test_only_known_ids(self):
        for fields in ({}, {"narrative": "canary"}, {"example_id": "canary"},
                       {"example_id": "mortgage_01", "text": "canary"}, {"example_id": 1},
                       {"example_id": "mortgage_01 "}, {"example_id": None}):
            response = self.post(**fields)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("canary", response.text)
        self.assertEqual(self.client.post("/v1/route?text=canary").status_code, 400)
        self.pipeline.decision_function.assert_not_called()
        self.assertNotIn("canary", self.output.getvalue())

    def test_request_boundaries(self):
        headers = {"content-type": "application/json"}
        for body, status in (
            (b'{"canary":', 400),
            (b'{"example_id":"canary","example_id":"mortgage_01"}', 400),
            (b" " * (MAX_BODY + 1), 413),
            (iter([b" " * MAX_BODY, b"x"]), 413),
        ):
            response = self.client.post("/v1/route", content=body, headers=headers)
            self.assertEqual(response.status_code, status)
            self.assertNotIn("canary", response.text)
        self.assertEqual(self.client.post("/v1/route", content=b"canary").status_code, 415)
        self.pipeline.decision_function.assert_not_called()

    def test_internal_failures_are_private(self):
        self.pipeline.decision_function.side_effect = ValueError("canary")
        response = self.post(example_id="mortgage_01")
        self.assert_security_headers(response, 500)
        self.assertNotIn("canary", response.text + self.output.getvalue())
        self.assertEqual(json.loads(self.output.getvalue())["status"], 500)

    def test_single_sanitized_error_event(self):
        sentinel = "private_canary_955ac617"
        self.pipeline.decision_function.side_effect = RuntimeError(sentinel + EXAMPLES["mortgage_01"][1])
        with redirect_stderr(io.StringIO()) as stderr:
            response = self.post(example_id="mortgage_01")
        self.assert_security_headers(response, 500)
        self.assertEqual(response.json(), {"detail": "Prediction unavailable. Please retry."})
        logs = self.output.getvalue()
        self.assertNotIn(sentinel, logs + stderr.getvalue() + response.text)
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(len(logs.splitlines()), 1)
        self.assertEqual(json.loads(logs), {
            "severity": "ERROR", "event": "prediction_error", "status": 500,
            "exception_type": "RuntimeError", "model_version": MODEL_VERSION,
        })

    def test_untrusted_exception_name_is_suppressed(self):
        custom_error = type("sensitive_name_788bf3", (Exception,), {})
        self.pipeline.decision_function.side_effect = custom_error()
        response = self.post(example_id="mortgage_01")
        self.assertEqual(response.status_code, 500)
        self.assertNotIn(custom_error.__name__, self.output.getvalue() + response.text)
        self.assertEqual(json.loads(self.output.getvalue())["exception_type"], "Exception")
