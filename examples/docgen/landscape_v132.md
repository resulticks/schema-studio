# Schema: demo_group_landscape

- **Extracted:** 2026-11-15 09:58:28 UTC
- **Contents:** 4 schema(s), 17 table(s), 1 view(s), 105 column(s), 13 foreign key(s)
- **Described:** 4 of 18 tables/views, 9 of 105 columns

## Sources

| Source   | Type       | Database                | Version   | Schemas | Tables | Views |
| -------- | ---------- | ----------------------- | --------- | ------: | -----: | ----: |
| hospital | sqlite     | hospital.db             | 3.53.1    |       1 |      5 |     1 |
| cards    | duckdb     | card_platform           | v2.0.0    |       1 |      3 |     0 |
| sfdc     | salesforce | Acme Healthcare         | API v62.0 |       1 |      5 |     0 |
| hubspot  | hubspot    | HubSpot portal 44556677 | CRM v3    |       1 |      4 |     0 |

# Source `hospital`

sqlite · database `hospital.db` · version 3.53.1

## Schema `main`

### Table `admissions`

|   # | Column        | Type      | Nullable | Default | Keys                                 | Description |
| --: | ------------- | --------- | -------- | ------- | ------------------------------------ | ----------- |
|   1 | `adm_id`      | INTEGER   | yes      |         | PK                                   |             |
|   2 | `pat_id`      | INTEGER   | no       |         | FK -> hospital.main.patients(pat_id) |             |
|   3 | `doc_id`      | INTEGER   | yes      |         | FK -> hospital.main.doctors(doc_id)  |             |
|   4 | `ward_no`     | TEXT      | yes      |         |                                      |             |
|   5 | `bed_no`      | TEXT      | yes      |         |                                      |             |
|   6 | `adm_dt`      | TIMESTAMP | no       |         |                                      |             |
|   7 | `dis_dt`      | TIMESTAMP | yes      |         |                                      |             |
|   8 | `prim_dx_icd` | TEXT      | yes      |         |                                      |             |

### Table `bills`

|   # | Column      | Type           | Nullable | Default | Keys                                   | Description |
| --: | ----------- | -------------- | -------- | ------- | -------------------------------------- | ----------- |
|   1 | `bill_id`   | INTEGER        | yes      |         | PK                                     |             |
|   2 | `adm_id`    | INTEGER        | yes      |         | FK -> hospital.main.admissions(adm_id) |             |
|   3 | `pat_id`    | INTEGER        | no       |         | FK -> hospital.main.patients(pat_id)   |             |
|   4 | `bill_dt`   | DATE           | yes      |         |                                        |             |
|   5 | `gross_amt` | NUMERIC(12, 2) | yes      |         |                                        |             |
|   6 | `disc_amt`  | NUMERIC(12, 2) | yes      |         |                                        |             |
|   7 | `net_amt`   | NUMERIC(12, 2) | yes      |         |                                        |             |

### Table `departments`

|   # | Column     | Type    | Nullable | Default | Keys | Description |
| --: | ---------- | ------- | -------- | ------- | ---- | ----------- |
|   1 | `dept_id`  | INTEGER | yes      |         | PK   |             |
|   2 | `dept_nm`  | TEXT    | no       |         |      |             |
|   3 | `floor_no` | INTEGER | yes      |         |      |             |

### Table `doctors`

|   # | Column        | Type           | Nullable | Default | Keys                                     | Description |
| --: | ------------- | -------------- | -------- | ------- | ---------------------------------------- | ----------- |
|   1 | `doc_id`      | INTEGER        | yes      |         | PK                                       |             |
|   2 | `fname`       | TEXT           | yes      |         |                                          |             |
|   3 | `dept_id`     | INTEGER        | yes      |         | FK -> hospital.main.departments(dept_id) |             |
|   4 | `reg_no`      | TEXT           | yes      |         |                                          |             |
|   5 | `consult_fee` | NUMERIC(10, 2) | yes      |         |                                          |             |

### Table `patients`

**Business name:** Patient · **Classification:** PII · **Tags:** core, golden-record

One row per patient registered at the hospital, identified by UHID.

