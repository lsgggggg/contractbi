/* GENERATED from contracts/models; DO NOT EDIT. */

export type Code = string;
export type Status = "pass" | "fail" | "not_configured";
export type Checks = HealthCheck[];
export type Mode = "offline" | "live";
export type Status1 = "ready" | "degraded" | "not_ready";

export interface HealthReport {
  checks: Checks;
  mode: Mode;
  status: Status1;
}
/**
 * This interface was referenced by `HealthReport`'s JSON-Schema
 * via the `definition` "HealthCheck".
 */
export interface HealthCheck {
  code: Code;
  status: Status;
}
