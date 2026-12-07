# syntax=docker/dockerfile:1

# Pin the base image to a digest (mutable tags are a supply-chain risk);
# the tag `3.14-slim-bookworm` is kept for readability and Dependabot's
# docker ecosystem bumps tag and digest together. The digest is inlined on
# the FROM lines rather than referenced through an ARG: Dependabot's docker
# updater cannot rewrite an `@${VAR}` digest reference.
FROM python:3.14-slim-bookworm@sha256:3fe1a0b6c2d6b2ebb572906cdabeca75aeb558c0c17db5ffefbcf8094871c32b AS builder

# Install uv from the official image (tag kept for readability; digest-pinned).
COPY --from=ghcr.io/astral-sh/uv:0.11.21@sha256:ff07b86af50d4d9391d9daf4ff89ce427bc544f9aae87057e69a1cc0aa369946 /uv /uvx /bin/

# git is required: robotsix-llmio is a git dependency that uv fetches at build time.
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update \
    && apt-get install -y --no-install-recommends git=1:2.39.5-0+deb12u3 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Optimize uv for Docker builds.
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

# First layer: install only dependencies (cached unless pyproject.toml/uv.lock change).
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev

# Second layer: copy source and install the project itself.
COPY . .
# Fetch the shared robotsix-ui assets (vanilla.js + style.css) into the
# package static directory so the /settings page and the AppShell UI
# (/ui, /ui/calendars, /ui/contacts) can serve them.  v0.1.34 predates
# the AppShell; v0.1.48 is the first pin whose vanilla.js release asset
# exports mountAppShell (verified against the release artifact).
#
# Each download is verified against a pinned SHA-256 committed next to the
# version tag: a GitHub release asset can be re-uploaded/replaced under the
# same tag, so pinning the tag alone does not prevent a tampered/swapped
# asset from being baked into the image and served as active content to
# every UI/settings user.  Bump the version tag and BOTH hashes together.
RUN python -c "\
import hashlib, pathlib, urllib.request; \
base = 'https://github.com/damien-robotsix/robotsix-ui/releases/download/v0.1.48'; \
assets = { \
    'robotsix-ui.css': ('style.css', '30e005e43e65e9445f5c0b8783cf741c508ada66a5a1c515e03c713f2318dce3'), \
    'robotsix-ui-vanilla.js': ('vanilla.js', 'e7f210d4089171c4741720a58978ab7952a51e343771698ede34d1073f9a6ae7'), \
}; \
out = pathlib.Path('src/robotsix_calendar/api/static'); \
out.mkdir(parents=True, exist_ok=True); \
[ \
    ( \
        data := urllib.request.urlopen(f'{base}/{asset}').read(), \
        digest := hashlib.sha256(data).hexdigest(), \
        (_ for _ in ()).throw(SystemExit(f'checksum mismatch for {asset}: expected {expected}, got {digest}')) if digest != expected else None, \
        (out / dest).write_bytes(data), \
    ) \
    for dest, (asset, expected) in assets.items() \
]"
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# Runtime stage: minimal image with only the virtualenv and source.
FROM python:3.14-slim-bookworm@sha256:3fe1a0b6c2d6b2ebb572906cdabeca75aeb558c0c17db5ffefbcf8094871c32b AS runtime

# Upgrade vulnerable system packages, then remove pip (not needed at
# runtime).  libpcre2-8-0 in the slim-bookworm base trips container CVEs
# (CVE-2026-89156..89161, CVE-2026-86145).  openssl/libssl3 in the base
# trips CVE-2026-63072/63074/63076/54874/42767/75803 (fixed in
# 3.0.22-1~deb12u1) and tzdata trips DLA-4792-1 (fixed in
# 2026c-0+deb12u1); --only-upgrade pulls the Debian-security-patched
# build at image-build time without adding the package if it is absent.
# Removing pip also removes its vendored msgpack 1.1.2 which triggers
# GHSA-6v7p-g79w-8964.  setuptools<78.1.1 has CVE-2025-47273.
# DL3008 (pin apt versions) is intentionally suppressed here: this is an
# `--only-upgrade` of the listed packages to whatever Debian-security-
# patched build is current at image-build time.  Pinning an exact version
# would defeat the security-upgrade intent and break builds when a new
# patch supersedes the pinned version.  The `hadolint ignore` directive
# must sit on the line immediately preceding the RUN instruction to take
# effect.
# hadolint ignore=DL3008
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update \
    && apt-get install -y --no-install-recommends --only-upgrade \
        libpcre2-8-0 openssl libssl3 tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --no-cache-dir --upgrade 'setuptools>=78.1.1' \
    && find /usr/local/lib/python3.14/site-packages \
        -maxdepth 1 \( -name 'pip' -o -name 'pip-*.dist-info' \) \
        -exec rm -rf {} + \
    && rm -f /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.14

# Create a dedicated non-root user. uid/gid 1000 is the fleet convention
# (chat/auto-mail/mill): the shared claude-auth volume central-deploy mounts
# for the claudeSDK transport is owned by uid 1000 with mode 700, so any
# other uid cannot read the credentials.
RUN groupadd -g 1000 app && useradd -u 1000 -g app -m -d /app -s /bin/false app

WORKDIR /app

# Copy the virtualenv, source, config, and healthcheck from the builder.
COPY --from=builder --chown=app:app /app/.venv /app/.venv
COPY --from=builder --chown=app:app /app/src /app/src
COPY --from=builder --chown=app:app /app/config /app/config

# Create config directory for volume mount.
RUN mkdir -p /app/config && chown app:app /app/config

# Runtime configuration.
ENV PATH="/app/.venv/bin:${PATH}" \
    ROBOTSIX_CONFIG_FILE=/app/config/config.json

USER 1000

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD ["calendar-agent-healthcheck"]

CMD ["calendar-agent"]
