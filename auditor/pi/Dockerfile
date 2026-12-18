# The image of the Pi harness (ADR-0015, docs/description-auditor.md): the own-loop
# auditor's base image, plus Node.js, ripgrep and fd (Pi's grep and find tools run them)
# and Pi itself, all installed here at build time: an audit fetches nothing.
#
# Built on the enclave by auditor/enclave/deploy.sh (`docker compose build auditor-pi`).
# python:3.12-alpine (2026-11, Alpine 3.24), the same digest as the auditor service. The pins are
# what Alpine 3.24 serves (checked 2026-12-18); it drops superseded versions, so a pin that
# fails to install needs bumping to the current one (`apk search -x nodejs`).
FROM python@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89
RUN apk add --no-cache nodejs=24.24.0-r0 npm=11.12.1-r0 ripgrep=15.1.0-r0 fd=10.2.0-r3 \
    && npm install --global --no-fund --no-audit --ignore-scripts @earendil-works/pi-coding-agent@1.7.0 \
    && npm cache clean --force \
    && apk del --no-cache npm \
    && pi --version
# Pi's configuration (models.json: the served model as its only provider, with the audit's
# seed) is written per audit by the harness, on the service's tmpfs (compose.yaml).
