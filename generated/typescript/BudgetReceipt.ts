/* GENERATED from contracts/models; DO NOT EDIT. */

export type AttemptsReserved = number;
export type AttemptsUsed = number;
export type InputTokens = number | null;
export type OutputTokens = number | null;
export type UsageStatus = "known" | "unknown" | "not_called";

export interface BudgetReceipt {
  attempts_reserved: AttemptsReserved;
  attempts_used: AttemptsUsed;
  input_tokens: InputTokens;
  output_tokens: OutputTokens;
  usage_status: UsageStatus;
}
