"""End-to-end test of the React editor in a real browser (skipped without Playwright + Chromium).

Run `cd frontend && npm run build` first so app/static exists.
"""
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pw = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not (ROOT / "extractor" / "static" / "index.html").is_file(), reason="UI not built")
expect = pw.expect


def add_source(pg):
    """The dialog's submit when the dialog is open, else the page button that opens it."""
    dialog = pg.get_by_role("dialog")
    if dialog.count():
        dialog.get_by_role("button", name="Add source").click()
        expect(dialog).to_have_count(0)
    else:
        pg.locator(".page-head").get_by_role("button", name="Add source").click()
        expect(dialog).to_be_visible()


def item(pg, name):
    return pg.locator(".tree-item").filter(has=pg.locator(".name", has_text=re.compile(f"^{name}$")))


@pytest.fixture()
def dbs(tmp_path):
    import sqlite3

    import duckdb
    h = tmp_path / "hospital.db"
    c = sqlite3.connect(h)
    c.executescript("""
    CREATE TABLE departments (dept_id INTEGER PRIMARY KEY, dept_nm TEXT NOT NULL, floor_no INTEGER);
    CREATE TABLE patients (pat_id INTEGER PRIMARY KEY, uhid TEXT UNIQUE NOT NULL, fname TEXT NOT NULL, lname TEXT,
      dob DATE, gender CHAR(1), mob_no TEXT, city TEXT, created_at TIMESTAMP);
    CREATE TABLE doctors (doc_id INTEGER PRIMARY KEY, fname TEXT, dept_id INTEGER REFERENCES departments(dept_id),
      reg_no TEXT, consult_fee NUMERIC(10,2));
    CREATE TABLE admissions (adm_id INTEGER PRIMARY KEY, pat_id INTEGER NOT NULL REFERENCES patients(pat_id),
      doc_id INTEGER REFERENCES doctors(doc_id), ward_no TEXT, bed_no TEXT, adm_dt TIMESTAMP NOT NULL, dis_dt TIMESTAMP,
      prim_dx_icd TEXT);
    CREATE TABLE bills (bill_id INTEGER PRIMARY KEY, adm_id INTEGER REFERENCES admissions(adm_id),
      pat_id INTEGER NOT NULL REFERENCES patients(pat_id), bill_dt DATE, gross_amt NUMERIC(12,2),
      disc_amt NUMERIC(12,2), net_amt NUMERIC(12,2));
    CREATE TABLE audit_log (log_id INTEGER PRIMARY KEY, usr_id INTEGER, action_cd TEXT, log_ts TIMESTAMP);
    CREATE TABLE tmp_import (x TEXT);
    CREATE VIEW v_current_inpatients AS SELECT a.adm_id, p.uhid, p.fname, a.ward_no FROM admissions a
      JOIN patients p USING(pat_id) WHERE a.dis_dt IS NULL;""")
    c.close()
    k = tmp_path / "card_platform.duckdb"
    d = duckdb.connect(str(k))
    d.execute("""create schema cards;
    create table cards.card_accounts(acct_id bigint primary key, hashed_acct_no varchar not null, product_cd varchar,
      credit_limit decimal(14,2), open_dt date, status_cd varchar);
    create table cards.transactions(txn_id bigint primary key, acct_id bigint references cards.card_accounts(acct_id),
      txn_ts timestamp, amt decimal(14,2), mcc varchar(4), merchant_nm varchar);
    create table cards.offers(offer_id integer primary key, acct_id bigint references cards.card_accounts(acct_id),
      offer_type varchar, propensity double);
    comment on table cards.card_accounts is 'One row per credit card account';
    comment on column cards.transactions.mcc is 'Merchant category code (ISO 18245)';""")
    d.close()
    return {"hospital": h, "cards": k}


