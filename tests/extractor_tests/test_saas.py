"""Salesforce, HubSpot and Snowflake connectors against fake APIs served over real HTTP."""
import json
import socket

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from extractor.models import (
    CatalogRequest, ConnectionConfig, ExtractOptions, OutputFormat, SourceSpec,
)
from extractor.service import discover, extract_catalog, extract_source
from extractor.writers import render
from studio import demo_crm as fakes


def _port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def api():
    with fakes.Server(_port()) as server:
        yield server.base


def sf(base, **kw):
    kw.setdefault("auth_method", "client_credentials")
    kw.setdefault("client_id", fakes.CLIENT_ID)
    if kw["auth_method"] == "client_credentials":
        kw.setdefault("client_secret", fakes.CLIENT_SECRET)
    return ConnectionConfig(source_type="salesforce", host=base, **kw)


def hs(base, **kw):
    kw.setdefault("token", fakes.HS_TOKEN)
    return ConnectionConfig(source_type="hubspot", host=base, **kw)


def _extract(conn, **opts):
    schema, err = extract_source(SourceSpec(name="x", connection=conn, options=ExtractOptions(**opts)))
    assert err is None, err
    return schema, {t.name: t for ns in schema.namespaces for t in ns.tables}


# ---------------------------------------------------------------- Salesforce
def test_salesforce_discover_filters_and_defaults(api):
    d = discover(sf(api))
    objs = {o.name: o for o in d.namespaces[0].objects}
    assert d.database == "Acme Healthcare" and d.namespaces[0].name == "sobjects"
    assert "AccountShare" not in objs and "AccountHistory" not in objs and "OldThing" not in objs
    assert "AuraDefinition" not in objs
    assert objs["Account"].selected_by_default and objs["Invoice__c"].selected_by_default
    assert objs["Warehouse__c"].kind == "custom_object" and objs["Warehouse__c"].selected_by_default
    assert objs["Lead"].selected_by_default            # core object


def test_salesforce_extract_fields_lookups_picklists(api):
    schema, t = _extract(sf(api), tables=["Account", "Contact", "Opportunity", "Invoice__c", "Case", "Task"])
    acct = t["Account"]
    assert acct.business_name == "Account" and acct.primary_key == ["Id"]
    cols = {c.name: c for c in acct.columns}
    assert cols["Name"].data_type == "string(255)" and cols["Name"].nullable is False
    assert cols["Type"].extras["allowed_values"] == ["Customer", "Partner", "Prospect"]   # inactive value dropped
    assert cols["AnnualRevenue"].data_type == "currency(18,0)" and cols["AnnualRevenue"].extras["sql_type"] == "DECIMAL(18,0)"
    assert cols["ERP_Customer_No__c"].comment.startswith("Customer number in SAP S/4HANA")   # tooling description wins
    assert cols["ERP_Customer_No__c"].extras["help_text"] == "Customer number in SAP"
    assert any(ix.unique and ix.columns == ["ERP_Customer_No__c"] for ix in acct.indexes)
    # lookups become FKs only to selected objects (User isn't selected); self-reference kept
    assert {(fk.columns[0], fk.referred_table) for fk in acct.foreign_keys} == {("ParentId", "Account")}
    assert cols["OwnerId"].extras["reference_to"] == ["User"]
    # polymorphic lookup: one FK per selected target (Lead not selected)
    assert [(fk.columns, fk.referred_table) for fk in t["Task"].foreign_keys] == [(["WhoId"], "Contact")]
    inv = t["Invoice__c"]
    assert inv.comment == "Invoices issued to accounts, synced from the billing system."
    assert {c.name: c for c in inv.columns}["Name"].autoincrement is True
    opp = {c.name: c for c in t["Opportunity"].columns}
    assert opp["Expected_Margin__c"].extras["formula"] == "Amount * 0.3"
    assert "Case" in t                                # survived a 429 thanks to the retry


