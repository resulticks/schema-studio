"""Fake Salesforce and HubSpot APIs with realistic payloads, served over real HTTP in tests.

Run standalone for manual UI testing:  python -m studio demo-crm --port 8765
then add a Salesforce source with host http://127.0.0.1:8765, client id `demo-client`, secret `demo-secret`,
or a HubSpot source with host http://127.0.0.1:8765 and token `pat-demo`.
"""
from __future__ import annotations

import threading
import time

from fastapi import FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import JSONResponse

CLIENT_ID, CLIENT_SECRET = "demo-client", "demo-secret"
SF_TOKEN, HS_TOKEN, REFRESH = "00Dfake!access", "pat-demo", "refresh-demo"
USER, PASSWORD = "admin@acme.example", "Passw0rd!TOKEN123"

app = FastAPI()
calls: dict[str, int] = {}
flaky = {"Case": 1}          # describe of Case answers 429 once


def _count(key: str) -> int:
    calls[key] = calls.get(key, 0) + 1
    return calls[key]


# ---------------------------------------------------------------- Salesforce
def f(name, label, type_, **kw):
    base = {"name": name, "label": label, "type": type_, "nillable": True, "custom": name.endswith("__c"),
            "length": 0, "precision": 0, "scale": 0, "picklistValues": [], "referenceTo": [], "relationshipName": None,
            "calculated": False, "externalId": False, "unique": False, "autoNumber": False, "inlineHelpText": None,
            "defaultValue": None, "defaultValueFormula": None}
    base.update(kw)
    return base


def pick(*values, inactive=()):
    return [{"value": v, "label": v, "active": True} for v in values] + \
        [{"value": v, "label": v, "active": False} for v in inactive]