@pytest.fixture()
def url(tmp_path):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    env = {**os.environ, "SCHEMA_EXTRACTOR_DATA_DIR": str(tmp_path / "data"),
           "SCHEMA_EXTRACTOR_OUTPUT_DIR": str(tmp_path / "out")}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "extractor.main:app", "--port", str(port)], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(80):
        try:
            urllib.request.urlopen(base + "/health")
            break
        except OSError:
            time.sleep(0.1)
    yield base
    proc.terminate()


def test_editor_end_to_end(url, dbs):
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:  # noqa: BLE001
            pytest.skip(f"Chromium not available: {exc}")
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(url, wait_until="networkidle")

        # projects
        pg.get_by_label("New project name").fill("Demo Group hospital and cards")
        pg.get_by_role("button", name="Create project").click()
        expect(pg.get_by_role("heading", name="Add a source")).to_be_visible()

        # source 1: sqlite
        pg.get_by_role("button", name="SQLite").click()
        pg.get_by_label("Source name").fill("hospital")
        pg.get_by_label("Database file path on the server").fill(str(dbs["hospital"]))
        pg.get_by_role("button", name="Test connection").click()
        expect(pg.get_by_text("Connected")).to_be_visible()
        add_source(pg)

        # source 2: duckdb
        add_source(pg)
        pg.get_by_role("button", name="DuckDB").click()
        pg.get_by_label("Source name").fill("cards")
        pg.get_by_label("Database file path on the server").fill(str(dbs["cards"]))
        add_source(pg)
        expect(pg.locator(".source-row")).to_have_count(2)

        # tables
        pg.get_by_role("link", name="Next: choose tables").click()
        expect(pg.get_by_text("of 8 selected")).to_be_visible()
        pg.get_by_role("checkbox", name="tmp_import").uncheck()
        pg.get_by_role("checkbox", name="audit_log").uncheck()
        expect(pg.get_by_text("6 of 8 selected")).to_be_visible()
        pg.get_by_role("button", name="Save selection and extract").click()

        # describe
        expect(pg.locator(".tree-item")).to_have_count(9, timeout=20000)
        item(pg, "patients").click()
        expect(pg.locator(".obj-title")).to_have_text("patients")
        pg.get_by_role("textbox", name="Description", exact=True).fill(
            "One row per patient registered at the hospital, identified by UHID.")
        pg.locator(".obj-fields input[list=classifications]").fill("PII")
        pg.get_by_label("Description for uhid").fill("Unique hospital ID printed on the patient card.")
        pg.get_by_label("Classification for uhid").fill("PII")
        pg.get_by_label("Description for dob").fill("Date of birth.")
        pg.get_by_label("Include mob_no").uncheck()
        pg.get_by_role("button", name="Fill empty business names").click()
        expect(pg.get_by_text("Saved", exact=False)).to_be_visible(timeout=5000)
        pg.wait_for_timeout(1200)

        pg.get_by_label("Edit types and keys").check()
        pg.get_by_label("Type override for gender").fill("CHAR(1) -- M/F/O")
        pg.get_by_label("Edit types and keys").uncheck()

        item(pg, "transactions").click()
        expect(pg.get_by_text("Merchant category code (ISO 18245)").first).to_be_attached()
        pg.get_by_role("button", name="Copy source descriptions").click()
        pg.get_by_role("button", name="Needs description").click()
        pg.get_by_role("button", name="All", exact=True).click()
        pg.wait_for_timeout(1500)

        # reload: edits persisted on the server
        pg.reload(wait_until="networkidle")
        item(pg, "patients").click()
        expect(pg.get_by_label("Description for uhid")).to_have_value("Unique hospital ID printed on the patient card.")
        expect(pg.get_by_label("Include mob_no")).not_to_be_checked()

        # generate
        pg.get_by_role("link", name="4 Generate").click()
        expect(pg.locator(".preview")).to_contain_text("Unique hospital ID printed", timeout=10000)
        pg.get_by_role("checkbox", name="SQL DDL").check()
        pg.get_by_role("checkbox", name="DBML").check()
        pg.get_by_role("button", name="Generate files").click()
        expect(pg.locator(".file-row .badge")).to_have_count(4)
        preview = pg.locator(".preview").inner_text()
        assert "mob_no" not in preview and "# Source `cards`" in preview and "**Classification:** PII" in preview, preview[:800]
        pg.get_by_label("Preview format").select_option("sql")
        expect(pg.locator(".preview")).to_contain_text("COMMENT ON TABLE", timeout=10000)
        sql = pg.locator(".preview").inner_text()
        assert "Merchant category code" in sql and "/* Unique hospital ID" in sql and "CHAR(1) -- M/F/O" in sql

        with pg.expect_download() as dl:
            pg.get_by_role("link", name="Download all (.zip)").click()
        path = dl.value.path()
        import zipfile
        names = zipfile.ZipFile(path).namelist()
        assert len(names) == 4, names

        # project list
        pg.goto(url, wait_until="networkidle")
        expect(pg.locator(".project-row")).to_have_count(1)
        assert not errors, errors
        b.close()


