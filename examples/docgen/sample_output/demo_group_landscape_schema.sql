-- Relational schema for demo_group_landscape
-- Documented: 2026-12-02T02:06:21.250010+00:00 via heuristic
-- Types are as supplied by the source. Inferred foreign keys are emitted commented out at the end;
-- review them before enabling.

-- Source hospital: SQLite, hospital.db, 3.53.1
-- Source cards: DuckDB, card_platform, v2.0.0
-- Source sfdc: Salesforce, Acme Healthcare, API v62.0
-- Source hubspot: HubSpot, HubSpot portal 44556677, CRM v3

CREATE SCHEMA IF NOT EXISTS "hospital.main";

CREATE TABLE "hospital.main"."admissions" (
    "adm_id" INTEGER,
    "pat_id" INTEGER NOT NULL,
    "doc_id" INTEGER,
    "ward_no" TEXT,
    "bed_no" TEXT,
    "adm_dt" TIMESTAMP NOT NULL,
    "dis_dt" TIMESTAMP,
    "prim_dx_icd" TEXT,
    PRIMARY KEY ("adm_id"),
    FOREIGN KEY ("doc_id") REFERENCES "hospital.main"."doctors" ("doc_id"),
    FOREIGN KEY ("pat_id") REFERENCES "hospital.main"."patients" ("pat_id")
);
COMMENT ON TABLE "hospital.main"."admissions" IS 'Stores admissions records.';
COMMENT ON COLUMN "hospital.main"."admissions"."adm_id" IS 'Unique identifier of the admission record.';
COMMENT ON COLUMN "hospital.main"."admissions"."pat_id" IS 'Reference to the related patient record.';
COMMENT ON COLUMN "hospital.main"."admissions"."doc_id" IS 'Reference to the related doctor record.';
COMMENT ON COLUMN "hospital.main"."admissions"."ward_no" IS 'Ward Number recorded for the admission.';
COMMENT ON COLUMN "hospital.main"."admissions"."bed_no" IS 'Bed Number recorded for the admission.';
COMMENT ON COLUMN "hospital.main"."admissions"."adm_dt" IS 'Admission Date for the admission.';
COMMENT ON COLUMN "hospital.main"."admissions"."dis_dt" IS 'Discharge Date for the admission.';
COMMENT ON COLUMN "hospital.main"."admissions"."prim_dx_icd" IS 'Primary Diagnosis ICD of the admission.';

CREATE TABLE "hospital.main"."bills" (
    "bill_id" INTEGER,
    "adm_id" INTEGER,
    "pat_id" INTEGER NOT NULL,
    "bill_dt" DATE,
    "gross_amt" NUMERIC(12, 2),
    "disc_amt" NUMERIC(12, 2),
    "net_amt" NUMERIC(12, 2),
    PRIMARY KEY ("bill_id"),
    FOREIGN KEY ("pat_id") REFERENCES "hospital.main"."patients" ("pat_id"),
    FOREIGN KEY ("adm_id") REFERENCES "hospital.main"."admissions" ("adm_id")
);
COMMENT ON TABLE "hospital.main"."bills" IS 'Stores bills records.';
COMMENT ON COLUMN "hospital.main"."bills"."bill_id" IS 'Unique identifier of the bill record.';
COMMENT ON COLUMN "hospital.main"."bills"."adm_id" IS 'Reference to the related admission record.';
COMMENT ON COLUMN "hospital.main"."bills"."pat_id" IS 'Reference to the related patient record.';
COMMENT ON COLUMN "hospital.main"."bills"."bill_dt" IS 'Bill Date for the bill.';
COMMENT ON COLUMN "hospital.main"."bills"."gross_amt" IS 'Monetary value: gross amount for the bill.';
COMMENT ON COLUMN "hospital.main"."bills"."disc_amt" IS 'Monetary value: discount amount for the bill.';
COMMENT ON COLUMN "hospital.main"."bills"."net_amt" IS 'Monetary value: net amount for the bill.';

