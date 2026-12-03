"""End-to-end browser test (skipped when Playwright/Chromium is not installed)."""
import socket
import subprocess
import sys
import time

import pytest

from ontoview_tests_paths import ROOT, SAMPLE

playwright = pytest.importorskip("playwright.sync_api")


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def server():
    port = _free_port()
    proc = subprocess.Popen([sys.executable, "-m", "ontoview", str(SAMPLE), "--port", str(port)], cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    import urllib.request
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/")
            break
        except OSError:
            time.sleep(0.25)
    yield f"http://127.0.0.1:{port}"
    proc.terminate()


def test_browse_focus_and_upload(server, tmp_path):
    with playwright.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as exc:  # noqa: BLE001
            pytest.skip(f"Chromium not available: {exc}")
        page = browser.new_page(viewport={"width": 1500, "height": 900})
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(server, wait_until="networkidle")
        page.wait_for_function("document.querySelector('#info').innerText.includes('nodes')")
        assert "34 nodes" in page.inner_text("#info")
        assert "Sample CDP Ontology" in page.inner_text(".header")

        page.click("#search")
        page.keyboard.type("hc:Patient")
        page.get_by_text("Patient  ·  hc:Patient").click()
        page.wait_for_function("document.querySelector('#info').innerText.includes('focused on Patient')")
        details = page.inner_text("#details")
        assert "Attributes (3)" in details and "Hospital/Parent_CIHMaster" in details

        page.click("#clear-focus")
        page.wait_for_function("!document.querySelector('#info').innerText.includes('focused')")

        bad = tmp_path / "bad.ttl"
        bad.write_text("not rdf {")
        page.set_input_files("#upload input[type=file]", str(bad))
        page.wait_for_selector("#load-msg .error")
        assert not errors, errors
        browser.close()
