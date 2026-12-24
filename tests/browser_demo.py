"""Optional local regression tests against the running synthetic demo.

Run python tests/browser_demo.py with Playwright and Chromium available.
Set CHROMIUM_PATH to use a local Chromium executable. No private data needed.
"""

import os
import unittest

from playwright.sync_api import expect, sync_playwright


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
        self.page.goto("http://localhost:8057/")

    def test_static_index_loads_assets_and_initial_prediction_at_root(self):
        root = "http://localhost:8057/"
        page = self.page
        responses = {}
        page.on("response", lambda response: responses.update({response.url: response.status}))
        with page.expect_response(root + "v1/route") as prediction:
            page.goto(root + "static/index.html")
        self.assertEqual(page.url, root)
        for path in ("static/styles.css", "static/app.js", "v1/examples", "v1/route"):
            self.assertEqual(responses.get(root + path), 200, path)
        expect(page.locator("#result")).to_be_visible()
        expect(page.locator("#category")).to_have_text(prediction.value.json()["predicted_category"])
        self.assertEqual(self.posts, [{"example_id": "mortgage_01"}])

    def test_initial_prediction_reset_and_manual_run(self):
        page = self.page
        with page.expect_response("**/v1/route") as response:
            self.open_demo()
        expect(page.locator("#category")).to_have_text(response.value.json()["predicted_category"])
        self.assertEqual(page.evaluate("window.scrollY"), 0)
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

    def test_failed_initial_prediction_can_be_retried(self):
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
        expect(page.locator("#empty-title")).to_have_text("Service unavailable")
        page.click("#run")
        expect(page.locator("#result")).to_be_visible()
        self.assertEqual(self.posts, [{"example_id": "mortgage_01"}])

    def test_stale_initial_prediction_cannot_replace_new_selection(self):
        page = self.page
        # Hold the first real response even if the app subsequently cancels it.
        page.add_init_script("""
            const fetchReal = window.fetch;
            window.fetch = async (path, options) => {
                if (path !== "v1/route") return fetchReal(path, options);
                window.fetch = fetchReal;
                const response = await fetchReal(path, {...options, signal: undefined});
                const data = await response.json();
                await new Promise(resolve => window.release = resolve);
                return Response.json(data);
            };
        """)
        self.open_demo()
        page.wait_for_function("typeof window.release === 'function'")
        expect(page.locator("#run")).to_be_disabled()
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


if __name__ == "__main__":
    unittest.main()
