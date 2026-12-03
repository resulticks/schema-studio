import pytest

from docgen.inference import infer_relationships
from docgen.models import DocumentOptions, InputFormat
from docgen.parsers import detect_format, parse_schema
from docgen.pipeline import prepare


def _signature(schema):
    return sorted(
        (t.name, tuple(t.primary_key), tuple(c.name for c in t.columns),
         tuple(sorted((tuple(fk.columns), fk.referred_table) for fk in t.foreign_keys if not fk.inferred)))
        for _, t in schema.all_tables() if not t.is_view)


@pytest.mark.parametrize("name,fmt", [("hospital.json", "json"), ("hospital.md", "markdown"),
                                      ("hospital.dbml", "dbml"), ("hospital.csv", "csv")])
def test_detect_and_parse_all_formats_agree(example, name, fmt):
    text = example(name)
    assert detect_format(text) == InputFormat(fmt)          # content sniffing, no extension
    schema, used = parse_schema(text, filename=name)
    assert used == InputFormat(fmt)
    reference, _ = parse_schema(example("hospital.json"))
    assert _signature(schema) == _signature(reference)
    tables = {t.name: t for _, t in schema.all_tables()}
    assert tables["bill_items"].primary_key == ["bill_id", "line_no"]
    assert tables["lab_results"].foreign_keys[0].referred_table == "lab_orders"


def test_json_keeps_on_delete_and_views(example):
    schema, _ = parse_schema(example("hospital.json"))
    tables = {t.name: t for _, t in schema.all_tables()}
    assert tables["lab_results"].foreign_keys[0].on_delete == "CASCADE"
    assert tables["v_current_inpatients"].is_view
    schema2, _ = parse_schema(example("hospital.json"), include_views=False)
    assert all(not t.is_view for _, t in schema2.all_tables())


def test_simple_json_form():
    text = """{"database": "crm", "tables": [
      {"name": "customer", "description": "People who buy", "columns": [
         {"name": "id", "type": "int", "pk": true}, {"name": "email", "type": "varchar(200)", "nullable": false}]},
      {"name": "orders", "columns": [{"name": "id", "type": "int", "pk": true},
         {"name": "customer_id", "type": "int", "references": "customer.id"}]}]}"""
    schema, _ = parse_schema(text)
    t = {t.name: t for _, t in schema.all_tables()}
    assert schema.database == "crm"
    assert t["orders"].foreign_keys[0].referred_columns == ["id"]
    assert t["customer"].description == "People who buy" and t["customer"].description_source == "source"


def test_dbml_features():
    text = """
    Project shop { database_type: 'PostgreSQL' }
    // a comment
    Table core.users as U [note: 'App users'] {
      id integer [pk, increment]
      "full name" varchar(100) [not null, note: 'Display name, can\\'t be empty']
      country_code "char(2)" [ref: > core.countries.code]
    }
    Table core.countries { code "char(2)" [pk]
      name varchar }
    Table core.orders {
      id int
      user_id int
      total decimal(10, 2) [default: 0]
      Note: '''Customer orders'''
      indexes { (id) [pk]
        user_id [name: 'ix_orders_user'] }
    }
    Table core.tags { id int [pk] }
    Ref fk_orders_user: core.orders.user_id > core.users.id [delete: cascade]
    Ref { core.tags.id <> core.orders.id }
    """
    schema, fmt = parse_schema(text)
    assert fmt == InputFormat.DBML and schema.database == "shop"
    t = {t.name: t for _, t in schema.all_tables()}
    users = t["users"]
    assert users.comment == "App users"
    assert users.column("full name").nullable is False
    assert users.column("full name").comment == "Display name, can't be empty"
    assert users.foreign_keys[0].referred_table == "countries"
    assert t["orders"].primary_key == ["id"]
    assert t["orders"].comment == "Customer orders"
    assert t["orders"].column("total").data_type == "decimal(10, 2)"
    fk = t["orders"].foreign_keys[0]
    assert fk.referred_table == "users" and fk.on_delete == "CASCADE"
    # many-to-many refs become associations on both tables (no junction table needed)
    assert [r.target_table for r in t["tags"].relationships] == ["orders"]
    assert [r.target_table for r in t["orders"].relationships] == ["tags"]


def test_csv_with_separate_fk_columns_and_column_key():
    text = ("TABLE_NAME;COLUMN_NAME;DATA_TYPE;IS_NULLABLE;COLUMN_KEY;REFERENCED_TABLE_NAME;REFERENCED_COLUMN_NAME;COLUMN_COMMENT\n"
            "acct;acct_id;int;NO;PRI;;;Account key\n"
            "txn;txn_id;bigint;NO;PRI;;;\n"
            "txn;acct_id;int;NO;MUL;acct;acct_id;\n")
    schema, fmt = parse_schema(text)
    assert fmt == InputFormat.CSV
    t = {t.name: t for _, t in schema.all_tables()}
    assert t["acct"].primary_key == ["acct_id"]
    assert t["txn"].primary_key == ["txn_id"]       # MUL is not a PK
    assert t["txn"].foreign_keys[0].referred_columns == ["acct_id"]
    assert t["acct"].column("acct_id").description == "Account key"


def test_generic_markdown():
    text = """# Data model

## Customer
| Field | Type | Required | Description |
|---|---|---|---|
| customer_id | int | yes | Primary key, PK |
| full_name | text | yes | Name |
| segment_cd | char(2) | no | FK -> segment(segment_cd) |

## Segment
| Field | Type |
|---|---|
| segment_cd | char(2) |
"""
    schema, fmt = parse_schema(text)
    assert fmt == InputFormat.MARKDOWN
    t = {t.name: t for _, t in schema.all_tables()}
    assert t["Customer"].column("full_name").nullable is False
    assert t["Customer"].primary_key == ["customer_id"]
    assert t["Customer"].foreign_keys[0].referred_table == "segment"


def test_inference_on_hospital(example):
    schema, _, stats = prepare(example("hospital.csv"), DocumentOptions())
    inferred = {(t.name, fk.columns[0], fk.referred_table) for _, t in schema.all_tables()
                for fk in t.foreign_keys if fk.inferred}
    assert ("bills", "pat_id", "patients") in inferred
    assert ("prescriptions", "item_cd", "pharmacy_items") in inferred
    assert ("departments", "hod_emp_id", "employees") in inferred
    assert stats["foreign_keys_inferred"] == len(inferred)
    # nothing declared is duplicated as inferred
    for _, t in schema.all_tables():
        cols = [tuple(fk.columns) for fk in t.foreign_keys]
        assert len(cols) == len(set(cols))


def test_pk_inference():
    schema, _ = parse_schema("table,column,type\nwidget,id,int\nwidget,label,text\n")
    stats = infer_relationships(schema)
    t = schema.all_tables()[0][1]
    assert t.primary_key == ["id"] and t.primary_key_inferred and stats["primary_keys_inferred"] == 1


def test_bad_input():
    with pytest.raises(ValueError):
        parse_schema("just,some\ncsv,without,table\n")
