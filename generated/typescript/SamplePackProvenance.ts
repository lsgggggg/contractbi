/* GENERATED from contracts/models; DO NOT EDIT. */

export type AttributionRef = string;
export type GeneratorId = string | null;
export type Origin = "synthetic";

export interface SamplePackProvenance {
  attribution_ref: AttributionRef;
  generator_id: GeneratorId;
  origin: Origin;
}
