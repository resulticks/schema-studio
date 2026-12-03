-- Relational schema for hospital.db
-- Documented: 2026-11-15T10:17:47.179360+00:00 via heuristic
-- Types are as supplied by the source. Inferred foreign keys are emitted commented out at the end;
-- review them before enabling.

CREATE TABLE "main"."admissions" (
    "adm_id" INTEGER,
    "pat_id" INTEGER NOT NULL,
    "doc_id" INTEGER,
    "dept_id" INTEGER,
    "ward_no" TEXT,
    "bed_no" TEXT,
    "adm_dt" TIMESTAMP NOT NULL,
    "dis_dt" TIMESTAMP,
    "adm_type_cd" TEXT,
    "prim_dx_icd" TEXT,
    "status_cd" TEXT,
    PRIMARY KEY ("adm_id"),
    FOREIGN KEY ("doc_id") REFERENCES "main"."doctors" ("doc_id"),
    FOREIGN KEY ("pat_id") REFERENCES "main"."patients" ("pat_id")
);
COMMENT ON TABLE "main"."admissions" IS 'Stores admissions records.';
COMMENT ON COLUMN "main"."admissions"."adm_id" IS 'Unique identifier of the admission record.';
COMMENT ON COLUMN "main"."admissions"."pat_id" IS 'Reference to the related patient record.';
COMMENT ON COLUMN "main"."admissions"."doc_id" IS 'Reference to the related doctor record.';
COMMENT ON COLUMN "main"."admissions"."dept_id" IS 'Reference to the related department record.';
COMMENT ON COLUMN "main"."admissions"."ward_no" IS 'Ward Number recorded for the admission.';
COMMENT ON COLUMN "main"."admissions"."bed_no" IS 'Bed Number recorded for the admission.';
COMMENT ON COLUMN "main"."admissions"."adm_dt" IS 'Admission Date for the admission.';
COMMENT ON COLUMN "main"."admissions"."dis_dt" IS 'Discharge Date for the admission.';
COMMENT ON COLUMN "main"."admissions"."adm_type_cd" IS 'Classification of the admission: admission type code.';
COMMENT ON COLUMN "main"."admissions"."prim_dx_icd" IS 'Primary Diagnosis ICD of the admission.';
COMMENT ON COLUMN "main"."admissions"."status_cd" IS 'Classification of the admission: status code.';

CREATE TABLE "main"."audit_log" (
    "log_id" INTEGER,
    "usr_id" INTEGER,
    "action_cd" TEXT,
    "entity_nm" TEXT,
    "entity_key" TEXT,
    "log_ts" TIMESTAMP,
    PRIMARY KEY ("log_id")
);
COMMENT ON TABLE "main"."audit_log" IS 'Stores audit log records.';
COMMENT ON COLUMN "main"."audit_log"."log_id" IS 'Unique identifier of the audit log record.';
COMMENT ON COLUMN "main"."audit_log"."usr_id" IS 'Identifier of the user associated with this audit log.';
COMMENT ON COLUMN "main"."audit_log"."action_cd" IS 'Classification of the audit log: action code.';
COMMENT ON COLUMN "main"."audit_log"."entity_nm" IS 'Entity Name of the audit log.';
COMMENT ON COLUMN "main"."audit_log"."entity_key" IS 'Entity Key of the audit log.';
COMMENT ON COLUMN "main"."audit_log"."log_ts" IS 'Log Timestamp for the audit log.';

CREATE TABLE "main"."bill_items" (
    "bill_id" INTEGER,
    "line_no" INTEGER,
    "svc_cd" TEXT,
    "qty" INTEGER,
    "unit_price" NUMERIC(10, 2),
    "line_amt" NUMERIC(12, 2),
    PRIMARY KEY ("bill_id", "line_no"),
    FOREIGN KEY ("bill_id") REFERENCES "main"."bills" ("bill_id")
);
COMMENT ON TABLE "main"."bill_items" IS 'Stores bill items records.';
COMMENT ON COLUMN "main"."bill_items"."bill_id" IS 'Unique identifier of the bill item record.';
COMMENT ON COLUMN "main"."bill_items"."line_no" IS 'Unique identifier of the bill item record.';
COMMENT ON COLUMN "main"."bill_items"."svc_cd" IS 'Classification of the bill item: service code.';
COMMENT ON COLUMN "main"."bill_items"."qty" IS 'Quantity of the bill item.';
COMMENT ON COLUMN "main"."bill_items"."unit_price" IS 'Monetary value: unit price for the bill item.';
COMMENT ON COLUMN "main"."bill_items"."line_amt" IS 'Monetary value: line amount for the bill item.';

