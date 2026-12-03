// Helpers shared by the steps: annotation keys, flattening the extracted schemas, coverage.
import type { Annotation, Column, Project, TableObj } from "./types";

export const SEP = "\u001f";
export const key = (source: string, ns: string | null, obj: string, col?: string) =>
  [source, ns ?? "", obj, ...(col === undefined ? [] : [col])].join(SEP);

export interface ObjRow {
  key: string;
  source: string;
  sourceType: string | null;
  namespace: string | null;
  kind: "table" | "view";
  obj: TableObj;
}

export function objects(project: Project): ObjRow[] {
  const out: ObjRow[] = [];
  for (const s of project.sources) {
    const ex = s.extracted;
    if (!ex) continue;
    for (const ns of ex.namespaces) {
      for (const t of ns.tables)
        out.push({ key: key(s.spec.name, ns.name, t.name), source: s.spec.name, sourceType: ex.source_type,
          namespace: ns.name, kind: "table", obj: t });
      for (const v of ns.views)
        out.push({ key: key(s.spec.name, ns.name, v.name), source: s.spec.name, sourceType: ex.source_type,
          namespace: ns.name, kind: "view", obj: v });
    }
  }
  return out;
}

export const hasText = (v?: string | null) => !!v && v.trim().length > 0;

export function described(ann: Annotation | undefined, comment?: string | null) {
  return hasText(ann?.description) || hasText(comment);
}

export function columnCoverage(row: ObjRow, anns: Record<string, Annotation>) {
  const cols = row.obj.columns.filter((c) => anns[key(row.source, row.namespace, row.obj.name, c.name)]?.include !== false);
  const done = cols.filter((c) => described(anns[key(row.source, row.namespace, row.obj.name, c.name)], c.comment)).length;
  return { total: cols.length, done };
}

export function isEdited(a?: Annotation) {
  if (!a) return false;
  return hasText(a.description) || hasText(a.business_name) || hasText(a.classification) || (a.tags?.length ?? 0) > 0 ||
    a.include === false || hasText(a.data_type) || a.nullable != null || a.primary_key != null;
}

export function clean(a: Annotation): Annotation | null {
  const out: Annotation = {};
  if (hasText(a.description)) out.description = a.description;
  if (hasText(a.business_name)) out.business_name = a.business_name;
  if (hasText(a.classification)) out.classification = a.classification;
  if (a.tags && a.tags.length) out.tags = a.tags;
  if (a.include === false) out.include = false;
  if (hasText(a.data_type)) out.data_type = a.data_type;
  if (a.nullable != null) out.nullable = a.nullable;
  if (a.primary_key != null) out.primary_key = a.primary_key;
  return isEdited(out) ? out : null;
}

const ABBR: Record<string, string> = {
  id: "ID", dt: "Date", ts: "Timestamp", amt: "Amount", qty: "Quantity", no: "Number", num: "Number", nm: "Name",
  cd: "Code", desc: "Description", addr: "Address", cust: "Customer", pat: "Patient", adm: "Admission",
  dob: "Date of Birth", mob: "Mobile", dept: "Department", txn: "Transaction", emp: "Employee", ref: "Reference",
  flg: "Flag", fname: "First Name", lname: "Last Name", uhid: "UHID", nric: "NRIC", mcc: "MCC", hod: "Head of Department", pct: "Percent", acct: "Account", bal: "Balance", prod: "Product", cnt: "Count", src: "Source",
};

export function humanize(name: string) {
  return name
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .split(/[^A-Za-z0-9]+/)
    .filter(Boolean)
    .map((w) => ABBR[w.toLowerCase()] ?? (w === w.toUpperCase() && w.length > 1 ? w : w[0].toUpperCase() + w.slice(1).toLowerCase()))
    .join(" ");
}

export function fkMap(t: TableObj): Record<string, string> {
  const out: Record<string, string> = {};
  for (const fk of t.foreign_keys ?? []) fk.columns.forEach((c, i) => (out[c] = `${fk.referred_table}.${fk.referred_columns[i] ?? ""}`));
  return out;
}

export const colLabel = (c: Column) => c.name;
