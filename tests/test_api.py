from concurrent.futures import ThreadPoolExecutor
import asyncio
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from unittest import TestCase, mock

from fastapi.testclient import TestClient
from starlette.requests import ClientDisconnect

from app.examples import EXAMPLES
from app.main import app, DemoGuard, MAX_BODY, RequestLimits
from src.inference import MODEL_VERSION, V1_CLASSES


class DemoTests(TestCase):
    def setUp(self):
        self.pipeline = mock.Mock(classes_=V1_CLASSES)
        self.loader = self.enterContext(mock.patch("src.inference.load_pipeline", return_value=self.pipeline))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.client = self.enterContext(TestClient(app))

    def post(self, **fields):
        return self.client.post("/v1/route", json=fields)

    def assert_security_headers(self, response, status, cache="no-store"):
        self.assertEqual(response.status_code, status)
        # DemoGuard applies this policy to every HTTP response, including static files.
        expected = {
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; "
                                       "frame-ancestors 'none'; form-action 'none'",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
            "Cache-Control": cache,
        }
        for name, value in expected.items():
            self.assertEqual(response.headers.get(name), value, name)
        self.assertNotIn("access-control-allow-origin", response.headers)
        self.assertNotIn("strict-transport-security", response.headers)

    def test_security_headers_on_success_and_missing_endpoints(self):
        self.pipeline.decision_function.return_value = [[1] + [-1] * 7]
        self.assert_security_headers(self.post(example_id="mortgage_01"), 200)
        for path in ("/health", "/v1/examples", "/openapi.json", "/"):
            with self.subTest(path=path):
                self.assert_security_headers(self.client.get(path), 200)
        self.assert_security_headers(self.client.get("/missing"), 404)

    def test_assets_revalidate_but_errors_and_html_are_not_stored(self):
        for file in ("app.js", "styles.css", "InterVariable.woff2", "OFL.txt"):
            with self.subTest(file=file):
                url = "/static/" + file
                response = self.client.get(url)
                self.assert_security_headers(response, 200, "private, no-cache")
                validated = self.client.get(url, headers={"If-None-Match": response.headers["etag"]})
                self.assert_security_headers(validated, 304, "private, no-cache")
                self.assertFalse(validated.content)
        self.assert_security_headers(self.client.get("/static/app.js?ref=canary"), 400)
        self.assert_security_headers(self.client.get("/static/missing.js"), 404)
        for prefix in ("/models/", "/static/"):
            self.assert_security_headers(self.client.get(prefix + "best_tfidf_classifier.joblib"), 404)

    def test_shared_links_only_ignore_queries_on_homepage(self):
        home = self.client.get("/")
        for query in ("trk=canary", "utm_source=linkedin&utm_campaign=canary", "ref=canary&example_id=card_01"):
            shared = self.client.get("/?" + query)
            self.assert_security_headers(shared, 200)
            self.assertEqual(shared.content, home.content)
            self.assertNotIn("canary", shared.text)
        for path in ("/health", "/openapi.json", "/v1/examples"):
            self.assert_security_headers(self.client.get(path + "?ref=canary"), 400)
        self.assert_security_headers(self.client.post("/v1/route?ref=canary", json={"example_id": "card_01"}), 400)
        self.pipeline.decision_function.assert_not_called()
        self.assertEqual(self.output.getvalue(), "")

    def test_prediction_budget_is_shared_across_forwarded_headers(self):
        clock = mock.Mock(return_value=0.0)
        limits = app.state.limits = RequestLimits(clock)
        self.pipeline.decision_function.return_value = [[1] + [-1] * 7]
        for _ in range(59):
            self.assertEqual(limits.retry_after("POST"), 0)
        self.assert_security_headers(self.post(example_id="card_01"), 200)
        before = self.output.getvalue()
        for now, retry in ((0, "60"), (4.25, "56"), (59.99, "1")):
            clock.return_value = now
            response = self.client.post("/v1/route", json={"example_id": "card_01"},
                                        headers={"X-Forwarded-For": "192.0.2." + retry})
            self.assert_security_headers(response, 429)
            self.assertEqual(response.headers["Retry-After"], retry)
        self.assertEqual(self.output.getvalue(), before)
        self.pipeline.decision_function.assert_called_once()
        self.assert_security_headers(self.client.get("/"), 200)
        clock.return_value = 60
        self.assert_security_headers(self.post(example_id="card_01"), 200)
        self.assertEqual(len(limits.posts), 1)

    def test_aggregate_limit_and_health_exemption(self):
        clock = mock.Mock(return_value=0.0)
        limits = app.state.limits = RequestLimits(clock)
        for _ in range(599):
            self.assertEqual(limits.retry_after("GET"), 0)
        self.assert_security_headers(self.client.get("/v1/examples"), 200)
        self.assert_security_headers(self.client.get("/health"), 200)
        self.assert_security_headers(self.client.get("/static/app.js"), 429)
        self.assert_security_headers(self.post(example_id="mortgage_01"), 429)
        self.assertEqual(len(limits.posts), 0)
        clock.return_value = 61
        self.assert_security_headers(self.client.get("/v1/examples"), 200)
        self.assertEqual(len(limits.requests), 1)
        self.pipeline.decision_function.assert_not_called()
        self.assertEqual(self.output.getvalue(), "")

    def test_only_plain_health_bypasses_the_rolling_window(self):
        clock = mock.Mock(return_value=0.0)
        limits = app.state.limits = RequestLimits(clock)
        for _ in range(599):
            self.assertEqual(limits.retry_after("GET"), 0)
        self.assert_security_headers(self.client.get("/health"), 200)
        self.assert_security_headers(self.client.get("/health?x=1"), 400)
        for now, remaining in ((0, "60"), (31.5, "29"), (59.9, "1")):
            clock.return_value = now
            self.assert_security_headers(self.client.get("/health"), 200)
            rejected = self.client.get("/health?x=1")
            self.assert_security_headers(rejected, 429)
            self.assertEqual(rejected.headers["Retry-After"], remaining)
        clock.return_value = 60
        self.assert_security_headers(self.client.get("/health?x=1"), 400)
        self.assertEqual(list(limits.requests), [60])
        self.assertEqual(self.output.getvalue(), "")

    def test_busy_homepage_is_self_contained_and_api_stays_json(self):
        clock = mock.Mock(return_value=0.0)
        limits = app.state.limits = RequestLimits(clock)
        for _ in range(600):
            self.assertEqual(limits.retry_after("GET"), 0)
        for now, delay, guidance in ((0, "60", "60 seconds"), (59.5, "1", "1 second")):
            clock.return_value = now
            home = self.client.get("/?utm_source=canary")
            self.assert_security_headers(home, 429)
            self.assertEqual(home.headers["Retry-After"], delay)
            self.assertTrue(home.headers["content-type"].startswith("text/html"))
            for text in ('<html lang="en">', "<title>", "<main>", "<h1>", guidance, 'href="/"'):
                self.assertIn(text, home.text)
            for text in ("canary", "utm_source", "<script", "<link", "src=", "http-equiv"):
                self.assertNotIn(text, home.text)
            for api in (self.client.get("/v1/examples"), self.post(example_id="card_01")):
                self.assert_security_headers(api, 429)
                self.assertEqual(api.headers["Retry-After"], delay)
                self.assertEqual(api.headers["content-type"], "application/json")
                self.assertEqual(api.json(), {"detail": "Too many requests. Please try again shortly."})
        self.pipeline.decision_function.assert_not_called()
        self.assertEqual(self.output.getvalue(), "")

    def test_rejected_input_counts_and_only_expired_slots_reopen(self):
        clock = mock.Mock(return_value=0.0)
        limits = app.state.limits = RequestLimits(clock)
        self.assert_security_headers(self.post(text="canary"), 422)
        clock.return_value = 10
        for _ in range(59):
            self.assertEqual(limits.retry_after("POST"), 0)
        self.assert_security_headers(self.post(example_id="card_01"), 429)
        clock.return_value = 60
        self.assert_security_headers(self.post(example_id="unknown"), 422)
        response = self.post(example_id="card_01")
        self.assert_security_headers(response, 429)
        self.assertEqual(response.headers["Retry-After"], "10")
        self.pipeline.decision_function.assert_not_called()
        self.assertEqual(self.output.getvalue(), "")

    def test_concurrent_admissions_are_bounded(self):
        limits = RequestLimits(lambda: 0.0)
        with ThreadPoolExecutor(max_workers=8) as pool:
            waits = list(pool.map(limits.retry_after, ["POST"] * 100))
        self.assertEqual(waits.count(0), 60)
        self.assertEqual(waits.count(60), 40)
        self.assertEqual(len(limits.requests), 60)

    def test_mixed_concurrent_admissions_share_the_last_aggregate_slot(self):
        limits = RequestLimits(lambda: 0.0)
        for _ in range(599):
            self.assertEqual(limits.retry_after("GET"), 0)
        methods = ["GET", "POST"] * 8
        with ThreadPoolExecutor(max_workers=4) as pool:
            waits = list(pool.map(limits.retry_after, methods))
        self.assertEqual(waits.count(0), 1)
        self.assertEqual(waits.count(60), len(methods) - 1)
        self.assertEqual(len(limits.posts), int(methods[waits.index(0)] == "POST"))

    def test_disconnect_during_body_read_is_silent(self):
        receive = mock.AsyncMock(side_effect=[
            {"type": "http.request", "body": b"canary", "more_body": True},
            {"type": "http.disconnect"},
        ])
        scope = {"type": "http", "app": app, "path": "/v1/route", "method": "POST",
                 "query_string": b"", "headers": [(b"content-type", b"application/json")]}
        downstream, send = mock.AsyncMock(), mock.AsyncMock()
        with redirect_stderr(io.StringIO()) as stderr:
            asyncio.run(DemoGuard(downstream)(scope, receive, send))
        downstream.assert_not_awaited()
        send.assert_not_awaited()
        self.assertEqual(self.output.getvalue() + stderr.getvalue(), "")

    def test_no_second_response_after_headers(self):
        scope = {"type": "http", "app": app, "path": "/", "method": "GET", "query_string": b""}
        for failure in (ClientDisconnect("canary"), RuntimeError("canary")):
            async def downstream(scope, receive, send):
                await send({"type": "http.response.start", "status": 200, "headers": []})
                raise failure

            send = mock.AsyncMock()
            with redirect_stdout(io.StringIO()) as logs:
                asyncio.run(DemoGuard(downstream)(scope, mock.AsyncMock(), send))
            send.assert_awaited_once()
            self.assertEqual(send.await_args.args[0]["status"], 200)
            if isinstance(failure, ClientDisconnect):
                self.assertEqual(logs.getvalue(), "")
            else:
                self.assertEqual(json.loads(logs.getvalue())["event"], "request_error")
                self.assertNotIn("canary", logs.getvalue())

    def test_unexpected_request_error_is_sanitized(self):
        sentinel = "private_canary_201"
        with mock.patch("app.main.FileResponse", side_effect=ValueError(sentinel)), \
                redirect_stderr(io.StringIO()) as stderr:
            response = self.client.get("/?ref=" + sentinel, headers={"Authorization": "Bearer " + sentinel})
        self.assert_security_headers(response, 500)
        self.assertEqual(response.json(), {"detail": "Service unavailable. Please retry."})
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(json.loads(self.output.getvalue()), {
            "severity": "ERROR", "event": "request_error", "status": 500,
            "exception_type": "ValueError", "model_version": MODEL_VERSION,
        })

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