CREATE TABLE "main"."bills" (
    "bill_id" INTEGER,
    "adm_id" INTEGER,
    "pat_id" INTEGER NOT NULL,
    "bill_dt" DATE,
    "gross_amt" NUMERIC(12, 2),
    "disc_amt" NUMERIC(12, 2),
    "net_amt" NUMERIC(12, 2),
    "payer_cd" TEXT,
    "ins_policy_no" TEXT,
    PRIMARY KEY ("bill_id")
);
COMMENT ON TABLE "main"."bills" IS 'Stores bills records.';
COMMENT ON COLUMN "main"."bills"."bill_id" IS 'Unique identifier of the bill record.';
COMMENT ON COLUMN "main"."bills"."adm_id" IS 'Reference to the related admission record.';
COMMENT ON COLUMN "main"."bills"."pat_id" IS 'Reference to the related patient record.';
COMMENT ON COLUMN "main"."bills"."bill_dt" IS 'Bill Date for the bill.';
COMMENT ON COLUMN "main"."bills"."gross_amt" IS 'Monetary value: gross amount for the bill.';
COMMENT ON COLUMN "main"."bills"."disc_amt" IS 'Monetary value: discount amount for the bill.';
COMMENT ON COLUMN "main"."bills"."net_amt" IS 'Monetary value: net amount for the bill.';
COMMENT ON COLUMN "main"."bills"."payer_cd" IS 'Classification of the bill: payer code.';
COMMENT ON COLUMN "main"."bills"."ins_policy_no" IS 'Insurance Policy Number recorded for the bill.';

CREATE TABLE "main"."departments" (
    "dept_id" INTEGER,
    "dept_nm" TEXT NOT NULL,
    "floor_no" INTEGER,
    "hod_emp_id" INTEGER,
    PRIMARY KEY ("dept_id")
);
COMMENT ON TABLE "main"."departments" IS 'Stores departments records.';
COMMENT ON COLUMN "main"."departments"."dept_id" IS 'Unique identifier of the department record.';
COMMENT ON COLUMN "main"."departments"."dept_nm" IS 'Department Name of the department.';
COMMENT ON COLUMN "main"."departments"."floor_no" IS 'Floor Number recorded for the department.';
COMMENT ON COLUMN "main"."departments"."hod_emp_id" IS 'Reference to the related employee record.';

CREATE TABLE "main"."doctors" (
    "doc_id" INTEGER,
    "emp_id" INTEGER NOT NULL,
    "spec_cd" TEXT,
    "reg_no" TEXT,
    "consult_fee" NUMERIC(10, 2),
    PRIMARY KEY ("doc_id"),
    FOREIGN KEY ("emp_id") REFERENCES "main"."employees" ("emp_id")
);
COMMENT ON TABLE "main"."doctors" IS 'Stores doctors records.';
COMMENT ON COLUMN "main"."doctors"."doc_id" IS 'Unique identifier of the doctor record.';
COMMENT ON COLUMN "main"."doctors"."emp_id" IS 'Reference to the related employee record.';
COMMENT ON COLUMN "main"."doctors"."spec_cd" IS 'Classification of the doctor: specialty code.';
COMMENT ON COLUMN "main"."doctors"."reg_no" IS 'Reg Number recorded for the doctor.';
COMMENT ON COLUMN "main"."doctors"."consult_fee" IS 'Monetary value: consult fee for the doctor.';