CREATE TABLE "hospital.main"."departments" (
    "dept_id" INTEGER,
    "dept_nm" TEXT NOT NULL,
    "floor_no" INTEGER,
    PRIMARY KEY ("dept_id")
);
COMMENT ON TABLE "hospital.main"."departments" IS 'Stores departments records.';
COMMENT ON COLUMN "hospital.main"."departments"."dept_id" IS 'Unique identifier of the department record.';
COMMENT ON COLUMN "hospital.main"."departments"."dept_nm" IS 'Department Name of the department.';
COMMENT ON COLUMN "hospital.main"."departments"."floor_no" IS 'Floor Number recorded for the department.';

CREATE TABLE "hospital.main"."doctors" (
    "doc_id" INTEGER,
    "fname" TEXT,
    "dept_id" INTEGER,
    "reg_no" TEXT,
    "consult_fee" NUMERIC(10, 2),
    PRIMARY KEY ("doc_id"),
    FOREIGN KEY ("dept_id") REFERENCES "hospital.main"."departments" ("dept_id")
);
COMMENT ON TABLE "hospital.main"."doctors" IS 'Stores doctors records.';
COMMENT ON COLUMN "hospital.main"."doctors"."doc_id" IS 'Unique identifier of the doctor record.';
COMMENT ON COLUMN "hospital.main"."doctors"."fname" IS 'First Name of the doctor.';
COMMENT ON COLUMN "hospital.main"."doctors"."dept_id" IS 'Reference to the related department record.';
COMMENT ON COLUMN "hospital.main"."doctors"."reg_no" IS 'Reg Number recorded for the doctor.';
COMMENT ON COLUMN "hospital.main"."doctors"."consult_fee" IS 'Monetary value: consult fee for the doctor.';

CREATE TABLE "hospital.main"."patients" (
    "pat_id" INTEGER,
    "uhid" TEXT NOT NULL,  -- PII
    "fname" TEXT NOT NULL,
    "lname" TEXT,
    "dob" DATE,  -- PII
    "gender" CHAR(1),
    "city" TEXT,
    "created_at" TIMESTAMP,
    PRIMARY KEY ("pat_id")
);
COMMENT ON TABLE "hospital.main"."patients" IS 'One row per patient registered at the hospital, identified by UHID.';
-- patients classification / tags: PII, core, golden-record
COMMENT ON COLUMN "hospital.main"."patients"."pat_id" IS 'Unique identifier of the patient record.';
COMMENT ON COLUMN "hospital.main"."patients"."uhid" IS 'Unique hospital ID printed on the patient card.';
COMMENT ON COLUMN "hospital.main"."patients"."fname" IS 'First Name of the patient.';
COMMENT ON COLUMN "hospital.main"."patients"."lname" IS 'Last Name of the patient.';
COMMENT ON COLUMN "hospital.main"."patients"."dob" IS 'Date of birth.';
COMMENT ON COLUMN "hospital.main"."patients"."gender" IS 'M, F or O.';
COMMENT ON COLUMN "hospital.main"."patients"."city" IS 'City of the patient.';
COMMENT ON COLUMN "hospital.main"."patients"."created_at" IS 'Date and time the patient record was created.';

-- View "hospital.main"."v_current_inpatients" (4 columns) not recreated.

CREATE SCHEMA IF NOT EXISTS "cards.cards";

