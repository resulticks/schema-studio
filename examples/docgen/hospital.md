# Schema: hospital.db

- **Source:** sqlite 3.45.1
- **Extracted:** 2026-11-13 13:29:07 UTC
- **Contents:** 1 schema(s), 14 table(s), 1 view(s), 107 column(s), 7 foreign key(s)

## Schema `main`

### Table `admissions`

|   # | Column        | Type      | Nullable | Default | Notes                       |
| --: | ------------- | --------- | -------- | ------- | --------------------------- |
|   1 | `adm_id`      | INTEGER   | yes      |         | PK                          |
|   2 | `pat_id`      | INTEGER   | no       |         | FK -> main.patients(pat_id) |
|   3 | `doc_id`      | INTEGER   | yes      |         | FK -> main.doctors(doc_id)  |
|   4 | `dept_id`     | INTEGER   | yes      |         |                             |
|   5 | `ward_no`     | TEXT      | yes      |         |                             |
|   6 | `bed_no`      | TEXT      | yes      |         |                             |
|   7 | `adm_dt`      | TIMESTAMP | no       |         |                             |
|   8 | `dis_dt`      | TIMESTAMP | yes      |         |                             |
|   9 | `adm_type_cd` | TEXT      | yes      |         |                             |
|  10 | `prim_dx_icd` | TEXT      | yes      |         |                             |
|  11 | `status_cd`   | TEXT      | yes      |         |                             |

### Table `audit_log`

|   # | Column       | Type      | Nullable | Default | Notes |
| --: | ------------ | --------- | -------- | ------- | ----- |
|   1 | `log_id`     | INTEGER   | yes      |         | PK    |
|   2 | `usr_id`     | INTEGER   | yes      |         |       |
|   3 | `action_cd`  | TEXT      | yes      |         |       |
|   4 | `entity_nm`  | TEXT      | yes      |         |       |
|   5 | `entity_key` | TEXT      | yes      |         |       |
|   6 | `log_ts`     | TIMESTAMP | yes      |         |       |

### Table `bill_items`

|   # | Column       | Type           | Nullable | Default | Notes                         |
| --: | ------------ | -------------- | -------- | ------- | ----------------------------- |
|   1 | `bill_id`    | INTEGER        | yes      |         | PK; FK -> main.bills(bill_id) |
|   2 | `line_no`    | INTEGER        | yes      |         | PK                            |
|   3 | `svc_cd`     | TEXT           | yes      |         |                               |
|   4 | `qty`        | INTEGER        | yes      |         |                               |
|   5 | `unit_price` | NUMERIC(10, 2) | yes      |         |                               |
|   6 | `line_amt`   | NUMERIC(12, 2) | yes      |         |                               |

### Table `bills`

|   # | Column          | Type           | Nullable | Default | Notes |
| --: | --------------- | -------------- | -------- | ------- | ----- |
|   1 | `bill_id`       | INTEGER        | yes      |         | PK    |
|   2 | `adm_id`        | INTEGER        | yes      |         |       |
|   3 | `pat_id`        | INTEGER        | no       |         |       |
|   4 | `bill_dt`       | DATE           | yes      |         |       |
|   5 | `gross_amt`     | NUMERIC(12, 2) | yes      |         |       |
|   6 | `disc_amt`      | NUMERIC(12, 2) | yes      |         |       |
|   7 | `net_amt`       | NUMERIC(12, 2) | yes      |         |       |
|   8 | `payer_cd`      | TEXT           | yes      |         |       |
|   9 | `ins_policy_no` | TEXT           | yes      |         |       |

### Table `departments`

|   # | Column       | Type    | Nullable | Default | Notes |
| --: | ------------ | ------- | -------- | ------- | ----- |
|   1 | `dept_id`    | INTEGER | yes      |         | PK    |
|   2 | `dept_nm`    | TEXT    | no       |         |       |
|   3 | `floor_no`   | INTEGER | yes      |         |       |
|   4 | `hod_emp_id` | INTEGER | yes      |         |       |

### Table `doctors`

|   # | Column        | Type           | Nullable | Default | Notes                        |
| --: | ------------- | -------------- | -------- | ------- | ---------------------------- |
|   1 | `doc_id`      | INTEGER        | yes      |         | PK                           |
|   2 | `emp_id`      | INTEGER        | no       |         | FK -> main.employees(emp_id) |
|   3 | `spec_cd`     | TEXT           | yes      |         |                              |
|   4 | `reg_no`      | TEXT           | yes      |         |                              |
|   5 | `consult_fee` | NUMERIC(10, 2) | yes      |         |                              |

### Table `employees`

|   # | Column      | Type    | Nullable | Default | Notes                           |
| --: | ----------- | ------- | -------- | ------- | ------------------------------- |
|   1 | `emp_id`    | INTEGER | yes      |         | PK                              |
|   2 | `fname`     | TEXT    | yes      |         |                                 |
|   3 | `lname`     | TEXT    | yes      |         |                                 |
|   4 | `dept_id`   | INTEGER | yes      |         | FK -> main.departments(dept_id) |
|   5 | `desig_cd`  | TEXT    | yes      |         |                                 |
|   6 | `join_dt`   | DATE    | yes      |         |                                 |
|   7 | `mob_no`    | TEXT    | yes      |         |                                 |
|   8 | `email`     | TEXT    | yes      |         |                                 |
|   9 | `is_active` | INTEGER | yes      | 1       |                                 |

