export type SourceType =
  | "postgresql" | "mysql" | "mariadb" | "mssql" | "oracle" | "sqlite" | "duckdb" | "snowflake" | "clickhouse" | "mongodb"
  | "salesforce" | "hubspot" | "file";

export interface Connection {
  source_type: SourceType;
  url?: string | null;
  host?: string | null;
  port?: number | null;
  database?: string | null;
  username?: string | null;
  password?: string | null;
  password_env?: string | null;
  account?: string | null;
  auth_method?: string | null;
  token?: string | null;
  token_env?: string | null;
  client_id?: string | null;
  client_secret?: string | null;
  client_secret_env?: string | null;
  private_key_path?: string | null;
  options?: Record<string, string>;
}

export type Credentials = Partial<Record<"password" | "token" | "client_secret", string>>;

export interface ExtractOptions {
  tables?: string[] | null;
  include_schemas?: string[] | null;
  exclude_tables?: string[];
  include_views?: boolean;
  include_view_definitions?: boolean;
  include_system_schemas?: boolean;
  sample_size?: number | null;
}

export interface Column {
  name: string;
  ordinal: number;
  data_type: string;
  nullable: boolean;
  default?: string | null;
  comment?: string | null;
  autoincrement?: boolean | null;
  business_name?: string | null;
  extras?: Record<string, unknown>;
}

export interface ForeignKey {
  columns: string[];
  referred_schema?: string | null;
  referred_table: string;
  referred_columns: string[];
}

export interface Relationship {
  target_schema?: string | null;
  target_table: string;
  cardinality: string;
  labels: string[];
}

export interface TableObj {
  name: string;
  comment?: string | null;
  business_name?: string | null;
  relationships?: Relationship[];
  columns: Column[];
  primary_key?: string[];
  foreign_keys?: ForeignKey[];
  materialized?: boolean;
}

export interface Namespace {
  name: string | null;
  tables: TableObj[];
  views: TableObj[];
}

export interface DatabaseSchema {
  source_type: SourceType | null;
  database: string | null;
  server_version: string | null;
  namespaces: Namespace[];
  warnings: string[];
}

export interface DiscoveredNamespace {
  name: string | null;
  objects: { name: string; kind: string; estimated_rows?: number | null; label?: string | null; selected_by_default?: boolean }[];
}

export interface Discovery {
  source_type: SourceType;
  database: string | null;
  server_version: string | null;
  namespaces: DiscoveredNamespace[];
  warnings: string[];
}

export interface SourceState {
  spec: { name: string; connection: Connection; options: ExtractOptions };
  secret_required: boolean;
  secret_fields: string[];
  credentials_in_memory: boolean;
  status: "new" | "extracted" | "failed";
  error: string | null;
  needs_credentials: boolean;
  extracted_at: string | null;
  extracted: DatabaseSchema | null;
  discovery: Discovery | null;
}

export interface Annotation {
  description?: string | null;
  business_name?: string | null;
  classification?: string | null;
  tags?: string[];
  include?: boolean;
  data_type?: string | null;
  nullable?: boolean | null;
  primary_key?: boolean | null;
  updated_at?: string | null;
}

export interface Summary {
  id: string;
  name: string;
  description: string | null;
  updated_at: string;
  sources: number;
  extracted_sources: number;
  objects: number;
  objects_described: number;
  columns: number;
  columns_described: number;
  annotations: number;
}

export interface Project {
  id: string;
  name: string;
  description: string | null;
  version: number;
  updated_at: string;
  sources: SourceState[];
  annotations: Record<string, Annotation>;
  formats: string[];
  outputs: OutputFile[];
  summary: Summary;
  orphan_annotations: string[];
}

export interface OutputFile {
  format: string;
  filename: string;
  size_bytes: number;
  download_url: string;
}

export interface Meta {
  version: string;
  classifications: string[];
  formats: string[];
  sources: { source_type: SourceType; driver_installed: boolean; install: string }[];
  file_db_root: string | null;
  extensions?: Record<string, string>;
  schema_files?: { formats: Record<string, string>; sql_dialects: string[]; accept: string };
}

export interface ProviderStatus { provider: string; configured: boolean; default_model: string | null }
export interface StudioInfo {
  product: string;
  version: string;
  components: Record<string, string>;
  providers: ProviderStatus[];
  outputs: string[];
}
export interface RunFile { filename: string; size_bytes: number; kind: string; download_url: string }
export interface Run {
  run_id: string;
  project_id: string;
  status: "queued" | "running" | "completed" | "failed";
  created_at: string;
  finished_at: string | null;
  options: { provider?: string; model?: string; domain_hint?: string; outputs?: string[] };
  progress: { tables_done?: number; tables_total?: number };
  summary: Record<string, number>;
  warnings: string[];
  error: string | null;
  model: string | null;
  project_version: number | null;
  files: RunFile[];
  viewer_url: string | null;
}
export interface DocumentRequest {
  provider: string;
  model?: string | null;
  domain_hint?: string | null;
  language: string;
  overwrite_existing_descriptions: boolean;
  infer_relationships: boolean;
  outputs: string[];
  title?: string | null;
  author?: string | null;
  ontology_prefix?: string | null;
  ontology_base_iri?: string | null;
}
