"""Turn physical names into business names; rule-based descriptions for the offline 'heuristic' provider."""
from __future__ import annotations

import re

ABBREVIATIONS = {
    "acct": "account", "acc": "account", "addr": "address", "adm": "admission", "amt": "amount",
    "appt": "appointment", "attr": "attribute", "avg": "average", "bal": "balance", "bday": "birthday",
    "bldg": "building", "cat": "category", "cd": "code", "cnt": "count", "cntry": "country",
    "conf": "configuration", "cr": "credit", "curr": "currency", "cust": "customer", "dept": "department",
    "desc": "description", "dob": "date of birth", "doc": "document", "dr": "debit", "dt": "date",
    "dtm": "datetime", "emp": "employee", "fk": "foreign key", "flg": "flag", "fname": "first name",
    "grp": "group", "hosp": "hospital", "hr": "hour", "id": "ID", "img": "image", "inv": "invoice",
    "ip": "inpatient", "lname": "last name", "loc": "location", "max": "maximum", "mgr": "manager",
    "min": "minimum", "mob": "mobile", "msg": "message", "nm": "name", "no": "number", "num": "number",
    "nbr": "number", "op": "outpatient", "opd": "outpatient", "ipd": "inpatient", "dx": "diagnosis", "rx": "prescription", "icd": "ICD", "uhid": "UHID", "hod": "head of department", "spec": "specialty", "desig": "designation", "freq": "frequency", "dis": "discharge", "disc": "discount", "svc": "service", "ins": "insurance", "prim": "primary", "lvl": "level", "param": "parameter", "org": "organisation", "pat": "patient", "pct": "percent",
    "ph": "phone", "pk": "primary key", "pmt": "payment", "pref": "preference", "prod": "product",
    "pt": "patient", "qty": "quantity", "ref": "reference", "seq": "sequence", "src": "source",
    "stat": "status", "sts": "status", "tel": "telephone", "tmp": "temporary", "ts": "timestamp",
    "txn": "transaction", "trx": "transaction", "typ": "type", "uom": "unit of measure", "upd": "updated",
    "usr": "user", "val": "value", "ver": "version", "yr": "year", "zip": "postal code",
}

PII_HINTS = [
    (r"\b(ssn|nric|passport|aadhaar|aadhar|pan|national id|tax id|license number)\b", "direct_identifier"),
    (r"\b(first name|last name|full name|patient name|customer name|surname|given name|name)\b", "direct_identifier"),
    (r"\b(email|phone|mobile|telephone|fax|address|postal code|pincode|zip)\b", "contact"),
    (r"\b(date of birth|birthday|birth date|age|gender|sex|nationality|ethnicity|religion)\b", "quasi_identifier"),
    (r"\b(diagnosis|icd|allergy|medication|prescription|lab|blood|clinical|symptom|treatment)\b", "health"),
    (r"\b(card number|iban|account number|salary|income|credit score|bank)\b", "financial"),
    (r"\b(password|token|secret|otp|pin)\b", "sensitive"),
]


def tokens(name: str) -> list[str]:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)
    return [t for t in re.split(r"[^A-Za-z0-9]+", s) if t]


SMALL_WORDS = {"of", "and", "or", "the", "a", "an", "in", "on", "at", "to", "for", "by"}


def humanize(name: str) -> str:
    words: list[str] = []
    for t in tokens(name):
        low = t.lower()
        if low in ABBREVIATIONS:
            words.extend(ABBREVIATIONS[low].split())
        elif t.isupper() and len(t) > 1:
            words.append(t)            # keep acronyms: HTTP, ICD, CIH
        else:
            words.append(low)
    out = []
    for i, w in enumerate(words):
        if w.isupper():
            out.append(w)
        elif i > 0 and w in SMALL_WORDS:
            out.append(w)
        else:
            out.append(w.capitalize())
    return " ".join(out) or name


def singular(word: str) -> str:
    w = word.lower()
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith(("sses", "xes", "ches", "shes")):
        return w[:-2]
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        return w[:-1]
    return w


def pii_guess(business_name: str) -> str:
    low = business_name.lower()
    for pattern, cat in PII_HINTS:
        if re.search(pattern, low):
            return cat
    return "none"


def describe_column(col_name: str, table_name: str, is_pk: bool, fk_target: str | None) -> str:
    entity = humanize(singular(table_name)).lower()
    words = humanize(col_name)
    low = words.lower()
    if is_pk:
        return f"Unique identifier of the {entity} record."
    if fk_target:
        return f"Reference to the related {humanize(singular(fk_target)).lower()} record."
    if low in ("created at", "created date", "created on", "create date", "created"):
        return f"Date and time the {entity} record was created."
    if low in ("updated at", "updated date", "modified at", "modified date", "last updated", "updated"):
        return f"Date and time the {entity} record was last modified."
    if low.startswith(("is ", "has ")) or low.endswith(" flag"):
        verb = "has" if low.startswith("has ") else "is"
        subject = re.sub(r"^(is|has) | flag$", "", low).strip()
        return f"Indicates whether the {entity} {verb} {subject}."
    if low.endswith(" ID") or low.endswith(" id"):
        return f"Identifier of the {low[:-3]} associated with this {entity}."
    if low.endswith((" date", " datetime", " timestamp", " time")) or low.startswith("date "):
        return f"{words} for the {entity}."
    if low.endswith((" amount", " total", " price", " cost", " balance", " fee")):
        return f"Monetary value: {low} for the {entity}."
    if low.endswith((" code", " type", " status", " category")):
        return f"Classification of the {entity}: {low}."
    if low.endswith((" count", " quantity", " number")):
        return f"{words} recorded for the {entity}."
    return f"{words} of the {entity}."


def describe_table(table_name: str) -> str:
    return f"Stores {humanize(table_name).lower()} records."


def singular_phrase(phrase: str) -> str:
    """'Outpatient Visits' -> 'outpatient visit'."""
    words = phrase.split()
    if not words:
        return phrase
    words[-1] = singular(words[-1])
    return " ".join(w if w.isupper() else w.lower() for w in words)


def _is_abbrev_of(short: str, full: str) -> bool:
    """'doc' / 'dept' / 'pat' abbreviate 'doctors' / 'departments' / 'patients' (letters in order, same start)."""
    short, full = short.lower(), full.lower()
    if not short or not full or short[0] != full[0]:
        return False
    it = iter(full)
    return all(ch in it for ch in short)


def fk_business_name(col_name: str, target_table: str) -> str | None:
    """Name an FK column after the table it references when its prefix abbreviates that table."""
    m = re.match(r"^(?P<base>.+?)[_ ]?(?P<suffix>id|key|no|code|cd|nbr|num)$", col_name, re.I)
    if not m:
        return None
    base = re.sub(r"[^a-z0-9]", "", m.group("base").lower())
    target = re.sub(r"[^a-z0-9]", "", target_table.lower())
    if not _is_abbrev_of(base, target):
        return None
    suffix = {"id": "ID", "key": "Key", "no": "Number", "nbr": "Number", "num": "Number",
              "code": "Code", "cd": "Code"}[m.group("suffix").lower()]
    return f"{humanize(singular(target_table))} {suffix}"


def singular_name(phrase: str) -> str:
    """'Outpatient Visits' -> 'Outpatient Visit', keeping the original casing (ICD stays ICD)."""
    words = phrase.split()
    if not words:
        return phrase
    last = words[-1]
    sing = singular(last)
    words[-1] = last if last.isupper() else (sing[:1].upper() + sing[1:] if last[:1].isupper() else sing)
    return " ".join(words)
