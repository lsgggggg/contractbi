/* GENERATED from contracts/models; DO NOT EDIT. */

export type Auth = "bearer";
export type BaseUrl = string;
export type Model = string;
export type ProviderId = string;
export type SecretRef = string;

export interface ProviderSetting {
  auth: Auth;
  base_url: BaseUrl;
  model: Model;
  provider_id: ProviderId;
  secret_ref: SecretRef;
}