CREATE TABLE "main"."employees" (
    "emp_id" INTEGER,
    "fname" TEXT,
    "lname" TEXT,
    "dept_id" INTEGER,
    "desig_cd" TEXT,
    "join_dt" DATE,
    "mob_no" TEXT,
    "email" TEXT,
    "is_active" INTEGER DEFAULT 1,
    PRIMARY KEY ("emp_id"),
    FOREIGN KEY ("dept_id") REFERENCES "main"."departments" ("dept_id")
);
COMMENT ON TABLE "main"."employees" IS 'Stores employees records.';
COMMENT ON COLUMN "main"."employees"."emp_id" IS 'Unique identifier of the employee record.';
COMMENT ON COLUMN "main"."employees"."fname" IS 'First Name of the employee.';
COMMENT ON COLUMN "main"."employees"."lname" IS 'Last Name of the employee.';
COMMENT ON COLUMN "main"."employees"."dept_id" IS 'Reference to the related department record.';
COMMENT ON COLUMN "main"."employees"."desig_cd" IS 'Classification of the employee: designation code.';
COMMENT ON COLUMN "main"."employees"."join_dt" IS 'Join Date for the employee.';
COMMENT ON COLUMN "main"."employees"."mob_no" IS 'Mobile Number recorded for the employee.';
COMMENT ON COLUMN "main"."employees"."email" IS 'Email of the employee.';
COMMENT ON COLUMN "main"."employees"."is_active" IS 'Indicates whether the employee is active.';

CREATE TABLE "main"."lab_orders" (
    "order_id" INTEGER,
    "adm_id" INTEGER,
    "visit_id" INTEGER,
    "test_cd" TEXT NOT NULL,
    "ordered_by" INTEGER,
    "order_ts" TIMESTAMP,
    "priority_flg" TEXT,
    PRIMARY KEY ("order_id"),
    FOREIGN KEY ("adm_id") REFERENCES "main"."admissions" ("adm_id")
);
COMMENT ON TABLE "main"."lab_orders" IS 'Stores lab orders records.';
COMMENT ON COLUMN "main"."lab_orders"."order_id" IS 'Unique identifier of the lab order record.';
COMMENT ON COLUMN "main"."lab_orders"."adm_id" IS 'Reference to the related admission record.';
COMMENT ON COLUMN "main"."lab_orders"."visit_id" IS 'Reference to the related outpatient visit record.';
COMMENT ON COLUMN "main"."lab_orders"."test_cd" IS 'Classification of the lab order: test code.';
COMMENT ON COLUMN "main"."lab_orders"."ordered_by" IS 'Ordered by of the lab order.';
COMMENT ON COLUMN "main"."lab_orders"."order_ts" IS 'Order Timestamp for the lab order.';
COMMENT ON COLUMN "main"."lab_orders"."priority_flg" IS 'Indicates whether the lab order is priority.';

CREATE TABLE "main"."lab_results" (
    "result_id" INTEGER,
    "order_id" INTEGER NOT NULL,
    "param_nm" TEXT,
    "result_val" TEXT,
    "uom" TEXT,
    "ref_range" TEXT,
    "abnormal_flg" INTEGER,
    "result_ts" TIMESTAMP,
    PRIMARY KEY ("result_id"),
    FOREIGN KEY ("order_id") REFERENCES "main"."lab_orders" ("order_id") ON DELETE CASCADE
);
COMMENT ON TABLE "main"."lab_results" IS 'Stores lab results records.';
COMMENT ON COLUMN "main"."lab_results"."result_id" IS 'Unique identifier of the lab result record.';
COMMENT ON COLUMN "main"."lab_results"."order_id" IS 'Reference to the related lab order record.';
COMMENT ON COLUMN "main"."lab_results"."param_nm" IS 'Parameter Name of the lab result.';
COMMENT ON COLUMN "main"."lab_results"."result_val" IS 'Result Value of the lab result.';
COMMENT ON COLUMN "main"."lab_results"."uom" IS 'Unit of Measure of the lab result.';
COMMENT ON COLUMN "main"."lab_results"."ref_range" IS 'Reference Range of the lab result.';
COMMENT ON COLUMN "main"."lab_results"."abnormal_flg" IS 'Indicates whether the lab result is abnormal.';
COMMENT ON COLUMN "main"."lab_results"."result_ts" IS 'Result Timestamp for the lab result.';

