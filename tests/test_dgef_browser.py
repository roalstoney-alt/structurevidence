"""Real Chromium acceptance for the public SE-DGEF-001 release; no outbound mail."""
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import csv
import io
import json
from urllib.parse import urlparse, parse_qs
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
SAMPLE = "research/market-value-reconstruction/reviews/2026-12-22-constraints/review.json"
DATA = json.loads((ROOT / SAMPLE).read_text())

@contextmanager
def serve(directory):
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(directory)))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join()

def download(page, selector):
    with page.expect_download(timeout=10000) as record:
        page.locator(selector).click()
    f = Path(record.value.path())
    assert f.exists() and f.stat().st_size > 0
    return f.read_text()

def check_page(browser, base, *, mobile):
    viewport = {"width": 390, "height": 844} if mobile else {"width": 1440, "height": 1000}
    portrait = "mobile" if mobile else "desktop"
    ctx = browser.new_context(
        viewport=viewport, is_mobile=mobile, has_touch=mobile, device_scale_factor=1,
        accept_downloads=True, permissions=["clipboard-read", "clipboard-write"]
    )
    page = ctx.new_page()
    errors, requests = [], []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("request", lambda req: requests.append((req.method, req.url)))
    # Navigate from the actual homepage, not directly to a hidden URL.
    page.goto(base + "/", wait_until="domcontentloaded")
    if mobile:
        page.locator("[data-product-nav-toggle]").click()
    nav = page.locator('header a[href="/evidence-feed/"]')
    assert nav.count() == 1 and nav.is_visible()
    nav.click()
    page.wait_for_url(base + "/evidence-feed/")
    assert "Decision-Grade Evidence Feed" in page.title()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if mobile:
        page.locator("#menu").click()
        assert page.locator("#navlinks").is_visible()
        page.locator("#menu").click()
        assert not page.locator("#navlinks").is_visible()
    # Ignore homepage resources; the feed must have no outgoing background requests.
    requests.clear(); errors.clear()
    assert page.locator("#record-id").inner_text().startswith("MVR-20261222-SKY-01")
    for r in DATA["records"]:
        page.locator(f'[data-asset="{r["asset_id"]}"]').click()
        assert page.locator("#constraint").inner_text() == r["decision_constraint"]
        assert page.locator("#cite-link").get_attribute("href") == r["stable_citation_url_if_released"]
        assert page.locator("#sources li").count() == len(r["source_urls"])
        assert page.locator("#effective").inner_text() == "UNKNOWN"
        assert page.locator("#value-number").inner_text() == ("UNKNOWN" if r["value"] is None else "312,569,890.4192")
    page.locator('[data-asset="SKY"]').click()
    assert DATA["records"][1]["value"] in page.locator("#value-exact").inner_text()
    page.locator("#copy-cite").click()
    expect(page.locator("#action-status")).to_contain_text("Copied to clipboard.", timeout=5000)
    assert DATA["records"][1]["evidence_id"] in page.evaluate("navigator.clipboard.readText()")
    full = json.loads(download(page, "#download-json"))
    assert full == DATA
    assert len(full["records"][1]["index_snapshot"]["transfer_rows"]) == 18
    rows = list(csv.DictReader(io.StringIO(download(page, "#download-csv"))))
    assert len(rows) == 3
    assert rows[0]["value"] == rows[2]["value"] == ""
    assert rows[1]["value"] == DATA["records"][1]["value"]
    assert json.loads(download(page, "#record-json"))["evidence"] == DATA["records"][1]
    page.locator("#open-subscribe").click()
    assert page.locator("#subscribe-dialog").is_visible()
    page.locator("#role").select_option(label="Quant research / engineering")
    page.locator("#use").select_option(label="Model feature evaluation")
    page.locator("#intent").select_option(label="May pay if evidence is useful")
    page.locator("#enquiry-form button").click()
    draft = page.locator("#request-text").input_value()
    assert "May pay if evidence is useful" in draft and "No subscription or payment" in draft
    mail = urlparse(page.locator("#email-enquiry").get_attribute("href"))
    assert mail.scheme == "mailto" and mail.path == "support@structevidence.com"
    payload = parse_qs(mail.query)
    assert payload["body"][0] == draft and "SE-DGEF-001" in payload["subject"][0]
    # Do not open the external mail client or send a test enquiry.
    assert download(page, "#download-enquiry") == draft
    page.locator("#copy-enquiry").click()
    expect(page.locator("#enquiry-status")).to_contain_text("Copied to clipboard.", timeout=5000)
    assert page.evaluate("navigator.clipboard.readText()") == draft
    page.keyboard.press("Escape")
    assert not page.locator("#subscribe-dialog").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.evaluate("localStorage.length === 0 && sessionStorage.length === 0")
    assert not ctx.cookies()
    assert not [x for x in requests if x[0] != "GET" or not x[1].startswith(base)], requests
    assert not errors, errors
    print(f"PASS {portrait}: homepage navigation, responsive viewport, records ×3, clipboard, actual file downloads ×4, local enquiry + mailto, no storage/cookies/outbound form requests")
    ctx.close()

if __name__ == "__main__":
    for path in ("index.html", "en/index.html", "zh-cn/index.html", "es/index.html", "research/index.html", "research/market-value-reconstruction/index.html", "evidence-feed/index.html"):
        assert (ROOT / path).read_bytes() == (DOCS / path).read_bytes(), path
    with serve(ROOT) as base, sync_playwright() as p:
        browser = p.chromium.launch()
        check_page(browser, base, mobile=False)
        check_page(browser, base, mobile=True)
        browser.close()
    print("PASS mirror consistency and real Chromium acceptance")
