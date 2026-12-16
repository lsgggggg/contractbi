import type { AuthorizedCatalog, ClarificationAnswer, ClarificationSet, CursorPage, DashboardReadView,
  EditProposal, ErrorInfo, ErrorResponse, FactSet, HealthReport, JobSnapshot,
  QueryEvidence, RefreshRequest, RequestSubmission, ResultEnvelope, SessionView } from './types';

export class ApiError extends Error {
  constructor(public readonly info: ErrorInfo, public readonly status = 0) { super(info.code); }
}
export const localError = (code: ErrorInfo['code']) => new ApiError({ code,
  message_key: 'web.' + code, retryable: false, safe_context: {} });
export const id = (value: string) => {
  if (!/^[a-z][a-z0-9_-]{0,63}$/.test(value)) throw localError('invalid_contract');
  return encodeURIComponent(value);
};
export class ApiClient {
  identitySignal?: AbortSignal;
  // Tokens stay in memory. Fetch sends the HttpOnly cookie; no localStorage cache.
  constructor(public workspace: string, public csrf: string, private transport: typeof fetch = globalThis.fetch.bind(globalThis)) {}
  path(suffix: string) { return '/api/v1/workspaces/' + id(this.workspace) + suffix; }
  async read<T>(path: string, signal?: AbortSignal): Promise<T> { return this.send(path, undefined, undefined, signal); }
  async send<T>(path: string, body?: object, key?: string, signal?: AbortSignal): Promise<T> {
    const headers: Record<string, string> = { Accept: 'application/json' };
    if (body) { headers['Content-Type'] = 'application/json'; if (this.csrf) headers['X-CSRF-Token'] = this.csrf; }
    if (key) headers['Idempotency-Key'] = key;
    const lifetime = this.identitySignal && signal ? AbortSignal.any([this.identitySignal, signal]) : signal ?? this.identitySignal;
    const response = await this.transport(path, { method: body ? 'POST' : 'GET', headers,
      credentials: 'same-origin', cache: 'no-store', signal: lifetime, body: body ? JSON.stringify(body) : undefined });
    if (!response.ok) {
      let error = localError(response.status === 403 ? 'access_denied' : 'not_ready').info;
      try { const dto: ErrorResponse = await response.json(); if (dto.error?.code) error = dto.error; } catch { /* Never display raw HTTP text. */ }
      throw new ApiError(error, response.status);
    }
    return response.json() as Promise<T>;
  }
  session(token: string) { return this.send<SessionView>('/session/local', { bootstrap_token: token }); }
  health(signal?: AbortSignal) { return this.read<HealthReport>('/capabilities', signal); }
  catalog(release: string, signal?: AbortSignal) { return this.read<AuthorizedCatalog>(this.path('/catalog/releases/' + id(release)), signal); }
  submit(body: RequestSubmission, key: string, signal?: AbortSignal) { return this.send<JobSnapshot>(this.path('/requests'), body, key, signal); }
  job(job: string, signal?: AbortSignal) { return this.read<JobSnapshot>(this.path('/jobs/' + id(job)), signal); }
  cancel(job: string, key: string) { return this.send<JobSnapshot>(this.path('/jobs/' + id(job) + '/cancel'), {}, key); }
  answer(job: string, body: ClarificationAnswer, key: string) { return this.send<JobSnapshot>(this.path('/jobs/' + id(job) + '/clarifications'), body, key); }
  clarification(job: string, clarification: string) { return this.read<ClarificationSet>(this.path('/jobs/' + id(job) + '/clarifications/' + id(clarification))); }
  result(result: string) { return this.read<ResultEnvelope>(this.path('/results/' + id(result))); }
  facts(facts: string) { return this.read<FactSet>(this.path('/facts/' + id(facts))); }
  evidence(evidence: string) { return this.read<QueryEvidence>(this.path('/query-evidence/' + id(evidence))); }
  dashboard(dashboard: string, version?: string, signal?: AbortSignal) { return this.read<DashboardReadView>(this.path('/dashboards/' + id(dashboard) + (version ? '/versions/' + id(version) : '')), signal); }
  versions(dashboard: string, cursor?: string) { return this.read<CursorPage>(this.path('/dashboards/' + id(dashboard) + '/versions?limit=20' + (cursor ? '&cursor=' + encodeURIComponent(cursor) : ''))); }
  edit(body: EditProposal, key: string) { return this.send<JobSnapshot>(this.path('/dashboards/' + id(body.dashboard_id) + '/edits'), body, key); }
  refresh(dashboard: string, body: RefreshRequest, key: string) { return this.send<JobSnapshot>(this.path('/dashboards/' + id(dashboard) + '/refresh'), body, key); }
}