OBJECTS = {
    "Account": ("Account", "Accounts", False, [
        f("Id", "Account ID", "id", nillable=False, length=18),
        f("Name", "Account Name", "string", nillable=False, length=255),
        f("Type", "Account Type", "picklist", length=255, picklistValues=pick("Customer", "Partner", "Prospect", inactive=["Legacy"])),
        f("Industry", "Industry", "picklist", length=255, picklistValues=pick("Healthcare", "Banking", "Retail")),
        f("AnnualRevenue", "Annual Revenue", "currency", precision=18, scale=0),
        f("ParentId", "Parent Account ID", "reference", length=18, referenceTo=["Account"], relationshipName="Parent"),
        f("OwnerId", "Owner ID", "reference", nillable=False, length=18, referenceTo=["User"], relationshipName="Owner"),
        f("BillingAddress", "Billing Address", "address"),
        f("ERP_Customer_No__c", "ERP Customer No", "string", length=20, externalId=True, unique=True,
          inlineHelpText="Customer number in SAP"),
    ]),
    "Contact": ("Contact", "Contacts", False, [
        f("Id", "Contact ID", "id", nillable=False, length=18),
        f("AccountId", "Account ID", "reference", length=18, referenceTo=["Account"], relationshipName="Account"),
        f("FirstName", "First Name", "string", length=40),
        f("LastName", "Last Name", "string", nillable=False, length=80),
        f("Email", "Email", "email", length=80),
        f("Birthdate", "Birthdate", "date"),
        f("HasOptedOutOfEmail", "Email Opt Out", "boolean", nillable=False, defaultValue=False),
    ]),
    "Opportunity": ("Opportunity", "Opportunities", False, [
        f("Id", "Opportunity ID", "id", nillable=False, length=18),
        f("AccountId", "Account ID", "reference", length=18, referenceTo=["Account"], relationshipName="Account"),
        f("StageName", "Stage", "picklist", nillable=False, length=255,
          picklistValues=pick("Prospecting", "Qualification", "Proposal", "Negotiation", "Closed Won", "Closed Lost", "On Hold")),
        f("Amount", "Amount", "currency", precision=18, scale=2),
        f("Probability", "Probability (%)", "percent", precision=3, scale=0),
        f("CloseDate", "Close Date", "date", nillable=False),
        f("Expected_Margin__c", "Expected Margin", "currency", precision=16, scale=2, calculated=True,
          calculatedFormula="Amount * 0.3"),
    ]),
    "Case": ("Case", "Cases", False, [
        f("Id", "Case ID", "id", nillable=False, length=18),
        f("CaseNumber", "Case Number", "string", nillable=False, length=30, autoNumber=True),
        f("ContactId", "Contact ID", "reference", length=18, referenceTo=["Contact"], relationshipName="Contact"),
        f("Status", "Status", "picklist", length=255, picklistValues=pick("New", "Working", "Escalated", "Closed")),
        f("Description", "Description", "textarea", length=32000),
    ]),
    "Task": ("Task", "Tasks", False, [
        f("Id", "Activity ID", "id", nillable=False, length=18),
        f("WhoId", "Name ID", "reference", length=18, referenceTo=["Contact", "Lead"], relationshipName="Who"),
        f("Subject", "Subject", "combobox", length=255),
    ]),
    "Lead": ("Lead", "Leads", False, [
        f("Id", "Lead ID", "id", nillable=False, length=18),
        f("FirstName", "First Name", "string", length=40),
        f("LastName", "Last Name", "string", nillable=False, length=80),
        f("Company", "Company", "string", nillable=False, length=255),
        f("Status", "Lead Status", "picklist", nillable=False, length=255,
          picklistValues=pick("Open - Not Contacted", "Working - Contacted", "Closed - Converted", "Closed - Not Converted")),
        f("ConvertedAccountId", "Converted Account ID", "reference", length=18, referenceTo=["Account"],
          relationshipName="ConvertedAccount"),
        f("ConvertedContactId", "Converted Contact ID", "reference", length=18, referenceTo=["Contact"],
          relationshipName="ConvertedContact"),
    ]),
    "Warehouse__c": ("Warehouse", "Warehouses", True, [
        f("Id", "Record ID", "id", nillable=False, length=18),
        f("Name", "Warehouse Name", "string", nillable=False, length=80),
        f("Region__c", "Region", "picklist", length=255, picklistValues=pick("North", "South", "East", "West")),
        f("Capacity__c", "Capacity (pallets)", "double", precision=10, scale=0),
    ]),
    "Invoice__c": ("Invoice", "Invoices", True, [
        f("Id", "Record ID", "id", nillable=False, length=18),
        f("Name", "Invoice Number", "string", nillable=False, length=80, autoNumber=True),
        f("Account__c", "Account", "reference", nillable=False, length=18, referenceTo=["Account"], relationshipName="Account__r"),
        f("Total__c", "Total", "currency", precision=16, scale=2),
        f("Status__c", "Status", "picklist", length=255, picklistValues=pick("Draft", "Sent", "Paid", "Void")),
    ]),
}
EXTRA_GLOBAL = [  # filtered out by the connector
    {"name": "AccountShare", "label": "Account Share", "custom": False, "queryable": True, "deprecatedAndHidden": False},
    {"name": "AccountHistory", "label": "Account History", "custom": False, "queryable": True, "deprecatedAndHidden": False},
    {"name": "OldThing", "label": "Old", "custom": False, "queryable": True, "deprecatedAndHidden": True},
    {"name": "AuraDefinition", "label": "Aura", "custom": False, "queryable": False, "deprecatedAndHidden": False},
    {"name": "Restricted__c", "label": "Restricted", "custom": True, "queryable": True, "deprecatedAndHidden": False},
]
FIELD_DESCRIPTIONS = {("Warehouse__c", "Capacity__c"): "Maximum number of pallets the warehouse can hold.",("Invoice__c", "Total__c"): "Invoice total including GST, in the account currency.",
                      ("Account", "ERP_Customer_No__c"): "Customer number in SAP S/4HANA; set by the nightly sync."}
OBJECT_DESCRIPTIONS = {"Invoice__c": "Invoices issued to accounts, synced from the billing system."}


def _bearer(authorization: str | None, expected: str):
    if authorization != f"Bearer {expected}":
        raise HTTPException(401, detail=[{"message": "Session expired or invalid", "errorCode": "INVALID_SESSION_ID"}])


