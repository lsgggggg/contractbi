/* GENERATED from contracts/models; DO NOT EDIT. */

export type AuthPresent = boolean;
export type Capabilities = string[];
export type Configured = boolean;
export type ProviderId = string;

export interface ProviderConfig {
  auth_present: AuthPresent;
  capabilities: Capabilities;
  configured: Configured;
  provider_id: ProviderId;
}
