# OSS Scanner image: builds the project and pre-installs every tool the test
# suite needs, so tests run with `docker run --network none`.
#
#   docker build -f .oss-scanner/Dockerfile -t oss-rattle-agent-runtime .
#   docker run --rm --network none oss-rattle-agent-runtime
#
# The default target runs check.sh (the same suite as .github/workflows/check.yml)
# plus the PostgreSQL team tests against a throwaway local cluster.
#
# The executable rules are the contract-erased Rust subset of the Rattle sources,
# compiled with the pinned rustc 1.92.0 (see build.py). The optional `native`
# target below additionally installs the pinned Rattle compiler, standard
# library source and Bazel for ./native.sh. It needs linux/amd64 with AVX2.

ARG RUST_IMAGE=rust:1.92.0-slim-bookworm@sha256:f1f73538ebe623fd3673a35aff3df358ae1084c64c55646516e5b17b321b6c9b
ARG NODE_IMAGE=node:22.24.0-bookworm-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e
ARG UBUNTU_IMAGE=ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09

FROM ${RUST_IMAGE} AS rust
FROM ${NODE_IMAGE} AS node

# ---------------------------------------------------------------------------
# Optional: native Rattle proofs (./native.sh). Not the default target.
#
#   docker buildx build --platform linux/amd64 -f .oss-scanner/Dockerfile \
#     --target native --build-context rattle-bin=<dir containing `rattle`> \
#     -t oss-rattle-agent-runtime-native .
#   docker run --rm --network none oss-rattle-agent-runtime-native
#
# The compiler binary must be built from anthropics/rattle at RATTLE_REV
# (asdat/setup-rattle v1.1.0 pins the same revision and digest). It is checked
# against RATTLE_SHA256 before installation. Without a binary, pass
# --build-arg RATTLE_FROM_SOURCE=1 to run the upstream bootstrap (4-6 hours,
# 32 GiB RAM); the rattle-bin context is still required, any directory works. Bazel modules are fetched at build time so the run is offline.
# ---------------------------------------------------------------------------
FROM ${UBUNTU_IMAGE} AS native
ARG RATTLE_REV=3237c1496bb7566637d2bacf51c67d8c984d4e56
ARG RATTLE_SHA256=f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0
ARG RATTLE_FROM_SOURCE=0
ARG BAZELISK_VERSION=v1.31.0
ARG BAZELISK_SHA256=37c6c243a5a0d2cb6a16a74012c108c47ae9eb5c0455251881e66e7f393a4ce1
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl git gcc g++ libc6-dev make python3 unzip zip bash \
    && rm -rf /var/lib/apt/lists/*
COPY --from=rust /usr/local/rustup /usr/local/rustup
COPY --from=rust /usr/local/cargo /usr/local/cargo
ENV RUSTUP_HOME=/usr/local/rustup CARGO_HOME=/usr/local/cargo \
    PATH=/usr/local/cargo/bin:/opt/rattle/rattle/build:$PATH \
    RUSTUP_TOOLCHAIN=1.92.0 RATTLE_HOME=/opt/rattle/rattle
RUN curl --fail --silent --show-error --location --proto '=https' \
        -o /usr/local/bin/bazel \
        "https://github.com/bazelbuild/bazelisk/releases/download/${BAZELISK_VERSION}/bazelisk-linux-amd64" \
    && echo "${BAZELISK_SHA256}  /usr/local/bin/bazel" | sha256sum -c - \
    && chmod 755 /usr/local/bin/bazel
RUN git init -q /opt/rattle \
    && git -C /opt/rattle fetch --quiet --depth=1 https://github.com/anthropics/rattle.git "$RATTLE_REV" \
    && git -C /opt/rattle checkout --quiet --detach FETCH_HEAD \
    && test "$(git -C /opt/rattle rev-parse HEAD)" = "$RATTLE_REV"
RUN --mount=type=bind,from=rattle-bin,target=/rattle-bin \
    if [ "$RATTLE_FROM_SOURCE" = 1 ]; then \
        rustup target add x86_64-unknown-linux-musl && cd "$RATTLE_HOME" && ./bootstrap.sh; \
    else \
        echo "${RATTLE_SHA256}  /rattle-bin/rattle" | sha256sum -c - \
        && install -D -m 755 /rattle-bin/rattle "$RATTLE_HOME/build/rattle"; \
    fi \
    && echo "${RATTLE_SHA256}  $RATTLE_HOME/build/rattle" | sha256sum -c -
WORKDIR /src
COPY . .
# Prepare the Bazel workspace and download every module now, not at test time.
RUN sed -i 's/^bazel build /bazel fetch /' native.sh && ./native.sh
COPY native.sh native.sh
CMD ["./native.sh"]

# ---------------------------------------------------------------------------
# Default target: offline test suite.
# ---------------------------------------------------------------------------
FROM ${UBUNTU_IMAGE} AS test
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates gcc libc6-dev python3.12 python3.12-venv postgresql-16 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=rust /usr/local/rustup /usr/local/rustup
COPY --from=rust /usr/local/cargo /usr/local/cargo
COPY --from=node /usr/local/bin/node /usr/local/bin/node
ENV RUSTUP_HOME=/usr/local/rustup CARGO_HOME=/usr/local/cargo RUSTUP_TOOLCHAIN=1.92.0 \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:/opt/js/node_modules/.bin:/usr/local/cargo/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /src
COPY requirements.txt /tmp/req/core.txt
COPY team/requirements.txt /tmp/req/team.txt
COPY team/otel.txt /tmp/req/otel.txt
RUN python3.12 -m venv /opt/venv \
    && pip install --no-cache-dir -r /tmp/req/core.txt \
        -r /tmp/req/team.txt -r /tmp/req/otel.txt \
    && /usr/local/bin/node --version | grep -q '^v22\.'
# npm is only needed at build time to fetch the pinned TypeScript compiler.
RUN --mount=type=bind,from=node,source=/usr/local/lib/node_modules/npm,target=/npm \
    mkdir -p /opt/js && node /npm/bin/npm-cli.js install --prefix /opt/js \
        --ignore-scripts --no-audit --no-fund typescript@5.9.3
COPY . .
RUN python build.py && useradd --uid 10001 --create-home scanner && chown -R scanner /src
USER scanner
CMD ["/src/.oss-scanner/run-tests.sh"]