def test_salesforce_default_selection(api):
    schema, t = _extract(sf(api))
    # core objects plus every custom object; an object the user can't see is skipped with a clear warning
    assert set(t) == {"Account", "Contact", "Lead", "Opportunity", "Case", "Task", "Invoice__c", "Warehouse__c"}
    assert schema.warnings == ["Skipped Restricted__c: the connected user can't see this object (HTTP 404); "
                               "check its object permissions or profile"]
    lead = t["Lead"]
    assert {(fk.columns[0], fk.referred_table) for fk in lead.foreign_keys} == {
        ("ConvertedAccountId", "Account"), ("ConvertedContactId", "Contact")}
    # polymorphic Task.WhoId now gets one FK per selected target
    assert sorted(fk.referred_table for fk in t["Task"].foreign_keys) == ["Contact", "Lead"]


@pytest.mark.parametrize("method,extra", [
    ("token", {"token": fakes.SF_TOKEN}),
    ("refresh_token", {"token": fakes.REFRESH}),
    ("password", {"client_secret": fakes.CLIENT_SECRET, "username": fakes.USER, "password": fakes.PASSWORD}),
])
def test_salesforce_auth_methods(api, method, extra):
    _, t = _extract(sf(api, auth_method=method, **extra), tables=["Contact"])
    assert list(t) == ["Contact"]