CREATE TABLE "cards.cards"."card_accounts" (
    "acct_id" BIGINT NOT NULL,
    "hashed_acct_no" VARCHAR NOT NULL,
    "product_cd" VARCHAR,
    "credit_limit" DECIMAL(14,2),
    "open_dt" DATE,
    "status_cd" VARCHAR,
    PRIMARY KEY ("acct_id")
);
COMMENT ON TABLE "cards.cards"."card_accounts" IS 'One row per credit card account';
COMMENT ON COLUMN "cards.cards"."card_accounts"."acct_id" IS 'Unique identifier of the card account record.';
COMMENT ON COLUMN "cards.cards"."card_accounts"."hashed_acct_no" IS 'Hashed Account Number recorded for the card account.';
COMMENT ON COLUMN "cards.cards"."card_accounts"."product_cd" IS 'Classification of the card account: product code.';
COMMENT ON COLUMN "cards.cards"."card_accounts"."credit_limit" IS 'Credit Limit of the card account.';
COMMENT ON COLUMN "cards.cards"."card_accounts"."open_dt" IS 'Open Date for the card account.';
COMMENT ON COLUMN "cards.cards"."card_accounts"."status_cd" IS 'Classification of the card account: status code.';

CREATE TABLE "cards.cards"."offers" (
    "offer_id" INTEGER NOT NULL,
    "acct_id" BIGINT,
    "offer_type" VARCHAR,
    "propensity" DOUBLE,  -- Internal, model-output
    PRIMARY KEY ("offer_id"),
    FOREIGN KEY ("acct_id") REFERENCES "cards.cards"."card_accounts" ("acct_id")
);
COMMENT ON TABLE "cards.cards"."offers" IS 'Stores offers records.';
COMMENT ON COLUMN "cards.cards"."offers"."offer_id" IS 'Unique identifier of the offer record.';
COMMENT ON COLUMN "cards.cards"."offers"."acct_id" IS 'Reference to the related card account record.';
COMMENT ON COLUMN "cards.cards"."offers"."offer_type" IS 'Classification of the offer: offer type.';
COMMENT ON COLUMN "cards.cards"."offers"."propensity" IS 'Model score 0-1 that the customer takes the offer.';

CREATE TABLE "cards.cards"."transactions" (
    "txn_id" BIGINT NOT NULL,
    "acct_id" BIGINT,
    "txn_ts" TIMESTAMP,
    "amt" DECIMAL(14,2),  -- Financial
    "mcc" VARCHAR,
    "merchant_nm" VARCHAR,
    PRIMARY KEY ("txn_id"),
    FOREIGN KEY ("acct_id") REFERENCES "cards.cards"."card_accounts" ("acct_id")
);
COMMENT ON TABLE "cards.cards"."transactions" IS 'Stores transactions records.';
COMMENT ON COLUMN "cards.cards"."transactions"."txn_id" IS 'Unique identifier of the transaction record.';
COMMENT ON COLUMN "cards.cards"."transactions"."acct_id" IS 'Reference to the related card account record.';
COMMENT ON COLUMN "cards.cards"."transactions"."txn_ts" IS 'Transaction Timestamp for the transaction.';
COMMENT ON COLUMN "cards.cards"."transactions"."amt" IS 'Transaction amount in INR.';
COMMENT ON COLUMN "cards.cards"."transactions"."mcc" IS 'Merchant category code (ISO 18245)';
COMMENT ON COLUMN "cards.cards"."transactions"."merchant_nm" IS 'Merchant Name of the transaction.';

CREATE SCHEMA IF NOT EXISTS "sfdc.sobjects";

