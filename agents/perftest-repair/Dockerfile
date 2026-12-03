FROM python:3.14 AS builder

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /app

# Install external deps without building workspace members.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=VERSION,target=VERSION \
    uv sync --frozen --no-dev --no-install-workspace --package hackbot-agent-perftest-repair

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,target=/app,rw \
    uv sync --locked --no-dev --no-editable --package hackbot-agent-perftest-repair

# car-mechanic (MPL-2.0) diagnoses Chromium-as-Release (CaR) failures. It is not on
# crates.io, so it is pinned to a git commit.
FROM rust:1-slim-bookworm AS car-mechanic
ARG CAR_MECHANIC_REPO=https://github.com/92kns/car-mechanic-cli
# v0.5.7
ARG CAR_MECHANIC_REV=cbc4cb470d876ef661894559abb55fd8ce903a44
RUN --mount=type=cache,target=/usr/local/cargo/registry \
    --mount=type=cache,target=/usr/local/cargo/git \
    --mount=type=cache,target=/build/target \
    CARGO_TARGET_DIR=/build/target \
    cargo install --git ${CAR_MECHANIC_REPO} --rev ${CAR_MECHANIC_REV} --locked --root /out

FROM python:3.14 AS base

COPY --from=builder /opt/venv /opt/venv
WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV PATH="/opt/venv/bin:$PATH"

FROM base AS agent

# Xvfb plus Firefox's runtime libraries, so a run with SKIP_FIREFOX_BUILD=false can
# run a desktop perf test locally. ffmpeg is what browsertime's visual metrics use.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        xvfb x11-utils \
        fonts-liberation fonts-dejavu-core \
        libgtk-3-0t64 libdbus-glib-1-2 libx11-xcb1 libxtst6 libxt6 libpci3 \
        libasound2t64 libnss3 libnspr4 libgbm1 libdrm2 libxcomposite1 \
        libxdamage1 libxfixes3 libxrandr2 libxkbcommon0 libpango-1.0-0 \
        libcairo2 libatk1.0-0t64 libatk-bridge2.0-0t64 libcups2t64 \
        libatspi2.0-0t64 \
        zip unzip bzip2 \
        ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# treeherder-cli (MPL-2.0) lets the agent query Firefox CI: what failed on a push,
# when a failure started, how often a job passes. Installed from its release build,
# which exists for amd64 and arm64 Linux, by a pinned and checked cargo-binstall that
# never falls back to a build from source and sends no telemetry.
ARG TARGETARCH
ARG CARGO_BINSTALL_VERSION=1.26.2
ARG CARGO_BINSTALL_SHA256_AMD64=9e0e064f189a9abb9f8df5fb93c3c810ef5cc19e7212d998c7a64c9e4d3527d5
ARG CARGO_BINSTALL_SHA256_ARM64=a235250cd684af9bf1e3a1e4c216b1d36e6c553553d5d789744f27689d81c2d6
ARG TREEHERDER_CLI_VERSION=0.4.0
RUN case "${TARGETARCH:-amd64}" in \
        amd64) arch=x86_64 sha="${CARGO_BINSTALL_SHA256_AMD64}" ;; \
        arm64) arch=aarch64 sha="${CARGO_BINSTALL_SHA256_ARM64}" ;; \
        *) echo "cargo-binstall has no build for ${TARGETARCH}" >&2; exit 1 ;; \
    esac \
    && curl -fsSL -o /tmp/cargo-binstall.tgz \
        "https://github.com/cargo-bins/cargo-binstall/releases/download/v${CARGO_BINSTALL_VERSION}/cargo-binstall-${arch}-unknown-linux-musl.tgz" \
    && echo "${sha}  /tmp/cargo-binstall.tgz" | sha256sum -c - \
    && tar -xzf /tmp/cargo-binstall.tgz -C /tmp cargo-binstall \
    && /tmp/cargo-binstall --no-confirm --no-track --strategies crate-meta-data \
        --disable-telemetry \
        --install-path /usr/local/bin treeherder-cli@${TREEHERDER_CLI_VERSION} \
    && rm /tmp/cargo-binstall /tmp/cargo-binstall.tgz
# treeherder-cli would check crates.io for a newer version on each run.
ENV MOZTOOLS_UPDATE_CHECK=0

# hackbot.toml lives at the agent root (not inside the package), so copy it into
# the working dir; the runtime discovers it there (cwd) at startup.
COPY agents/perftest-repair/hackbot.toml /app/hackbot.toml
COPY agents/perftest-repair/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

RUN useradd --create-home --shell /bin/bash agent \
    && mkdir -p /workspace \
    && chown agent:agent /workspace \
    # Xvfb runs unprivileged and cannot create its own socket directory.
    && mkdir -p /tmp/.X11-unix \
    && chmod 1777 /tmp/.X11-unix

COPY --from=car-mechanic /out/bin/car-mechanic /usr/local/bin/car-mechanic

# `mach bootstrap` installs the toolchain here at runtime; put it on PATH so the
# agent's own `./mach build` (and the build_firefox tool) find rustc/clang.
ENV PATH="/home/agent/.cargo/bin:/home/agent/.mozbuild/clang/bin:${PATH}"
ENV DISPLAY=:99

USER agent

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
CMD ["python", "-m", "hackbot_agents.perftest_repair"]

FROM base AS broker

RUN useradd --create-home --shell /bin/bash broker

USER broker

EXPOSE 8765

CMD ["python", "-m", "hackbot_agents.perftest_repair.broker"]
