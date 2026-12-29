"""Optional local regression tests against the running synthetic demo.

Run python tests/browser_demo.py with Playwright and Chromium available.
Set CHROMIUM_PATH to use a local Chromium executable and DEMO_PORT for a candidate.
"""

import os
import unittest

from playwright.sync_api import expect, sync_playwright

ROOT = f"http://127.0.0.1:{int(os.getenv('DEMO_PORT', '8057'))}/"


class DemoBrowserTests(unittest.TestCase):
    def setUp(self):
        playwright = self.enterContext(sync_playwright())
        browser = playwright.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        self.addCleanup(browser.close)
        self.page = browser.new_page(viewport={"width": 390, "height": 760}, reduced_motion="reduce")
        self.page.set_default_timeout(5000)
        self.posts = []
        self.page.on("request", self.record_prediction)

    def record_prediction(self, request):
        if request.url.endswith("/v1/route"):
            self.posts.append(request.post_data_json)

    def open_demo(self):
        self.page.goto(ROOT)
        expect(self.page.locator("#example")).to_be_enabled()
        expect(self.page.locator("#empty-title")).to_have_text("Ready to predict")
        self.assertEqual(self.posts, [])

    def test_static_index_loads_assets_and_first_prediction_at_root(self):
        root = ROOT
        page = self.page
        responses = {}
        page.on("response", lambda response: responses.update({response.url: response.status}))
        page.goto(root + "static/index.html")
        expect(page.locator("#example")).to_be_enabled()
        self.assertEqual(self.posts, [])
        self.assertEqual(page.url, root)
        with page.expect_response(root + "v1/route") as prediction:
            page.click("#run")
        for path in ("static/styles.css", "static/app.js", "v1/examples", "v1/route"):
            self.assertEqual(responses.get(root + path), 200, path)
        expect(page.locator("#result")).to_be_visible()
        expect(page.locator("#category")).to_have_text(prediction.value.json()["predicted_category"])
        self.assertEqual(self.posts, [{"example_id": "mortgage_01"}])

    def test_first_prediction_reset_and_manual_run(self):
        page = self.page
        self.open_demo()
        self.assertEqual(page.evaluate("window.scrollY"), 0)
        with page.expect_response("**/v1/route") as response:
            page.click("#run")
        expect(page.locator("#category")).to_have_text(response.value.json()["predicted_category"])
        expect(page.locator("#example")).to_have_value("mortgage_01")
        page.select_option("#example", "dispute_01")
        expect(page.locator("#result")).to_be_hidden()
        page.click("#run")
        expect(page.locator("#result")).to_be_visible()
        expect(page.locator("#decision")).to_be_in_viewport()
        page.click("#reset")
        expect(page.locator("#example")).to_have_value("mortgage_01")
        expect(page.locator("#empty-title")).to_have_text("Ready to predict")
        expect(page.locator("#result")).to_be_hidden()
        self.assertEqual(self.posts, [{"example_id": "mortgage_01"}, {"example_id": "dispute_01"}])

    def test_failed_first_prediction_can_be_retried(self):
        page = self.page
        page.add_init_script("""
            const fetchReal = window.fetch;
            window.fetch = (path, options) => {
                if (path === "v1/route") {
                    window.fetch = fetchReal;
                    return Promise.reject(new Error("offline"));
                }
                return fetchReal(path, options);
            };
        """)
        self.open_demo()
        page.click("#run")
        expect(page.locator("#empty-title")).to_have_text("Service unavailable")
        page.click("#run")
        expect(page.locator("#result")).to_be_visible()
        self.assertEqual(self.posts, [{"example_id": "mortgage_01"}])

    def test_stale_first_prediction_cannot_replace_new_selection(self):
        page = self.page
        # Hold the first real response even if the app subsequently cancels it.
        page.add_init_script("""
            const fetchReal = window.fetch;
            window.fetch = async (path, options) => {
                if (path !== "v1/route") return fetchReal(path, options);
                window.fetch = fetchReal;
                const response = await fetchReal(path, {...options, signal: undefined});
                const data = await response.json();
                await new Promise(resolve => {
                    window.release = resolve;
                    document.body.dataset.responseHeld = "true";
                });
                return Response.json(data);
            };
        """)
        self.open_demo()
        page.click("#run")
        expect(page.locator("body")).to_have_attribute("data-response-held", "true")
        expect(page.locator("#run")).to_be_disabled()
        expect(page.locator("#empty-title")).to_have_text("Running prediction…")
        page.evaluate("document.getElementById('run').click()")
        self.assertEqual(len(self.posts), 1)
        page.select_option("#example", "card_01")
        with page.expect_response("**/v1/route") as response:
            page.click("#run")
        category = response.value.json()["predicted_category"]
        expect(page.locator("#category")).to_have_text(category)
        page.evaluate("window.release()")
        page.evaluate("new Promise(resolve => requestAnimationFrame(() => resolve()))")
        self.assertEqual(page.inner_text("#category"), category)
        self.assertEqual(len(self.posts), 2)

    def test_performance_and_disclosure(self):
        page = self.page
        self.open_demo()
        page.click("#run")
        expect(page.locator("#result")).to_be_visible()
        table = page.get_by_role("table", name="Model performance")
        values = ["6,609", "77.05%", "95.03%", "30,156", "72.51%", "92.03%"]
        expect(table.get_by_role("cell")).to_have_count(len(values))
        for cell, value in zip(table.get_by_role("cell").all(), values, strict=True):
            expect(cell).to_have_accessible_name(value)
        disclosure = page.locator("details p").first
        expect(disclosure).to_be_hidden()
        page.locator("summary").press("Enter")
        expect(disclosure).to_contain_text("8.26% vs. 7.97%")
        page.locator("summary").press("Space")
        expect(disclosure).to_be_hidden()

    def test_shared_link_privacy_theme_and_keyboard(self):
        page = self.page
        page.goto(ROOT + "?utm_source=linkedin&trk=canary&example_id=card_01")
        expect(page.locator("#example")).to_have_value("mortgage_01")
        expect(page.locator("#text")).not_to_be_empty()
        expect(page.locator("body")).not_to_contain_text("canary")
        expect(page.locator(".disclaimer")).to_contain_text("Not intended for real complaint handling.")
        expect(page.locator(".disclaimer")).to_contain_text("Please do not submit personal or financial information.")
        expect(page.locator(".disclaimer")).to_contain_text("standard request metadata")
        self.assertEqual(self.posts, [])
        for width, theme in [(360, "true"), (1280, "false")]:
            page.set_viewport_size({"width": width, "height": 800})
            page.locator("#theme").press("Enter")
            expect(page.locator("#theme")).to_have_attribute("aria-pressed", theme)
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.locator("#run").press("Enter")
        expect(page.locator("#result")).to_be_visible()
        expect(page.locator("#run")).to_be_focused()
        self.assertEqual(self.posts, [{"example_id": "mortgage_01"}])

    def test_catalog_failure_and_retry(self):
        page = self.page
        page.route("**/v1/examples", lambda route: route.fulfill(status=503), times=1)
        page.goto(ROOT)
        expect(page.locator("#empty-title")).to_have_text("Service unavailable")
        expect(page.locator("#run")).to_have_text("Retry loading")
        page.click("#run")
        expect(page.locator("#example")).to_be_enabled()
        expect(page.locator("#empty-title")).to_have_text("Ready to predict")
        self.assertEqual(self.posts, [])

    def test_rate_limit_wait_survives_selection_and_requires_manual_retry(self):
        page = self.page
        page.clock.install()
        self.open_demo()
        page.route("**/v1/route", lambda route: route.fulfill(
            status=429, headers={"Retry-After": "20"}), times=1)
        page.click("#run")
        expect(page.locator("#announcement")).to_contain_text("20 seconds")
        page.select_option("#example", "card_01")
        expect(page.locator("#run")).to_be_disabled()
        page.clock.fast_forward(21000)
        expect(page.locator("#run")).to_be_enabled()
        self.assertEqual(len(self.posts), 1)
        page.click("#run")
        expect(page.locator("#category")).to_have_text("Credit card")
        self.assertEqual(len(self.posts), 2)

    def start_keyboard_cooldown(self):
        page = self.page
        page.clock.install()
        self.open_demo()
        page.route("**/v1/route", lambda route: route.fulfill(
            status=429, headers={"Retry-After": "20"}), times=1)
        page.locator("#run").press("Enter")
        expect(page.locator("#announcement")).to_contain_text("20 seconds")
        expect(page.locator("#run")).to_be_disabled()

    def test_cooldown_restores_keyboard_focus_without_resubmitting(self):
        self.start_keyboard_cooldown()
        page = self.page
        page.clock.fast_forward(21000)
        expect(page.locator("#run")).to_be_focused()
        expect(page.locator("#run")).to_have_text("Run prediction")
        self.assertEqual(len(self.posts), 1)
        page.keyboard.press("Enter")
        expect(page.locator("#result")).to_be_visible()
        self.assertEqual(len(self.posts), 2)

    def test_cooldown_preserves_focus_moved_to_another_control(self):
        self.start_keyboard_cooldown()
        page = self.page
        page.locator("#theme").press("Space")
        expect(page.locator("#theme")).to_be_focused()
        page.clock.fast_forward(21000)
        expect(page.locator("#run")).to_be_enabled()
        expect(page.locator("#theme")).to_be_focused()
        self.assertEqual(len(self.posts), 1)

    def test_slow_prediction_then_timeout_can_be_retried(self):
        page = self.page
        page.clock.install()
        page.add_init_script("""
            const real = window.fetch;
            window.fetch = (path, options) => {
                if (path !== "v1/route") return real(path, options);
                window.fetch = real;
                return new Promise((resolve, reject) => options.signal.addEventListener("abort", reject));
            };
        """)
        self.open_demo()
        page.click("#run")
        page.clock.fast_forward(5000)
        expect(page.locator("#hint")).to_contain_text("first request")
        page.clock.fast_forward(26000)
        expect(page.locator("#empty-title")).to_have_text("Service unavailable")
        page.click("#run")
        expect(page.locator("#result")).to_be_visible()


if __name__ == "__main__":
    unittest.main()