-- Salesforce object: a landing table for its records; CRM field types mapped to SQL.
CREATE TABLE "sfdc.sobjects"."Account" (
    "Id" VARCHAR(18) NOT NULL,
    "Name" VARCHAR(255) NOT NULL,
    "Type" VARCHAR(255),  -- values: Customer, Partner, Prospect
    "Industry" VARCHAR(255),  -- values: Healthcare, Banking, Retail
    "AnnualRevenue" DECIMAL(18,0),
    "ParentId" VARCHAR(18),
    "OwnerId" VARCHAR(18) NOT NULL,
    "BillingAddress" VARCHAR(1000),
    "ERP_Customer_No__c" VARCHAR(20),
    PRIMARY KEY ("Id"),
    FOREIGN KEY ("ParentId") REFERENCES "sfdc.sobjects"."Account" ("Id")
);
COMMENT ON TABLE "sfdc.sobjects"."Account" IS 'Stores account records.';
COMMENT ON COLUMN "sfdc.sobjects"."Account"."Id" IS 'Unique identifier of the account record.';
COMMENT ON COLUMN "sfdc.sobjects"."Account"."Name" IS 'Name of the account.';
COMMENT ON COLUMN "sfdc.sobjects"."Account"."Type" IS 'Type of the account.';
COMMENT ON COLUMN "sfdc.sobjects"."Account"."Industry" IS 'Industry of the account.';
COMMENT ON COLUMN "sfdc.sobjects"."Account"."AnnualRevenue" IS 'Annual Revenue of the account.';
COMMENT ON COLUMN "sfdc.sobjects"."Account"."ParentId" IS 'Reference to the related account record.';
COMMENT ON COLUMN "sfdc.sobjects"."Account"."OwnerId" IS 'Identifier of the owner associated with this account.';
COMMENT ON COLUMN "sfdc.sobjects"."Account"."BillingAddress" IS 'Billing Address of the account.';
COMMENT ON COLUMN "sfdc.sobjects"."Account"."ERP_Customer_No__c" IS 'Customer number in SAP S/4HANA; set by the nightly sync.';

-- Salesforce object: a landing table for its records; CRM field types mapped to SQL.
CREATE TABLE "sfdc.sobjects"."Contact" (
    "Id" VARCHAR(18) NOT NULL,
    "AccountId" VARCHAR(18),
    "FirstName" VARCHAR(40),
    "LastName" VARCHAR(80) NOT NULL,
    "Email" VARCHAR(80),
    "Birthdate" DATE,
    "HasOptedOutOfEmail" BOOLEAN NOT NULL,
    PRIMARY KEY ("Id"),
    FOREIGN KEY ("AccountId") REFERENCES "sfdc.sobjects"."Account" ("Id")
);
COMMENT ON TABLE "sfdc.sobjects"."Contact" IS 'Stores contact records.';
COMMENT ON COLUMN "sfdc.sobjects"."Contact"."Id" IS 'Unique identifier of the contact record.';
COMMENT ON COLUMN "sfdc.sobjects"."Contact"."AccountId" IS 'Reference to the related account record.';
COMMENT ON COLUMN "sfdc.sobjects"."Contact"."FirstName" IS 'First Name of the contact.';
COMMENT ON COLUMN "sfdc.sobjects"."Contact"."LastName" IS 'Last Name of the contact.';
COMMENT ON COLUMN "sfdc.sobjects"."Contact"."Email" IS 'Email of the contact.';
COMMENT ON COLUMN "sfdc.sobjects"."Contact"."Birthdate" IS 'Birthdate of the contact.';
COMMENT ON COLUMN "sfdc.sobjects"."Contact"."HasOptedOutOfEmail" IS 'Indicates whether the contact has opted out of email.';

-- Salesforce object: a landing table for its records; CRM field types mapped to SQL.
CREATE TABLE "sfdc.sobjects"."Invoice__c" (
    "Id" VARCHAR(18) NOT NULL,
    "Name" VARCHAR(80) NOT NULL,
    "Account__c" VARCHAR(18) NOT NULL,
    "Total__c" DECIMAL(16,2),
    "Status__c" VARCHAR(255),  -- values: Draft, Sent, Paid, Void
    PRIMARY KEY ("Id"),
    FOREIGN KEY ("Account__c") REFERENCES "sfdc.sobjects"."Account" ("Id")
);
COMMENT ON TABLE "sfdc.sobjects"."Invoice__c" IS 'Invoices issued to accounts, synced from the billing system.';
COMMENT ON COLUMN "sfdc.sobjects"."Invoice__c"."Id" IS 'Unique identifier of the invoice c record.';
COMMENT ON COLUMN "sfdc.sobjects"."Invoice__c"."Name" IS 'Name of the invoice c.';
COMMENT ON COLUMN "sfdc.sobjects"."Invoice__c"."Account__c" IS 'Reference to the related account record.';
COMMENT ON COLUMN "sfdc.sobjects"."Invoice__c"."Total__c" IS 'Invoice total including GST, in the account currency.';
COMMENT ON COLUMN "sfdc.sobjects"."Invoice__c"."Status__c" IS 'Status C of the invoice c.';

