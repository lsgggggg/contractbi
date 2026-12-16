/* GENERATED from contracts/models; DO NOT EDIT. */

export type MaxAttempts = number;
export type MaxOutputTokens = number;
export type Auth = "bearer";
export type BaseUrl = string;
export type Model = string;
export type ProviderId = string;
export type SecretRef = string;
export type Providers = ProviderSetting[];
export type TimeoutSeconds = number;

export interface ModelSettings {
  max_attempts: MaxAttempts;
  max_output_tokens: MaxOutputTokens;
  providers: Providers;
  timeout_seconds: TimeoutSeconds;
}
/**
 * This interface was referenced by `ModelSettings`'s JSON-Schema
 * via the `definition` "ProviderSetting".
 */
export interface ProviderSetting {
  auth: Auth;
  base_url: BaseUrl;
  model: Model;
  provider_id: ProviderId;
  secret_ref: SecretRef;
}