|   # | Column       | Business Name | Type      | Nullable | Default | Keys | Description                                     | Classification |
| --: | ------------ | ------------- | --------- | -------- | ------- | ---- | ----------------------------------------------- | -------------- |
|   1 | `pat_id`     |               | INTEGER   | yes      |         | PK   |                                                 |                |
|   2 | `uhid`       |               | TEXT      | no       |         |      | Unique hospital ID printed on the patient card. | PII            |
|   3 | `fname`      |               | TEXT      | no       |         |      |                                                 |                |
|   4 | `lname`      |               | TEXT      | yes      |         |      |                                                 |                |
|   5 | `dob`        | Date of Birth | DATE      | yes      |         |      | Date of birth.                                  | PII            |
|   6 | `gender`     |               | CHAR(1)   | yes      |         |      | M, F or O.                                      |                |
|   7 | `city`       |               | TEXT      | yes      |         |      |                                                 |                |
|   8 | `created_at` |               | TIMESTAMP | yes      |         |      |                                                 |                |

### View `v_current_inpatients`

|   # | Column    | Type    | Nullable | Description |
| --: | --------- | ------- | -------- | ----------- |
|   1 | `adm_id`  | INTEGER | yes      |             |
|   2 | `uhid`    | TEXT    | yes      |             |
|   3 | `fname`   | TEXT    | yes      |             |
|   4 | `ward_no` | TEXT    | yes      |             |

# Source `cards`

duckdb · database `card_platform` · version v2.0.0

## Schema `cards`

### Table `card_accounts`

One row per credit card account

|   # | Column           | Type          | Nullable | Default | Keys | Description |
| --: | ---------------- | ------------- | -------- | ------- | ---- | ----------- |
|   1 | `acct_id`        | BIGINT        | no       |         | PK   |             |
|   2 | `hashed_acct_no` | VARCHAR       | no       |         |      |             |
|   3 | `product_cd`     | VARCHAR       | yes      |         |      |             |
|   4 | `credit_limit`   | DECIMAL(14,2) | yes      |         |      |             |
|   5 | `open_dt`        | DATE          | yes      |         |      |             |
|   6 | `status_cd`      | VARCHAR       | yes      |         |      |             |

### Table `offers`

|   # | Column       | Type    | Nullable | Default | Keys                                     | Description |
| --: | ------------ | ------- | -------- | ------- | ---------------------------------------- | ----------- |
|   1 | `offer_id`   | INTEGER | no       |         | PK                                       |             |
|   2 | `acct_id`    | BIGINT  | yes      |         | FK -> cards.cards.card_accounts(acct_id) |             |
|   3 | `offer_type` | VARCHAR | yes      |         |                                          |             |
|   4 | `propensity` | DOUBLE  | yes      |         |                                          |             |

### Table `transactions`

|   # | Column        | Type          | Nullable | Default | Keys                                     | Description                        | Classification |
| --: | ------------- | ------------- | -------- | ------- | ---------------------------------------- | ---------------------------------- | -------------- |
|   1 | `txn_id`      | BIGINT        | no       |         | PK                                       |                                    |                |
|   2 | `acct_id`     | BIGINT        | yes      |         | FK -> cards.cards.card_accounts(acct_id) |                                    |                |
|   3 | `txn_ts`      | TIMESTAMP     | yes      |         |                                          |                                    |                |
|   4 | `amt`         | DECIMAL(14,2) | yes      |         |                                          | Transaction amount in INR.         | Financial      |
|   5 | `mcc`         | VARCHAR       | yes      |         |                                          | Merchant category code (ISO 18245) |                |
|   6 | `merchant_nm` | VARCHAR       | yes      |         |                                          |                                    |                |

# Source `sfdc`

salesforce · database `Acme Healthcare` · version API v62.0

## Schema `sobjects`

### Table `Account`

**Business name:** Account