@app.post("/services/oauth2/token")
def sf_token(request: Request, grant_type: str = Form(...), client_id: str = Form(None), client_secret: str = Form(None),
             refresh_token: str = Form(None), username: str = Form(None), password: str = Form(None),
             assertion: str = Form(None)):
    base = str(request.base_url).rstrip("/")
    ok = {"access_token": SF_TOKEN, "instance_url": base, "token_type": "Bearer"}
    bad = JSONResponse({"error": "invalid_client", "error_description": "invalid client credentials"}, status_code=400)
    if grant_type == "client_credentials":
        return ok if (client_id, client_secret) == (CLIENT_ID, CLIENT_SECRET) else bad
    if grant_type == "refresh_token":
        return ok if client_id == CLIENT_ID and refresh_token == REFRESH else bad
    if grant_type == "password":
        return ok if (client_id, client_secret, username, password) == (CLIENT_ID, CLIENT_SECRET, USER, PASSWORD) else bad
    if grant_type == "urn:ietf:params:oauth:grant-type:jwt-bearer":
        import jwt  # only needed for the JWT login; the demo runs without pyjwt
        claims = jwt.decode(assertion, options={"verify_signature": False})
        good = claims.get("iss") == CLIENT_ID and claims.get("sub") == USER and claims.get("exp", 0) > time.time()
        return ok if good and jwt.get_unverified_header(assertion)["alg"] == "RS256" else bad
    return bad


@app.get("/services/data/{v}/sobjects")
def sf_global(v: str, authorization: str = Header(None)):
    _bearer(authorization, SF_TOKEN)
    objs = [{"name": n, "label": lab, "custom": c, "queryable": True, "deprecatedAndHidden": False}
            for n, (lab, _p, c, _f) in OBJECTS.items()]
    return {"sobjects": objs + EXTRA_GLOBAL}


@app.get("/services/data/{v}/sobjects/{name}/describe")
def sf_describe(v: str, name: str, authorization: str = Header(None)):
    _bearer(authorization, SF_TOKEN)
    if flaky.get(name) and _count(f"describe:{name}") <= flaky[name]:
        return JSONResponse({"message": "busy"}, status_code=429, headers={"Retry-After": "0"})
    if name not in OBJECTS:
        raise HTTPException(404)
    label, plural, custom, fields = OBJECTS[name]
    return {"name": name, "label": label, "labelPlural": plural, "custom": custom, "keyPrefix": "a0X" if custom else "001",
            "fields": fields, "childRelationships": []}


@app.get("/services/data/{v}/query")
def sf_query(v: str, q: str, authorization: str = Header(None)):
    _bearer(authorization, SF_TOKEN)
    if "FROM Organization" in q:
        return {"done": True, "records": [{"Name": "Acme Healthcare"}]}
    return {"done": True, "records": []}


@app.get("/services/data/{v}/tooling/query")
def sf_tooling(v: str, q: str, authorization: str = Header(None)):
    _bearer(authorization, SF_TOKEN)
    if "FROM EntityDefinition" in q:
        return {"done": True, "records": [{"QualifiedApiName": k, "Description": d}
                                          for k, d in OBJECT_DESCRIPTIONS.items() if f"'{k}'" in q]}
    return {"done": True, "records": [{"EntityDefinition": {"QualifiedApiName": o}, "QualifiedApiName": fld,
                                       "Description": d} for (o, fld), d in FIELD_DESCRIPTIONS.items() if f"'{o}'" in q]}


# ---------------------------------------------------------------- HubSpot
def p(name, label, type_="string", field="text", group="contactinformation", description="", options=(), **kw):
    return {"name": name, "label": label, "type": type_, "fieldType": field, "groupName": group,
            "description": description, "displayOrder": 0, "hubspotDefined": kw.pop("hubspot_defined", True),
            "options": [{"label": o, "value": o.lower().replace(" ", "_"), "hidden": False} for o in options], **kw}


