"""Real-browser acceptance. Run from repo root:
  python tests/test_dde_workspace_browser.py
  SE_DDE_BASE=https://structurevidence.org python tests/test_dde_workspace_browser.py
Requires Playwright and a working Chromium. Does not send feedback or open email.
"""
import functools
import http.server
import json
import os
from pathlib import Path
import threading
from playwright.sync_api import sync_playwright, expect

root = Path(__file__).resolve().parents[1]
base = os.environ.get("SE_DDE_BASE")
server = None
if not base:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(http.server.SimpleHTTPRequestHandler, directory=root))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
try:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in (1280, 390):
            context = browser.new_context(viewport={"width": width, "height": 900}, accept_downloads=True)
            page = context.new_page()
            errors, requests = [], []
            page.on("pageerror", lambda err: errors.append(str(err)))
            response = page.goto(base + "/decision-workspace/")
            assert response.status == 200
            page.get_by_role("link", name="Open workspace · no login").click()
            expect(page.locator("#title")).to_contain_text("800V DC")
            expect(page.locator("footer")).to_contain_text("v0.2")
            page.wait_for_load_state("networkidle")
            page.on("request", lambda req: requests.append((req.method, req.url)))
            before_storage = page.evaluate("() => [localStorage.length, sessionStorage.length, document.cookie]")
            for name, val in (("trial", "real"), ("role", "owner"), ("before", "shortlist")):
                page.locator("#feedback_" + name).select_option(val)
            page.locator("#saveBaseline").click()
            expect(page.locator("#baselineStatus")).to_contain_text("before context change")
            page.get_by_role("button", name="Retrofit approval").click()
            expect(page.locator("#decisionBadge")).to_contain_text("Approval evidence incomplete")
            page.locator("#av_continuity").select_option("held")
            expect(page.locator("#nextWhy")).to_contain_text("internally")
            page.locator("#f_priority").select_option("economic")
            expect(page.locator("#av_continuity")).to_have_value("unknown")
            page.locator("#feedback_after").select_option("internal")
            page.locator("#feedback_effect").select_option("changed")
            with page.expect_download() as dl:
                page.locator("#downloadFeedback").click()
            result = json.loads(Path(dl.value.path()).read_text())
            assert result["decision_impact_verified"] is False and result["category_changed"]
            assert result["baseline_timing"] == "RECORDED_BEFORE_CONTEXT_CHANGE"
            assert "context_codes" not in result and "gaps" not in result
            with page.expect_download() as dl:
                page.locator("#exportJson").click()
            overlay = json.loads(Path(dl.value.path()).read_text())
            assert overlay["outcome"]["approval_authorized"] is False
            assert all(g["state"] == "OPEN_UNVERIFIED" for g in overlay["gaps"])
            page.locator("#langBtn").click()
            expect(page.locator("html")).to_have_attribute("lang", "zh-CN")
            page.locator("#reset").click()
            expect(page.locator("#downloadFeedback")).to_be_disabled()
            assert page.evaluate("() => [localStorage.length, sessionStorage.length, document.cookie]") == before_storage
            assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth + 2")
            page.wait_for_timeout(350)
            assert not requests, requests
            assert not errors, errors
            context.close()
        browser.close()
    print("PASS: desktop/mobile, actual controls, downloads, reset, no interaction requests or storage changes.")
finally:
    if server:
        server.shutdown()
