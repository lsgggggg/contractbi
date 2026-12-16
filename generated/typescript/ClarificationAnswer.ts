/* GENERATED from contracts/models; DO NOT EDIT. */

export type OptionId = string;
export type QuestionId = string;
export type Answers = Answer[];
export type ClarificationId = string;

export interface ClarificationAnswer {
  answers: Answers;
  clarification_id: ClarificationId;
}
/**
 * This interface was referenced by `ClarificationAnswer`'s JSON-Schema
 * via the `definition` "Answer".
 */
export interface Answer {
  option_id: OptionId;
  question_id: QuestionId;
}