HS_PROPS = {
    "contacts": [p("hs_object_id", "Record ID", "number", "number", modificationMetadata={"readOnlyValue": True}),
                 p("email", "Email", description="A contact's email address", hasUniqueValue=True),
                 p("firstname", "First Name"), p("lastname", "Last Name"),
                 p("lifecyclestage", "Lifecycle Stage", "enumeration", "radio", options=["Subscriber", "Lead", "Customer"]),
                 p("hubspot_owner_id", "Contact owner", "enumeration", "select", referencedObjectType="OWNER"),
                 p("uhid__c", "Hospital UHID", group="patient_info", hubspot_defined=False,
                   description="UHID from the hospital HIS")],
    "companies": [p("hs_object_id", "Record ID", "number", "number"), p("name", "Company name", group="companyinformation"),
                  p("domain", "Company domain name", group="companyinformation"),
                  p("annualrevenue", "Annual Revenue", "number", "number", group="companyinformation")],
    "deals": [p("hs_object_id", "Record ID", "number", "number"), p("dealname", "Deal Name", group="dealinformation"),
              p("amount", "Amount", "number", "number", group="dealinformation"),
              p("dealstage", "Deal Stage", "enumeration", "select", group="dealinformation",
                options=["Appointment scheduled", "Qualified to buy", "Closed won", "Closed lost"]),
              p("closedate", "Close Date", "datetime", "date", group="dealinformation")],
    "tickets": [p("hs_object_id", "Ticket ID", "number", "number"), p("subject", "Ticket name", group="ticketinformation"),
                p("hs_pipeline_stage", "Ticket status", "enumeration", "select", group="ticketinformation",
                  options=["New", "Waiting on contact", "Closed"])],
    "products": [p("hs_object_id", "Record ID", "number", "number"), p("name", "Name", group="productinformation"),
                 p("price", "Unit price", "number", "number", group="productinformation")],
    "line_items": [p("hs_object_id", "Record ID", "number", "number"), p("quantity", "Quantity", "number", "number"),
                   p("hs_product_id", "Product ID", "number", "number")],
    "2-9001": [p("hs_object_id", "Record ID", "number", "number"), p("membership_no", "Membership number", hasUniqueValue=True),
               p("tier", "Tier", "enumeration", "select", options=["Silver", "Gold", "Platinum"])],
}
HS_ASSOC = {("contacts", "companies"): [None, "Billing contact"], ("contacts", "deals"): [None],
            ("companies", "deals"): [None], ("deals", "line_items"): [None], ("contacts", "tickets"): [None],
            ("contacts", "2-9001"): ["Member"]}


@app.get("/account-info/v3/details")
def hs_account(authorization: str = Header(None)):
    _bearer(authorization, HS_TOKEN)
    return {"portalId": 44556677, "timeZone": "Asia/Singapore"}


@app.get("/crm/v3/schemas")
def hs_schemas(authorization: str = Header(None)):
    _bearer(authorization, HS_TOKEN)
    return {"results": [{"name": "memberships", "objectTypeId": "2-9001", "fullyQualifiedName": "p44556677_memberships",
                         "labels": {"singular": "Membership", "plural": "Memberships"},
                         "primaryDisplayProperty": "membership_no", "description": "Loyalty memberships"}]}


@app.get("/crm/v3/properties/{object_type}")
def hs_properties(object_type: str, authorization: str = Header(None)):
    _bearer(authorization, HS_TOKEN)
    if object_type == "quotes":
        return JSONResponse({"status": "error", "message": "This app hasn't been granted all required scopes"},
                            status_code=403)
    if object_type not in HS_PROPS:
        return JSONResponse({"status": "error", "message": "Unable to infer object type"}, status_code=400)
    return {"results": HS_PROPS[object_type]}


@app.get("/crm/v4/associations/{a}/{b}/labels")
def hs_assoc(a: str, b: str, authorization: str = Header(None)):
    _bearer(authorization, HS_TOKEN)
    labels = HS_ASSOC.get((a, b)) or HS_ASSOC.get((b, a))
    return {"results": [{"category": "HUBSPOT_DEFINED" if lab is None else "USER_DEFINED", "typeId": i + 1,
                         "label": lab} for i, lab in enumerate(labels or [])]}


# ---------------------------------------------------------------- helpers
class Server:
    """uvicorn in a background thread."""

    def __init__(self, port: int):
        import uvicorn
        self.port = port
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self):
        self.thread.start()
        for _ in range(100):
            if self.server.started:
                return self
            time.sleep(0.05)
        raise RuntimeError("fake server did not start")

    def __exit__(self, *exc):
        self.server.should_exit = True
        self.thread.join(timeout=5)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"


if __name__ == "__main__":
    import sys

    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
