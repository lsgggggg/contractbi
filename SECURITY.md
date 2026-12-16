# Security Policy

## Security Model & Scope

ContractBI is designed for **local single-user or controlled loopback deployments** by default:

- **Loopback Binding & Origin Enforcement**: Services bind `127.0.0.1` by default. Mutating and session endpoints require strict loopback `Host` and `Origin` validation, `HttpOnly` + `SameSite=Strict` cookies, and CSRF headers.
- **Default-Deny RBAC**: Workspaces default to `deny`. Metric, column, and row-level policies are enforced server-side before query execution and re-verified before committing results.
- **No Raw LLM SQL Execution**: Optional Live LLM mode only sends question text and authorized logical catalog metadata over HTTPS (TLS verified, Bearer auth via `OPENBI_MODEL_KEY_<REF>`). Production SQL is compiled deterministically and re-parsed against a `sqlglot` AST allowlist before running in an isolated read-only DuckDB subprocess.
- **Physical Schema Redaction**: Standard user-facing `QueryEvidence` keeps `sql_template` redacted (`null`) so physical table/column layouts are not leaked through the UI.
- **Strict Demo Isolation**: The interactive persona switcher (`contractbi demo`) is mounted only in explicit demo mode using isolated synthetic workspaces (`w_showcase`) without `local_owner` or external model credentials. Production `contractbi up` returns `404` on all demo paths.
- **Filesystem & Container Hardening**: Native startup checks private `0700` data directory ownership and rejects symlinks. The official `Dockerfile` and `compose.yaml` run as non-root UID/GID `10001` with `read_only: true`, `cap_drop: [ALL]`, and `no-new-privileges:true`.

> **Public Internet Deployment Notice**: ContractBI `v0.1.0` is not hardened for direct unproxied exposure on the public internet. Exposing it beyond loopback requires external TLS termination, identity management, and operational review.

## Supported Versions

| Version | Supported |
| --- | --- |
| `0.1.x` | Yes |

## Reporting a Vulnerability

Please **do not** report security vulnerabilities through public GitHub issues.

Use GitHub's private Security Advisories feature on this repository to submit a report with reproduction steps and impact details. We aim to acknowledge reports within 72 hours and coordinate a fix before public disclosure.