-- Salesforce object: a landing table for its records; CRM field types mapped to SQL.
CREATE TABLE "sfdc.sobjects"."Opportunity" (
    "Id" VARCHAR(18) NOT NULL,
    "AccountId" VARCHAR(18),
    "StageName" VARCHAR(255) NOT NULL,  -- values: Prospecting, Qualification, Proposal, Negotiation, Closed Won, Closed Lost, On Hold
    "Amount" DECIMAL(18,2),
    "Probability" DECIMAL(3,0),
    "CloseDate" DATE NOT NULL,
    "Expected_Margin__c" DECIMAL(16,2),
    PRIMARY KEY ("Id"),
    FOREIGN KEY ("AccountId") REFERENCES "sfdc.sobjects"."Account" ("Id")
);
COMMENT ON TABLE "sfdc.sobjects"."Opportunity" IS 'Stores opportunity records.';
COMMENT ON COLUMN "sfdc.sobjects"."Opportunity"."Id" IS 'Unique identifier of the opportunity record.';
COMMENT ON COLUMN "sfdc.sobjects"."Opportunity"."AccountId" IS 'Reference to the related account record.';
COMMENT ON COLUMN "sfdc.sobjects"."Opportunity"."StageName" IS 'Stage Name of the opportunity.';
COMMENT ON COLUMN "sfdc.sobjects"."Opportunity"."Amount" IS 'Amount of the opportunity.';
COMMENT ON COLUMN "sfdc.sobjects"."Opportunity"."Probability" IS 'Probability of the opportunity.';
COMMENT ON COLUMN "sfdc.sobjects"."Opportunity"."CloseDate" IS 'Close Date for the opportunity.';
COMMENT ON COLUMN "sfdc.sobjects"."Opportunity"."Expected_Margin__c" IS 'Expected Margin C of the opportunity.';

CREATE SCHEMA IF NOT EXISTS "hubspot.crm";

-- HubSpot object: a landing table for its records; CRM field types mapped to SQL.
-- Association: contacts <-> companies (Billing contact, Unlabelled); many-to-many, needs a junction table
-- Association: contacts <-> deals (Unlabelled); many-to-many, needs a junction table
-- Association: contacts <-> memberships (Member); many-to-many, needs a junction table
CREATE TABLE "hubspot.crm"."contacts" (
    "hs_object_id" DECIMAL(38,9) NOT NULL,
    "email" VARCHAR(1000),  -- match-key
    "firstname" VARCHAR(1000),
    "hubspot_owner_id" VARCHAR(1000),
    "lastname" VARCHAR(1000),
    "lifecyclestage" VARCHAR(1000),  -- values: subscriber, lead, customer
    "uhid__c" VARCHAR(1000),
    PRIMARY KEY ("hs_object_id")
);
COMMENT ON TABLE "hubspot.crm"."contacts" IS 'Stores contacts records.';
COMMENT ON COLUMN "hubspot.crm"."contacts"."hs_object_id" IS 'Unique identifier of the contact record.';
COMMENT ON COLUMN "hubspot.crm"."contacts"."email" IS 'Primary email; used as the CDP match key.';
COMMENT ON COLUMN "hubspot.crm"."contacts"."firstname" IS 'Firstname of the contact.';
COMMENT ON COLUMN "hubspot.crm"."contacts"."hubspot_owner_id" IS 'Identifier of the hubspot owner associated with this contact.';
COMMENT ON COLUMN "hubspot.crm"."contacts"."lastname" IS 'Lastname of the contact.';
COMMENT ON COLUMN "hubspot.crm"."contacts"."lifecyclestage" IS 'Lifecyclestage of the contact.';
COMMENT ON COLUMN "hubspot.crm"."contacts"."uhid__c" IS 'UHID from the hospital HIS';

