# syntax=docker/dockerfile:1
# Sandbox shared by all agent setups: the same tools, the same user, and the
# same filesystem layout for Claude Code and Codex. Network access is decided
# at run time (see src/reassess/sandbox.py), not here.

FROM python:3.12-slim-bookworm

ARG CODEX_VERSION=0.156.0
ARG CLAUDE_CODE_VERSION=2.1.284
ARG CSP5_VERSION=0.2.19
# Optional: a CSP5 wheel or sdist in sandbox/wheels/ to install instead of csp5==CSP5_VERSION
# from PyPI (for unreleased versions). Empty for the published package.
ARG CSP5_WHEEL=
ARG NAUTY_VERSION=2_9_3
ARG SURGE_REF=3f8ad4c9ce96f6eef22ff5f25c30bfbdacc09911

RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential ca-certificates curl git gnupg procps ripgrep zlib1g-dev \
  && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
  && apt-get install -y --no-install-recommends nodejs \
  && rm -rf /var/lib/apt/lists/*

RUN npm install -g "@openai/codex@${CODEX_VERSION}" "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
  && npm cache clean --force

# surge (constitutional isomer generator), built against nauty
RUN set -eux; \
  curl -fsSL -o /tmp/nauty.tar.gz "https://users.cecs.anu.edu.au/~bdm/nauty/nauty${NAUTY_VERSION}.tar.gz"; \
  tar -xzf /tmp/nauty.tar.gz -C /opt; mv "/opt/nauty${NAUTY_VERSION}" /opt/nauty; \
  cd /opt/nauty && ./configure && make -j"$(nproc)" nautyL1.a; \
  git clone https://github.com/StructureGenerator/surge.git /opt/surge; \
  git -C /opt/surge checkout --detach "${SURGE_REF}"; \
  make -C /opt/surge/src surge NAUTY=/opt/nauty NAUTYLIB=/opt/nauty CCOPT="-O3"; \
  install -m 0755 /opt/surge/src/surge /usr/local/bin/surge; \
  rm -rf /opt/surge /opt/nauty /tmp/nauty.tar.gz

# Python tools. CPU-only PyTorch keeps the image small.
COPY wheels/ /tmp/wheels/
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.14.0 \
  && if [ -n "$CSP5_WHEEL" ]; then CSP5_SPEC="/tmp/wheels/$CSP5_WHEEL"; else CSP5_SPEC="csp5==$CSP5_VERSION"; fi \
  && pip install --no-cache-dir "$CSP5_SPEC" \
       rdkit==2025.9.2 numpy==2.5.3 scipy==1.18.1 pandas==3.0.6 \
  && rm -rf /tmp/wheels

# Solvent-specific 1H models for the solvents in the case set, fetched at build
# time because runs have no internet access. 13C uses the bundled base model.
ENV CSP5_MODEL_CACHE_DIR=/opt/csp5-models
RUN python - <<'EOF'
from csp5 import model_registry as registry
for solvent in ("cd3od", "dmso-d6", "pyridine-d5", "d2o"):
    spec = registry.get_model_spec("1H", solvent=solvent)
    print(solvent, registry.resolve_model_weights(spec))
EOF
RUN mkdir -p /opt/csp5-models && chmod -R a+rX /opt/csp5-models

COPY tools/nmr_score.py /usr/local/bin/nmr-score
COPY allow_proxy.py /opt/allow_proxy.py
RUN chmod 0755 /usr/local/bin/nmr-score

RUN useradd --create-home --uid 1000 --shell /bin/bash agent
USER agent
WORKDIR /work