### Table `lab_orders`

|   # | Column         | Type      | Nullable | Default | Notes                         |
| --: | -------------- | --------- | -------- | ------- | ----------------------------- |
|   1 | `order_id`     | INTEGER   | yes      |         | PK                            |
|   2 | `adm_id`       | INTEGER   | yes      |         | FK -> main.admissions(adm_id) |
|   3 | `visit_id`     | INTEGER   | yes      |         |                               |
|   4 | `test_cd`      | TEXT      | no       |         |                               |
|   5 | `ordered_by`   | INTEGER   | yes      |         |                               |
|   6 | `order_ts`     | TIMESTAMP | yes      |         |                               |
|   7 | `priority_flg` | TEXT      | yes      |         |                               |

### Table `lab_results`

|   # | Column         | Type      | Nullable | Default | Notes                           |
| --: | -------------- | --------- | -------- | ------- | ------------------------------- |
|   1 | `result_id`    | INTEGER   | yes      |         | PK                              |
|   2 | `order_id`     | INTEGER   | no       |         | FK -> main.lab_orders(order_id) |
|   3 | `param_nm`     | TEXT      | yes      |         |                                 |
|   4 | `result_val`   | TEXT      | yes      |         |                                 |
|   5 | `uom`          | TEXT      | yes      |         |                                 |
|   6 | `ref_range`    | TEXT      | yes      |         |                                 |
|   7 | `abnormal_flg` | INTEGER   | yes      |         |                                 |
|   8 | `result_ts`    | TIMESTAMP | yes      |         |                                 |

### Table `opd_visits`

|   # | Column            | Type      | Nullable | Default | Notes |
| --: | ----------------- | --------- | -------- | ------- | ----- |
|   1 | `visit_id`        | INTEGER   | yes      |         | PK    |
|   2 | `pat_id`          | INTEGER   | no       |         |       |
|   3 | `doc_id`          | INTEGER   | yes      |         |       |
|   4 | `visit_dt`        | TIMESTAMP | yes      |         |       |
|   5 | `chief_complaint` | TEXT      | yes      |         |       |
|   6 | `followup_dt`     | DATE      | yes      |         |       |

### Table `patients`

|   # | Column       | Type      | Nullable | Default           | Notes |
| --: | ------------ | --------- | -------- | ----------------- | ----- |
|   1 | `pat_id`     | INTEGER   | yes      |                   | PK    |
|   2 | `uhid`       | TEXT      | no       |                   |       |
|   3 | `fname`      | TEXT      | no       |                   |       |
|   4 | `lname`      | TEXT      | yes      |                   |       |
|   5 | `dob`        | DATE      | yes      |                   |       |
|   6 | `gender`     | CHAR(1)   | yes      |                   |       |
|   7 | `mob_no`     | TEXT      | yes      |                   |       |
|   8 | `addr_line1` | TEXT      | yes      |                   |       |
|   9 | `city`       | TEXT      | yes      |                   |       |
|  10 | `pincode`    | TEXT      | yes      |                   |       |
|  11 | `blood_grp`  | TEXT      | yes      |                   |       |
|  12 | `created_at` | TIMESTAMP | yes      | CURRENT_TIMESTAMP |       |

### Table `payments`

|   # | Column        | Type           | Nullable | Default | Notes |
| --: | ------------- | -------------- | -------- | ------- | ----- |
|   1 | `pmt_id`      | INTEGER        | yes      |         | PK    |
|   2 | `bill_id`     | INTEGER        | yes      |         |       |
|   3 | `pmt_dt`      | TIMESTAMP      | yes      |         |       |
|   4 | `pmt_mode_cd` | TEXT           | yes      |         |       |
|   5 | `amt`         | NUMERIC(12, 2) | yes      |         |       |
|   6 | `txn_ref`     | TEXT           | yes      |         |       |

### Table `pharmacy_items`

|   # | Column        | Type           | Nullable | Default | Notes |
| --: | ------------- | -------------- | -------- | ------- | ----- |
|   1 | `item_cd`     | TEXT           | yes      |         | PK    |
|   2 | `item_nm`     | TEXT           | yes      |         |       |
|   3 | `generic_nm`  | TEXT           | yes      |         |       |
|   4 | `form_cd`     | TEXT           | yes      |         |       |
|   5 | `mrp`         | NUMERIC(10, 2) | yes      |         |       |
|   6 | `reorder_lvl` | INTEGER        | yes      |         |       |

### Table `prescriptions`

|   # | Column          | Type    | Nullable | Default | Notes |
| --: | --------------- | ------- | -------- | ------- | ----- |
|   1 | `rx_id`         | INTEGER | yes      |         | PK    |
|   2 | `visit_id`      | INTEGER | yes      |         |       |
|   3 | `adm_id`        | INTEGER | yes      |         |       |
|   4 | `item_cd`       | TEXT    | yes      |         |       |
|   5 | `dosage`        | TEXT    | yes      |         |       |
|   6 | `freq`          | TEXT    | yes      |         |       |
|   7 | `duration_days` | INTEGER | yes      |         |       |

### View `v_current_inpatients`

|   # | Column    | Type    |
| --: | --------- | ------- |
|   1 | `adm_id`  | INTEGER |
|   2 | `uhid`    | TEXT    |
|   3 | `fname`   | TEXT    |
|   4 | `ward_no` | TEXT    |
|   5 | `bed_no`  | TEXT    |
