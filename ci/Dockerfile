# The container CI's jobs run in (.forgejo/workflows/ci.yml and deploy.yml), so no job installs anything.
# ci.yml's ci-image job (adham/ci's build-ci-image) builds it only when the registry doesn't have it yet: the tag is ci- and a
# hash of the files in ci/, so changing this file or requirements.txt builds a new image on the next push, with no edit to ci.yml.
# Every base is pinned by digest and Renovate bumps them. Terraform and ShellCheck are copied from their official images;
# Node is the base because the checkout action runs on it.
FROM hashicorp/terraform:1.17.3@sha256:6d6999dfef9c3b8c2e2b34bd13cd8c5f856b17565933d505c62add4893891a0f AS terraform
FROM koalaman/shellcheck:v0.12.0@sha256:58f379f5dc85dd049c9795f66706745f7cf9c8638f5149f4a5b87c0d42de4149 AS shellcheck

FROM node:22.24.0-trixie-slim@sha256:8aab0e10f343ab58893adc2250a47ec2bd1d3bf0d255e2d971a3045abbaea4e1

COPY --from=terraform /bin/terraform /usr/local/bin/terraform
COPY --from=shellcheck /bin/shellcheck /usr/local/bin/shellcheck
COPY requirements.txt /tmp/requirements.txt

# Debian trixie's Python is 3.13. Ansible goes in a venv on PATH, since Debian doesn't allow pip into the system Python.
# The deploy needs the rest: openssh-client for Ansible, jq for scripts/plan-guard, curl to post the plan on the PR.
ENV PATH=/opt/venv/bin:$PATH
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git jq openssh-client python3 python3-venv \
 && python3 -m venv /opt/venv \
 && pip install --no-cache-dir -r /tmp/requirements.txt \
 && rm -rf /var/lib/apt/lists/* /tmp/requirements.txt
