/* GENERATED from contracts/models; DO NOT EDIT. */

export type CatalogReleaseId = string;
export type Locale = "zh-CN" | "en";
export type ObjectId = string;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
/**
 * @minItems 1
 */
export type QueryIds = [string, ...string[]];
export type RendererVersion = string;
export type SchemaVersion = "openbi/dashboard_document/v1";
export type Title = string;
/**
 * @minItems 1
 * @maxItems 4
 */
export type Widgets = [Widget] | [Widget, Widget] | [Widget, Widget, Widget] | [Widget, Widget, Widget, Widget];
export type FieldId = string;
export type Role = "x" | "y" | "value" | "detail";
export type Bindings = Binding[];
export type H = number;
export type W = number;
export type X = number;
export type Y = number;
export type QueryId = string;
export type ColorToken = "ink" | "slate" | "blue";
export type ShowLabels = boolean;
export type Title1 = string;
export type Type = "number" | "table" | "bar" | "line";
export type WidgetId = string;
export type WorkspaceId = string;

export interface DashboardDocument {
  catalog_release_id: CatalogReleaseId;
  locale: Locale;
  object_id: ObjectId;
  provenance: Provenance;
  query_ids: QueryIds;
  renderer_version: RendererVersion;
  schema_version: SchemaVersion;
  title: Title;
  widgets: Widgets;
  workspace_id: WorkspaceId;
}
/**
 * This interface was referenced by `DashboardDocument`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
/**
 * This interface was referenced by `DashboardDocument`'s JSON-Schema
 * via the `definition` "Widget".
 */
export interface Widget {
  bindings: Bindings;
  grid: Grid;
  query_id: QueryId;
  style: Style;
  title: Title1;
  type: Type;
  widget_id: WidgetId;
}
/**
 * This interface was referenced by `DashboardDocument`'s JSON-Schema
 * via the `definition` "Binding".
 */
export interface Binding {
  field_id: FieldId;
  role: Role;
}
/**
 * This interface was referenced by `DashboardDocument`'s JSON-Schema
 * via the `definition` "Grid".
 */
export interface Grid {
  h: H;
  w: W;
  x: X;
  y: Y;
}
/**
 * This interface was referenced by `DashboardDocument`'s JSON-Schema
 * via the `definition` "Style".
 */
export interface Style {
  color_token: ColorToken;
  show_labels: ShowLabels;
}
