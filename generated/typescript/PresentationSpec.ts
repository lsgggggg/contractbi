/* GENERATED from contracts/models; DO NOT EDIT. */

export type Display = "number" | "table" | "bar" | "line";
export type Locale = "zh-CN" | "en";
export type Title = string | null;

export interface PresentationSpec {
  display: Display;
  locale: Locale;
  title: Title;
}