CREATE TABLE "main"."opd_visits" (
    "visit_id" INTEGER,
    "pat_id" INTEGER NOT NULL,
    "doc_id" INTEGER,
    "visit_dt" TIMESTAMP,
    "chief_complaint" TEXT,
    "followup_dt" DATE,
    PRIMARY KEY ("visit_id")
);
COMMENT ON TABLE "main"."opd_visits" IS 'Stores outpatient visits records.';
COMMENT ON COLUMN "main"."opd_visits"."visit_id" IS 'Unique identifier of the outpatient visit record.';
COMMENT ON COLUMN "main"."opd_visits"."pat_id" IS 'Reference to the related patient record.';
COMMENT ON COLUMN "main"."opd_visits"."doc_id" IS 'Reference to the related doctor record.';
COMMENT ON COLUMN "main"."opd_visits"."visit_dt" IS 'Visit Date for the outpatient visit.';
COMMENT ON COLUMN "main"."opd_visits"."chief_complaint" IS 'Chief Complaint of the outpatient visit.';
COMMENT ON COLUMN "main"."opd_visits"."followup_dt" IS 'Followup Date for the outpatient visit.';

CREATE TABLE "main"."patients" (
    "pat_id" INTEGER,
    "uhid" TEXT NOT NULL,
    "fname" TEXT NOT NULL,
    "lname" TEXT,
    "dob" DATE,
    "gender" CHAR(1),
    "mob_no" TEXT,
    "addr_line1" TEXT,
    "city" TEXT,
    "pincode" TEXT,
    "blood_grp" TEXT,
    "created_at" TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY ("pat_id")
);
COMMENT ON TABLE "main"."patients" IS 'Stores patients records.';
COMMENT ON COLUMN "main"."patients"."pat_id" IS 'Unique identifier of the patient record.';
COMMENT ON COLUMN "main"."patients"."uhid" IS 'UHID of the patient.';
COMMENT ON COLUMN "main"."patients"."fname" IS 'First Name of the patient.';
COMMENT ON COLUMN "main"."patients"."lname" IS 'Last Name of the patient.';
COMMENT ON COLUMN "main"."patients"."dob" IS 'Date of Birth for the patient.';
COMMENT ON COLUMN "main"."patients"."gender" IS 'Gender of the patient.';
COMMENT ON COLUMN "main"."patients"."mob_no" IS 'Mobile Number recorded for the patient.';
COMMENT ON COLUMN "main"."patients"."addr_line1" IS 'Address Line1 of the patient.';
COMMENT ON COLUMN "main"."patients"."city" IS 'City of the patient.';
COMMENT ON COLUMN "main"."patients"."pincode" IS 'Pincode of the patient.';
COMMENT ON COLUMN "main"."patients"."blood_grp" IS 'Blood Group of the patient.';
COMMENT ON COLUMN "main"."patients"."created_at" IS 'Date and time the patient record was created.';

CREATE TABLE "main"."payments" (
    "pmt_id" INTEGER,
    "bill_id" INTEGER,
    "pmt_dt" TIMESTAMP,
    "pmt_mode_cd" TEXT,
    "amt" NUMERIC(12, 2),
    "txn_ref" TEXT,
    PRIMARY KEY ("pmt_id")
);
COMMENT ON TABLE "main"."payments" IS 'Stores payments records.';
COMMENT ON COLUMN "main"."payments"."pmt_id" IS 'Unique identifier of the payment record.';
COMMENT ON COLUMN "main"."payments"."bill_id" IS 'Reference to the related bill record.';
COMMENT ON COLUMN "main"."payments"."pmt_dt" IS 'Payment Date for the payment.';
COMMENT ON COLUMN "main"."payments"."pmt_mode_cd" IS 'Classification of the payment: payment mode code.';
COMMENT ON COLUMN "main"."payments"."amt" IS 'Amount of the payment.';
COMMENT ON COLUMN "main"."payments"."txn_ref" IS 'Transaction Reference of the payment.';