|   # | Column               | Business Name     | Type           | Nullable | Default | Keys                                | Description                                              |
| --: | -------------------- | ----------------- | -------------- | -------- | ------- | ----------------------------------- | -------------------------------------------------------- |
|   1 | `Id`                 | Account ID        | id             | no       |         | PK                                  |                                                          |
|   2 | `Name`               | Account Name      | string(255)    | no       |         |                                     |                                                          |
|   3 | `Type`               | Account Type      | picklist(255)  | yes      |         | values: Customer, Partner, Prospect |                                                          |
|   4 | `Industry`           | Industry          | picklist(255)  | yes      |         | values: Healthcare, Banking, Retail |                                                          |
|   5 | `AnnualRevenue`      | Annual Revenue    | currency(18,0) | yes      |         |                                     |                                                          |
|   6 | `ParentId`           | Parent Account ID | reference      | yes      |         | FK -> sfdc.sobjects.Account(Id)     |                                                          |
|   7 | `OwnerId`            | Owner ID          | reference      | no       |         |                                     |                                                          |
|   8 | `BillingAddress`     | Billing Address   | address        | yes      |         |                                     |                                                          |
|   9 | `ERP_Customer_No__c` | ERP Customer No   | string(20)     | yes      |         |                                     | Customer number in SAP S/4HANA; set by the nightly sync. |

**Indexes:** `Account.ERP_Customer_No__c` (ERP_Customer_No__c) unique

### Table `Contact`

**Business name:** Contact

|   # | Column               | Business Name | Type       | Nullable | Default | Keys                            | Description |
| --: | -------------------- | ------------- | ---------- | -------- | ------- | ------------------------------- | ----------- |
|   1 | `Id`                 | Contact ID    | id         | no       |         | PK                              |             |
|   2 | `AccountId`          | Account ID    | reference  | yes      |         | FK -> sfdc.sobjects.Account(Id) |             |
|   3 | `FirstName`          | First Name    | string(40) | yes      |         |                                 |             |
|   4 | `LastName`           | Last Name     | string(80) | no       |         |                                 |             |
|   5 | `Email`              | Email         | email(80)  | yes      |         |                                 |             |
|   6 | `Birthdate`          | Birthdate     | date       | yes      |         |                                 |             |
|   7 | `HasOptedOutOfEmail` | Email Opt Out | boolean    | no       | False   |                                 |             |

### Table `Invoice__c`

**Business name:** Invoice

Invoices issued to accounts, synced from the billing system.

|   # | Column       | Business Name  | Type           | Nullable | Default | Keys                            | Description                                           |
| --: | ------------ | -------------- | -------------- | -------- | ------- | ------------------------------- | ----------------------------------------------------- |
|   1 | `Id`         | Record ID      | id             | no       |         | PK                              |                                                       |
|   2 | `Name`       | Invoice Number | string(80)     | no       |         | auto-increment                  |                                                       |
|   3 | `Account__c` | Account        | reference      | no       |         | FK -> sfdc.sobjects.Account(Id) |                                                       |
|   4 | `Total__c`   | Total          | currency(16,2) | yes      |         |                                 | Invoice total including GST, in the account currency. |
|   5 | `Status__c`  | Status         | picklist(255)  | yes      |         | values: Draft, Sent, Paid, Void |                                                       |

### Table `Lead`

**Business name:** Lead

|   # | Column               | Business Name        | Type          | Nullable | Default | Keys                                                                                          | Description |
| --: | -------------------- | -------------------- | ------------- | -------- | ------- | --------------------------------------------------------------------------------------------- | ----------- |
|   1 | `Id`                 | Lead ID              | id            | no       |         | PK                                                                                            |             |
|   2 | `FirstName`          | First Name           | string(40)    | yes      |         |                                                                                               |             |
|   3 | `LastName`           | Last Name            | string(80)    | no       |         |                                                                                               |             |
|   4 | `Company`            | Company              | string(255)   | no       |         |                                                                                               |             |
|   5 | `Status`             | Lead Status          | picklist(255) | no       |         | values: Open - Not Contacted, Working - Contacted, Closed - Converted, Closed - Not Converted |             |
|   6 | `ConvertedAccountId` | Converted Account ID | reference     | yes      |         | FK -> sfdc.sobjects.Account(Id)                                                               |             |
|   7 | `ConvertedContactId` | Converted Contact ID | reference     | yes      |         | FK -> sfdc.sobjects.Contact(Id)                                                               |             |

### Table `Opportunity`

**Business name:** Opportunity