def test_salesforce_jwt(api, tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path = tmp_path / "server.key"
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    _, t = _extract(sf(api, auth_method="jwt", username=fakes.USER, private_key_path=str(path)), tables=["Case"])
    assert "Case" in t


def test_salesforce_bad_credentials_are_clear(api):
    _, err = extract_source(SourceSpec(name="x", connection=sf(api, client_secret="wrong"), options=ExtractOptions()))
    assert "rejected the login" in err and "invalid client credentials" in err and "wrong" not in err
    _, err = extract_source(SourceSpec(name="x", connection=sf(api, auth_method="token", token="expired"),
                                       options=ExtractOptions()))
    assert "401" in err and "expired" not in err


def test_salesforce_validation():
    with pytest.raises(ValueError, match="My Domain"):
        ConnectionConfig(source_type="salesforce", client_id="x")
    with pytest.raises(ValueError, match="client_id"):
        ConnectionConfig(source_type="salesforce", host="acme.my.salesforce.com")
    with pytest.raises(ValueError, match="private_key_path"):
        ConnectionConfig(source_type="salesforce", host="h", client_id="c", auth_method="jwt")
    with pytest.raises(Exception, match="https"):
        _extract(ConnectionConfig(source_type="salesforce", host="http://evil.example", auth_method="token", token="tok-123"))


# ---------------------------------------------------------------- HubSpot
def test_hubspot_discover(api):
    d = discover(hs(api))
    objs = {o.name: o for o in d.namespaces[0].objects}
    assert d.database == "HubSpot portal 44556677"
    assert objs["memberships"].kind == "custom_object" and objs["contacts"].selected_by_default
    assert not objs["notes"].selected_by_default


def test_hubspot_extract_properties_and_associations(api):
    schema, t = _extract(hs(api), tables=["contacts", "companies", "deals", "memberships", "quotes"])
    assert set(t) == {"contacts", "companies", "deals", "memberships"}
    assert any("Skipped quotes" in w and "scope" in w for w in schema.warnings)
    c = t["contacts"]
    cols = {x.name: x for x in c.columns}
    assert c.primary_key == ["hs_object_id"] and c.columns[0].name == "hs_object_id" and not cols["hs_object_id"].nullable
    assert cols["email"].business_name == "Email" and cols["email"].comment == "A contact's email address"
    assert cols["lifecyclestage"].data_type == "enumeration (radio)"
    assert cols["lifecyclestage"].extras["allowed_values"] == ["subscriber", "lead", "customer"]
    assert cols["uhid__c"].extras["custom"] and cols["uhid__c"].extras["group"] == "patient_info"
    assert any(ix.unique and ix.columns == ["email"] for ix in c.indexes)
    rels = {r.target_table: r.labels for r in c.relationships}
    assert rels == {"companies": ["Billing contact", "Unlabelled"], "deals": ["Unlabelled"], "memberships": ["Member"]}
    assert t["memberships"].business_name == "Memberships" and t["memberships"].comment == "Loyalty memberships"


def test_hubspot_outputs(api):
    schema, _ = _extract(hs(api), tables=["contacts", "companies", "deals"])
    md = render(schema, OutputFormat.MARKDOWN)
    assert "**Associations:** companies (Billing contact, Unlabelled); deals" in md
    assert "values: subscriber, lead, customer" in md
    dbml = render(schema, OutputFormat.DBML)
    assert dbml.count("<>") == 3                       # contacts-companies, contacts-deals, companies-deals, once each
    sql = render(schema, OutputFormat.SQL)
    assert '"email" VARCHAR(1000)  /* string: A contact\'s email address */' in sql
    assert "-- Associated with: companies" in sql


def test_hubspot_token_errors(api, monkeypatch):
    with pytest.raises(ValueError, match="private app access token"):
        ConnectionConfig(source_type="hubspot").check_secrets()
    _, err = extract_source(SourceSpec(name="x", connection=hs(api, token="pat-old"), options=ExtractOptions()))
    assert "rejected the access token" in err and "pat-old" not in err
    monkeypatch.setenv("HS_TOKEN", fakes.HS_TOKEN)
    _, t = _extract(ConnectionConfig(source_type="hubspot", host=api, token_env="HS_TOKEN"), tables=["deals"])
    assert list(t) == ["deals"]


# ---------------------------------------------------------------- mixed catalog
def test_catalog_with_sql_and_saas(api, sqlite_db):
    req = CatalogRequest(name="crm-and-hospital", sources=[
        SourceSpec(name="sfdc", connection=sf(api), options=ExtractOptions(tables=["Account", "Invoice__c"])),
        SourceSpec(name="hubspot", connection=hs(api), options=ExtractOptions(tables=["contacts", "companies"])),
        SourceSpec(name="hospital", connection=ConnectionConfig(source_type="sqlite", database=str(sqlite_db)))])
    schema, status = extract_catalog(req)
    assert all(s["ok"] for s in status.values())
    names = {ns.name for ns in schema.namespaces}
    assert names == {"sfdc.sobjects", "hubspot.crm", "hospital.main"}
    inv = next(t for ns in schema.namespaces for t in ns.tables if t.name == "Invoice__c")
    assert inv.foreign_keys[0].referred_schema == "sfdc.sobjects"
    contacts = next(t for ns in schema.namespaces for t in ns.tables if t.name == "contacts")
    assert contacts.relationships[0].target_schema == "hubspot.crm"
    md = render(schema, OutputFormat.MARKDOWN)
    assert "| sfdc     | salesforce |" in md and "# Source `hubspot`" in md
    json.loads(render(schema, OutputFormat.JSON))


def test_project_never_stores_saas_secrets(api, tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEMA_EXTRACTOR_DATA_DIR", str(tmp_path / "data"))
    import importlib

    import extractor.config
    import extractor.main
    extractor.config.get_settings.cache_clear()
    importlib.reload(extractor.main)
    from fastapi.testclient import TestClient
    c = TestClient(extractor.main.app)
    pid = c.post("/v1/projects", json={"name": "crm"}).json()["id"]
    body = {"connection": {"source_type": "salesforce", "host": api, "auth_method": "client_credentials",
                           "client_id": fakes.CLIENT_ID, "client_secret": fakes.CLIENT_SECRET}}
    p = c.put(f"/v1/projects/{pid}/sources/sfdc", json=body).json()
    assert p["sources"][0]["secret_fields"] == ["client_secret"]
    c.put(f"/v1/projects/{pid}/sources/hs", json={"connection": {"source_type": "hubspot", "host": api,
                                                                  "token": fakes.HS_TOKEN}})
    disc = c.post(f"/v1/projects/{pid}/sources/sfdc/discover").json()
    assert any(o["name"] == "Invoice__c" for o in disc["namespaces"][0]["objects"])
    c.put(f"/v1/projects/{pid}/sources/sfdc/selection", json={"tables": ["sobjects.Account", "sobjects.Invoice__c"]})
    c.put(f"/v1/projects/{pid}/sources/hs/selection", json={"tables": ["crm.contacts"]})
    p = c.post(f"/v1/projects/{pid}/extract", json={}).json()
    assert [s["status"] for s in p["sources"]] == ["extracted", "extracted"], [s["error"] for s in p["sources"]]
    on_disk = (tmp_path / "data" / "projects" / pid / "project.json").read_text()
    for secret in (fakes.CLIENT_SECRET, fakes.HS_TOKEN, fakes.SF_TOKEN):
        assert secret not in on_disk and secret not in json.dumps(p)
    # after a restart: the editor is told exactly which secret to ask for
    extractor.main.store.vault.drop(pid)
    p = c.post(f"/v1/projects/{pid}/extract", json={}).json()
    errs = {s["spec"]["name"]: s["error"] for s in p["sources"]}
    assert "client secret" in errs["sfdc"] and "token" in errs["hs"]
    p = c.post(f"/v1/projects/{pid}/extract", json={"sources": ["sfdc"], "credentials": {
        "sfdc": {"client_secret": fakes.CLIENT_SECRET}}}).json()
    assert p["sources"][0]["error"] is None and not p["sources"][0]["needs_credentials"]


# ---------------------------------------------------------------- Snowflake auth plumbing
def test_snowflake_auth_modes(tmp_path):
    from extractor.extractors.sql_extractor import SqlAlchemyExtractor
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path = tmp_path / "rsa_key.p8"
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.BestAvailableEncryption(b"phrase")))
    base = dict(source_type="snowflake", account="xy12345.ap-southeast-1", username="SVC", database="ANALYTICS",
                options={"warehouse": "XS_WH", "role": "READER"})
    kp = SqlAlchemyExtractor(ConnectionConfig(**base, auth_method="keypair", private_key_path=str(path),
                                              password="phrase"), ExtractOptions())
    assert "phrase" not in kp.build_url().render_as_string(hide_password=False)
    assert isinstance(kp._connect_args()["private_key"], bytes)
    sso = SqlAlchemyExtractor(ConnectionConfig(**base, auth_method="externalbrowser"), ExtractOptions())
    assert "authenticator=externalbrowser" in sso.build_url().render_as_string()
    oauth = SqlAlchemyExtractor(ConnectionConfig(**base, auth_method="oauth", token="tok"), ExtractOptions())
    assert oauth._connect_args() == {"authenticator": "oauth", "token": "tok"}
    assert "tok" not in oauth.build_url().render_as_string(hide_password=False)
    bad = SqlAlchemyExtractor(ConnectionConfig(**base, auth_method="keypair", private_key_path=str(path),
                                               password="nope"), ExtractOptions())
    with pytest.raises(Exception, match="passphrase"):
        bad._connect_args()


def test_unreachable_host_fails_fast_and_clearly():
    import time
    port = _port()                        # nothing listening
    t = time.time()
    _, err = extract_source(SourceSpec(name="x", connection=sf(f"127.0.0.1:{port}"), options=ExtractOptions()))
    assert time.time() - t < 3
    assert f"couldn't connect to http://127.0.0.1:{port}" in err and "Is the server running" in err


def test_local_host_without_scheme_uses_http(api):
    from extractor.extractors.saas.http import normalize_base
    assert normalize_base("localhost:8765") == "http://localhost:8765"
    assert normalize_base("acme.my.salesforce.com") == "https://acme.my.salesforce.com"
    d = discover(sf(api.removeprefix("http://")))
    assert d.database == "Acme Healthcare"


def test_demo_server_needs_no_extra_packages():
    import ast
    import pathlib
    tree = ast.parse(pathlib.Path(fakes.__file__).read_text())
    top = {a.name.split(".")[0] for n in tree.body if isinstance(n, ast.Import) for a in n.names}
    top |= {n.module.split(".")[0] for n in tree.body if isinstance(n, ast.ImportFrom) and n.module}
    assert "jwt" not in top              # pyjwt is optional; the demo must start with requirements.txt only