CREATE TABLE "main"."pharmacy_items" (
    "item_cd" TEXT,
    "item_nm" TEXT,
    "generic_nm" TEXT,
    "form_cd" TEXT,
    "mrp" NUMERIC(10, 2),
    "reorder_lvl" INTEGER,
    PRIMARY KEY ("item_cd")
);
COMMENT ON TABLE "main"."pharmacy_items" IS 'Stores pharmacy items records.';
COMMENT ON COLUMN "main"."pharmacy_items"."item_cd" IS 'Unique identifier of the pharmacy item record.';
COMMENT ON COLUMN "main"."pharmacy_items"."item_nm" IS 'Item Name of the pharmacy item.';
COMMENT ON COLUMN "main"."pharmacy_items"."generic_nm" IS 'Generic Name of the pharmacy item.';
COMMENT ON COLUMN "main"."pharmacy_items"."form_cd" IS 'Classification of the pharmacy item: form code.';
COMMENT ON COLUMN "main"."pharmacy_items"."mrp" IS 'Mrp of the pharmacy item.';
COMMENT ON COLUMN "main"."pharmacy_items"."reorder_lvl" IS 'Reorder Level of the pharmacy item.';

CREATE TABLE "main"."prescriptions" (
    "rx_id" INTEGER,
    "visit_id" INTEGER,
    "adm_id" INTEGER,
    "item_cd" TEXT,
    "dosage" TEXT,
    "freq" TEXT,
    "duration_days" INTEGER,
    PRIMARY KEY ("rx_id")
);
COMMENT ON TABLE "main"."prescriptions" IS 'Stores prescriptions records.';
COMMENT ON COLUMN "main"."prescriptions"."rx_id" IS 'Unique identifier of the prescription record.';
COMMENT ON COLUMN "main"."prescriptions"."visit_id" IS 'Reference to the related outpatient visit record.';
COMMENT ON COLUMN "main"."prescriptions"."adm_id" IS 'Reference to the related admission record.';
COMMENT ON COLUMN "main"."prescriptions"."item_cd" IS 'Reference to the related pharmacy item record.';
COMMENT ON COLUMN "main"."prescriptions"."dosage" IS 'Dosage of the prescription.';
COMMENT ON COLUMN "main"."prescriptions"."freq" IS 'Frequency of the prescription.';
COMMENT ON COLUMN "main"."prescriptions"."duration_days" IS 'Duration Days of the prescription.';

-- View "main"."v_current_inpatients" (5 columns) not recreated.

-- ===== Inferred foreign keys (review, then uncomment) =====
-- ALTER TABLE "main"."admissions" ADD FOREIGN KEY ("dept_id") REFERENCES "main"."departments" ("dept_id");  -- confidence 0.90
-- ALTER TABLE "main"."bills" ADD FOREIGN KEY ("adm_id") REFERENCES "main"."admissions" ("adm_id");  -- confidence 0.90
-- ALTER TABLE "main"."bills" ADD FOREIGN KEY ("pat_id") REFERENCES "main"."patients" ("pat_id");  -- confidence 0.90
-- ALTER TABLE "main"."departments" ADD FOREIGN KEY ("hod_emp_id") REFERENCES "main"."employees" ("emp_id");  -- confidence 0.60
-- ALTER TABLE "main"."lab_orders" ADD FOREIGN KEY ("visit_id") REFERENCES "main"."opd_visits" ("visit_id");  -- confidence 0.90
-- ALTER TABLE "main"."opd_visits" ADD FOREIGN KEY ("pat_id") REFERENCES "main"."patients" ("pat_id");  -- confidence 0.90
-- ALTER TABLE "main"."opd_visits" ADD FOREIGN KEY ("doc_id") REFERENCES "main"."doctors" ("doc_id");  -- confidence 0.90
-- ALTER TABLE "main"."payments" ADD FOREIGN KEY ("bill_id") REFERENCES "main"."bills" ("bill_id");  -- confidence 0.90
-- ALTER TABLE "main"."prescriptions" ADD FOREIGN KEY ("visit_id") REFERENCES "main"."opd_visits" ("visit_id");  -- confidence 0.90
-- ALTER TABLE "main"."prescriptions" ADD FOREIGN KEY ("adm_id") REFERENCES "main"."admissions" ("adm_id");  -- confidence 0.90
-- ALTER TABLE "main"."prescriptions" ADD FOREIGN KEY ("item_cd") REFERENCES "main"."pharmacy_items" ("item_cd");  -- confidence 0.90