|   # | Column               | Business Name   | Type           | Nullable | Default | Keys                                                                                         | Description |
| --: | -------------------- | --------------- | -------------- | -------- | ------- | -------------------------------------------------------------------------------------------- | ----------- |
|   1 | `Id`                 | Opportunity ID  | id             | no       |         | PK                                                                                           |             |
|   2 | `AccountId`          | Account ID      | reference      | yes      |         | FK -> sfdc.sobjects.Account(Id)                                                              |             |
|   3 | `StageName`          | Stage           | picklist(255)  | no       |         | values: Prospecting, Qualification, Proposal, Negotiation, Closed Won, Closed Lost (+1 more) |             |
|   4 | `Amount`             | Amount          | currency(18,2) | yes      |         |                                                                                              |             |
|   5 | `Probability`        | Probability (%) | percent(3,0)   | yes      |         |                                                                                              |             |
|   6 | `CloseDate`          | Close Date      | date           | no       |         |                                                                                              |             |
|   7 | `Expected_Margin__c` | Expected Margin | currency(16,2) | yes      |         |                                                                                              |             |

# Source `hubspot`

hubspot · database `HubSpot portal 44556677` · version CRM v3

## Schema `crm`

### Table `contacts`

**Business name:** Contacts

|   # | Column             | Business Name   | Type                 | Nullable | Default | Keys                               | Description                               | Classification |
| --: | ------------------ | --------------- | -------------------- | -------- | ------- | ---------------------------------- | ----------------------------------------- | -------------- |
|   1 | `hs_object_id`     | Record ID       | number               | no       |         | PK                                 |                                           |                |
|   2 | `email`            | Email           | string               | yes      |         |                                    | Primary email; used as the CDP match key. | match-key      |
|   3 | `firstname`        | First Name      | string               | yes      |         |                                    |                                           |                |
|   4 | `hubspot_owner_id` | Contact owner   | enumeration (select) | yes      |         |                                    |                                           |                |
|   5 | `lastname`         | Last Name       | string               | yes      |         |                                    |                                           |                |
|   6 | `lifecyclestage`   | Lifecycle Stage | enumeration (radio)  | yes      |         | values: subscriber, lead, customer |                                           |                |
|   7 | `uhid__c`          | Hospital UHID   | string               | yes      |         |                                    | UHID from the hospital HIS                |                |

**Associations:** companies (Billing contact, Unlabelled); deals; memberships (Member)

**Indexes:** `contacts.email` (email) unique

### Table `companies`

**Business name:** Companies

|   # | Column          | Business Name       | Type   | Nullable | Default | Keys | Description |
| --: | --------------- | ------------------- | ------ | -------- | ------- | ---- | ----------- |
|   1 | `hs_object_id`  | Record ID           | number | no       |         | PK   |             |
|   2 | `annualrevenue` | Annual Revenue      | number | yes      |         |      |             |
|   3 | `domain`        | Company domain name | string | yes      |         |      |             |
|   4 | `name`          | Company name        | string | yes      |         |      |             |

**Associations:** contacts (Billing contact, Unlabelled); deals

### Table `deals`

**Business name:** Deals

|   # | Column         | Business Name | Type                 | Nullable | Default | Keys                                                                     | Description |
| --: | -------------- | ------------- | -------------------- | -------- | ------- | ------------------------------------------------------------------------ | ----------- |
|   1 | `hs_object_id` | Record ID     | number               | no       |         | PK                                                                       |             |
|   2 | `amount`       | Amount        | number               | yes      |         |                                                                          |             |
|   3 | `closedate`    | Close Date    | datetime (date)      | yes      |         |                                                                          |             |
|   4 | `dealname`     | Deal Name     | string               | yes      |         |                                                                          |             |
|   5 | `dealstage`    | Deal Stage    | enumeration (select) | yes      |         | values: appointment_scheduled, qualified_to_buy, closed_won, closed_lost |             |

**Associations:** contacts; companies

### Table `memberships`

**Business name:** Memberships

Loyalty memberships

|   # | Column          | Business Name     | Type                 | Nullable | Default | Keys                           | Description |
| --: | --------------- | ----------------- | -------------------- | -------- | ------- | ------------------------------ | ----------- |
|   1 | `hs_object_id`  | Record ID         | number               | no       |         | PK                             |             |
|   2 | `membership_no` | Membership number | string               | yes      |         |                                |             |
|   3 | `tier`          | Tier              | enumeration (select) | yes      |         | values: silver, gold, platinum |             |

**Associations:** contacts (Member)

**Indexes:** `memberships.membership_no` (membership_no) unique
