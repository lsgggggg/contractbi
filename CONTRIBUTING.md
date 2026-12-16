# Contributing to ContractBI

Thank you for your interest in contributing to ContractBI.

## Development Setup

ContractBI uses Python 3.12 or 3.13 with [uv](https://docs.astral.sh/uv/), plus Node.js 24 and pnpm 12.8.1 for the React/TypeScript workbench.

```sh
uv sync --locked
pnpm --dir web install --frozen-lockfile
pnpm --dir web exec playwright install chromium --only-shell
```

## Verification Before Opening a Pull Request

Run the core test and contract checks locally:

```sh
# 1. Backend tests (unit, contract, integration, and browser E2E)
uv run pytest

# 2. Contract schema & OpenAPI consistency
uv run python tools/contracts/check_openapi.py
uv run python tools/contracts/check.py --compatibility

# 3. Frontend typecheck, Vitest, and production build
pnpm --dir web run typecheck
pnpm --dir web exec tsc --noEmit -p tsconfig.tools.json
pnpm --dir web test
pnpm --dir web build

# 4. Repository hygiene check
python3 scripts/check_hygiene.py
```

If you modify Pydantic models under `contracts/models/`, regenerate schemas and TypeScript types with:

```sh
uv run python tools/contracts/generate.py
```

If you modify runtime or web production dependencies, refresh `THIRD_PARTY_LICENSES.md` with:

```sh
uv run python scripts/generate_licenses.py
```

## Architectural Principles

- **No raw LLM-authored production SQL**: Model proposals must stay constrained to logical catalog IDs and validated IR.
- **Explicit data boundaries**: Never impute missing values to zero or hide incomplete entity coverage.
- **Preserve protocol compatibility**: External branding and CLI use `ContractBI` / `contractbi`, while internal Python imports (`openbi`) and `openbi/.../v1` contract version identifiers remain stable for v1 compatibility.
- **Default-deny security**: Production `contractbi up` must never mount demo convenience routes or weaken local `0700` ownership checks.

## Licensing

By contributing to ContractBI, you agree that your contributions will be licensed under the [Apache License 2.0](LICENSE).