-- HubSpot object: a landing table for its records; CRM field types mapped to SQL.
-- Association: companies <-> contacts (Billing contact, Unlabelled); many-to-many, needs a junction table
-- Association: companies <-> deals (Unlabelled); many-to-many, needs a junction table
CREATE TABLE "hubspot.crm"."companies" (
    "hs_object_id" DECIMAL(38,9) NOT NULL,
    "annualrevenue" DECIMAL(38,9),
    "domain" VARCHAR(1000),
    "name" VARCHAR(1000),
    PRIMARY KEY ("hs_object_id")
);
COMMENT ON TABLE "hubspot.crm"."companies" IS 'Stores companies records.';
COMMENT ON COLUMN "hubspot.crm"."companies"."hs_object_id" IS 'Unique identifier of the company record.';
COMMENT ON COLUMN "hubspot.crm"."companies"."annualrevenue" IS 'Annualrevenue of the company.';
COMMENT ON COLUMN "hubspot.crm"."companies"."domain" IS 'Domain of the company.';
COMMENT ON COLUMN "hubspot.crm"."companies"."name" IS 'Name of the company.';

-- HubSpot object: a landing table for its records; CRM field types mapped to SQL.
-- Association: deals <-> contacts (Unlabelled); many-to-many, needs a junction table
-- Association: deals <-> companies (Unlabelled); many-to-many, needs a junction table
CREATE TABLE "hubspot.crm"."deals" (
    "hs_object_id" DECIMAL(38,9) NOT NULL,
    "amount" DECIMAL(38,9),
    "closedate" TIMESTAMP,
    "dealname" VARCHAR(1000),
    "dealstage" VARCHAR(1000),  -- values: appointment_scheduled, qualified_to_buy, closed_won, closed_lost
    PRIMARY KEY ("hs_object_id")
);
COMMENT ON TABLE "hubspot.crm"."deals" IS 'Stores deals records.';
COMMENT ON COLUMN "hubspot.crm"."deals"."hs_object_id" IS 'Unique identifier of the deal record.';
COMMENT ON COLUMN "hubspot.crm"."deals"."amount" IS 'Amount of the deal.';
COMMENT ON COLUMN "hubspot.crm"."deals"."closedate" IS 'Closedate of the deal.';
COMMENT ON COLUMN "hubspot.crm"."deals"."dealname" IS 'Dealname of the deal.';
COMMENT ON COLUMN "hubspot.crm"."deals"."dealstage" IS 'Dealstage of the deal.';

-- HubSpot object: a landing table for its records; CRM field types mapped to SQL.
-- Association: memberships <-> contacts (Member); many-to-many, needs a junction table
CREATE TABLE "hubspot.crm"."memberships" (
    "hs_object_id" DECIMAL(38,9) NOT NULL,
    "membership_no" VARCHAR(1000),
    "tier" VARCHAR(1000),  -- values: silver, gold, platinum
    PRIMARY KEY ("hs_object_id")
);
COMMENT ON TABLE "hubspot.crm"."memberships" IS 'Loyalty memberships';
COMMENT ON COLUMN "hubspot.crm"."memberships"."hs_object_id" IS 'Unique identifier of the membership record.';
COMMENT ON COLUMN "hubspot.crm"."memberships"."membership_no" IS 'Membership Number recorded for the membership.';
COMMENT ON COLUMN "hubspot.crm"."memberships"."tier" IS 'Tier of the membership.';
