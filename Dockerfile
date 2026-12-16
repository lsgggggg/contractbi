# syntax=docker/dockerfile:1
FROM node:24-slim AS frontend
WORKDIR /build
RUN corepack enable
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml .npmrc ./
COPY web/package.json web/
RUN pnpm --dir web install --frozen-lockfile
COPY web/ web/
COPY generated/typescript/ generated/typescript/
RUN pnpm --dir web build

FROM python:3.13-slim AS wheel
COPY --from=ghcr.io/astral-sh/uv:0.10.10 /uv /bin/uv
WORKDIR /build
COPY pyproject.toml uv.lock README.md LICENSE NOTICE THIRD_PARTY_LICENSES.md ./
COPY scripts/ scripts/
COPY src/ src/
COPY contracts/schemas/ contracts/schemas/
COPY contracts/auxiliary/ contracts/auxiliary/
COPY contracts/contract-manifest.json contracts/
COPY samples/ samples/
COPY --from=frontend /build/web/dist/ /web-dist/
COPY --from=frontend /build/node_modules/ node_modules/
COPY --from=frontend /build/web/node_modules/ web/node_modules/
COPY web/package.json web/
RUN uv sync --locked --no-install-project \
    && uv run --no-sync python scripts/generate_licenses.py \
    && uv run --no-sync python scripts/build_wheel.py --web-dist /web-dist --out-dir /dist \
    && uv export --locked --no-default-groups --no-emit-project --output-file /dist/runtime.txt

FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 OPENBI_CONTAINER_LISTEN=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends procps \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 contractbi \
    && useradd --uid 10001 --gid 10001 --no-create-home contractbi \
    && install -d -m 0700 -o 10001 -g 10001 /data \
    && install -d -m 0755 /config \
    && install -m 0600 -o 10001 -g 10001 /dev/null /data/.volume
RUN --mount=type=bind,from=wheel,source=/dist,target=/dist \
    pip install --no-cache-dir --require-hashes -r /dist/runtime.txt \
    && pip install --no-cache-dir --no-deps /dist/contractbi-*.whl
COPY --chmod=0444 config/container.json /config/settings.json
WORKDIR /data
USER 10001:10001
EXPOSE 18080
# Compose explicitly selects the synthetic demo. A standalone image retains the local up command.
CMD ["contractbi", "up", "--mode", "offline", "--data-dir", "/data", "--config", "/config/settings.json", "--wait-ready", "--json"]
