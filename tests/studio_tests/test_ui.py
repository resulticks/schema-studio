"""The Studio flow in a real browser: Document step -> run -> Explore ontology (skipped without Playwright)."""
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from studio_helpers import ROOT, build_project, free_port

pw = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not (ROOT / "extractor" / "static" / "index.html").is_file(), reason="UI not built")
expect = pw.expect
SHOTS = os.environ.get("STUDIO_SCREENSHOTS")       # folder to save screenshots in, for reviewing the UI


def test_document_and_explore_in_browser(studio_env, dbs, crm):
    port = free_port()
    proc = subprocess.Popen([sys.executable, "-m", "studio", "serve", "--port", str(port)], cwd=ROOT, env=studio_env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        with httpx.Client(base_url=base, timeout=60) as c:
            for _ in range(150):
                try:
                    if c.get("/studio/health").status_code == 200:
                        break
                except httpx.TransportError:
                    time.sleep(0.1)

            def call(m):
                return lambda path, body=None: c.request(m, path, json=body).json()
            pid = build_project(call("POST"), call("PUT"), call("PATCH"), dbs, crm)

        with pw.sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as exc:  # noqa: BLE001
                pytest.skip(f"Chromium not available: {exc}")
            ctx = b.new_context(viewport={"width": 1440, "height": 960})
            pg = ctx.new_page()
            errors = []
            pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
            pg.goto(f"{base}/#/p/{pid}/document")
            expect(pg.locator(".brand")).to_have_text("RESUL - Schema Manager")
            expect(pg).to_have_title("RESUL - Schema Manager")

            # one-click ER diagram from the top bar
            with pg.expect_download() as dl:
                pg.get_by_role("button", name="ER diagram (PPT)").click()
            assert dl.value.suggested_filename == "Demo_Group_landscape_ER_diagram.pptx"
            pg.goto(f"{base}/#/p/{pid}/generate")
            with pg.expect_download() as dl:
                pg.get_by_role("button", name="Download ER diagram (.pptx)").click()
            assert dl.value.suggested_filename.endswith(".pptx")
            if SHOTS:
                pg.screenshot(path=str(Path(SHOTS) / "studio_generate.png"), full_page=True)
            pg.goto(f"{base}/#/p/{pid}/document")
            expect(pg.get_by_role("heading", name="Document")).to_be_visible()
            pg.get_by_label("Writer").select_option("heuristic")
            pg.get_by_placeholder("e.g. hospital patient management").fill("hospital, credit cards and CRM")
            pg.get_by_role("button", name="Document", exact=True).click()
            explore = pg.get_by_role("link", name="Explore ontology")
            expect(explore).to_be_visible(timeout=60_000)
            expect(pg.locator(".file-row.kind")).to_have_count(7)
            if SHOTS:
                pg.screenshot(path=str(Path(SHOTS) / "studio_document.png"), full_page=True)

            with ctx.expect_page() as viewer_info:
                explore.click()
            viewer = viewer_info.value
            viewer.wait_for_load_state()
            expect(viewer.locator(".brand")).to_have_text("OntoView")
            expect(viewer.locator("#stats")).to_contain_text("Classes", timeout=30_000)
            expect(viewer.get_by_role("link", name="Back to project")).to_have_attribute("href", f"/#/p/{pid}/document")
            viewer.wait_for_timeout(1500)
            if SHOTS:
                viewer.screenshot(path=str(Path(SHOTS) / "studio_ontology.png"))
            assert not [e for e in errors if "favicon" not in e], errors

            # import a schema file next to the databases
            pg.goto(f"{base}/#/p/{pid}/sources")
            pg.get_by_role("button", name="Import schema file").click()
            dialog = pg.get_by_role("dialog")
            dialog.get_by_label("Schema file").set_input_files(str(ROOT / "examples" / "studio" / "loyalty_postgres.sql"))
            expect(dialog.get_by_placeholder("e.g. crm_ddl")).to_have_value("loyalty_postgres")
            dialog.get_by_label("SQL dialect").select_option("postgres")
            if SHOTS:
                pg.screenshot(path=str(Path(SHOTS) / "studio_import.png"))
            dialog.get_by_role("button", name="Import file").click()
            expect(dialog).to_contain_text("Read 4 tables and views")                 # notes are shown before closing
            expect(dialog).to_contain_text("Skipped statements: GRANT")
            if SHOTS:
                pg.screenshot(path=str(Path(SHOTS) / "studio_import_done.png"))
            dialog.locator(".modal-foot").get_by_role("button", name="Close").click()
            expect(dialog).to_have_count(0)
            expect(pg.locator(".source-row", has_text="loyalty_postgres")).to_contain_text("loyalty_postgres.sql · postgres")
            expect(pg.locator(".source-row", has_text="loyalty_postgres")).to_contain_text("Schema file")

            # reset the sources and start again
            pg.get_by_role("button", name="Reset sources").click()
            expect(dialog).to_contain_text("Reset sources and start again?")
            if SHOTS:
                pg.screenshot(path=str(Path(SHOTS) / "studio_reset.png"))
            dialog.get_by_role("button", name="Reset 5 sources").click()
            expect(dialog).to_have_count(0)
            expect(pg.get_by_text("No sources yet")).to_be_visible()
            expect(pg.get_by_role("button", name="ER diagram (PPT)")).to_have_count(0)
            b.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