def test_editor_with_salesforce_and_hubspot(url, tmp_path):
    from studio import demo_crm as fakes
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    with fakes.Server(port) as api, pw.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:  # noqa: BLE001
            pytest.skip(f"Chromium not available: {exc}")
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(url, wait_until="networkidle")
        pg.get_by_label("New project name").fill("CRM landscape")
        pg.get_by_role("button", name="Create project").click()

        pg.get_by_role("button", name="Salesforce").click()
        pg.get_by_label("Source name").fill("sfdc")
        pg.get_by_label("My Domain").fill(api.base)
        pg.get_by_label("Consumer key (client id)").fill(fakes.CLIENT_ID)
        pg.get_by_label("Consumer secret", exact=True).fill(fakes.CLIENT_SECRET)
        pg.get_by_role("button", name="Test connection").click()
        expect(pg.get_by_text("Connected to Acme Healthcare")).to_be_visible()
        add_source(pg)

        add_source(pg)
        pg.get_by_role("button", name="HubSpot").click()
        pg.get_by_label("Source name").fill("hubspot")
        pg.get_by_label("Private app access token", exact=True).fill(fakes.HS_TOKEN)
        pg.get_by_text("Advanced").click()
        pg.get_by_label("API base URL").fill(api.base)
        add_source(pg)
        expect(pg.locator(".source-row")).to_have_count(2)

        pg.get_by_role("link", name="Next: choose tables").click()
        # CRM sources start with their default objects ticked, not everything
        expect(pg.get_by_role("checkbox", name="Invoice__c")).to_be_checked()
        expect(pg.get_by_role("checkbox", name="notes")).not_to_be_checked()
        pg.get_by_role("checkbox", name="Lead", exact=True).uncheck()
        pg.get_by_role("checkbox", name="Restricted__c").uncheck()
        pg.get_by_role("checkbox", name="memberships").check()
        pg.get_by_role("button", name="Save selection and extract").click()

        expect(item(pg, "Invoice__c")).to_be_visible(timeout=20000)
        item(pg, "Invoice__c").click()
        expect(pg.get_by_text("Invoices issued to accounts, synced from the billing system.")).to_be_visible()
        expect(pg.get_by_text("Values: Draft, Sent, Paid, Void")).to_be_visible()
        expect(pg.get_by_label("Business name for Total__c")).to_have_attribute("placeholder", "Total")
        item(pg, "contacts").click()
        expect(pg.get_by_text("Associated with companies (Billing contact, Unlabelled)")).to_be_visible()
        pg.get_by_label("Description for email").fill("Primary email; used as the CDP match key.")
        pg.wait_for_timeout(1200)

        pg.get_by_role("link", name="4 Generate").click()
        expect(pg.locator(".preview")).to_contain_text("Primary email; used as the CDP match key.", timeout=10000)
        expect(pg.locator(".preview")).to_contain_text("**Associations:** companies (Billing contact, Unlabelled)")
        expect(pg.locator(".preview")).to_contain_text("# Source `sfdc`")
        assert not errors, errors
        b.close()
