#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
REMOTE_HOST="${DEPLOY_HOST:-192.168.2.165}"
REMOTE_USER="${DEPLOY_USER:-root}"
REMOTE_DIR="${DEPLOY_DIR:-/data/assistant/contractpack}"
SSH_TARGET="${REMOTE_USER}@${REMOTE_HOST}"
IMAGE_NAME="${IMAGE_NAME:-contractpack:local}"

cd "${ROOT_DIR}"

if [[ ! -f deploy/configs/contractpack.toml ]]; then
  echo "missing deploy/configs/contractpack.toml" >&2
  exit 1
fi

ssh -o BatchMode=yes "${SSH_TARGET}" "mkdir -p '${REMOTE_DIR}/src' '${REMOTE_DIR}/configs' '${REMOTE_DIR}/workspace/input' '${REMOTE_DIR}/workspace/output' '${REMOTE_DIR}/deploy'"

rsync -az --delete \
  --exclude '.git/' \
  --exclude '.venv/' \
  --exclude '.venv*/' \
  --exclude '__pycache__/' \
  --exclude '.pytest_cache/' \
  --exclude '.ruff_cache/' \
  --exclude '.mypy_cache/' \
  --exclude '.codegraph/' \
  --exclude 'workspace/output/' \
  --exclude 'workspace/input/' \
  --exclude '.contractpack/' \
  ./ "${SSH_TARGET}:${REMOTE_DIR}/src/"

rsync -az deploy/docker-compose.yml "${SSH_TARGET}:${REMOTE_DIR}/deploy/"

# Keep host-side edits on later deploys; seed configs only when missing.
ssh -o BatchMode=yes "${SSH_TARGET}" bash -s <<EOF
set -euo pipefail
if [[ ! -f '${REMOTE_DIR}/configs/contractpack.toml' ]]; then
  echo "seeding configs"
fi
EOF

rsync -az --ignore-existing deploy/configs/ "${SSH_TARGET}:${REMOTE_DIR}/configs/"

# Always refresh sample fixtures used for smoke checks.
if [[ -f tests/fixtures/sample.docx ]]; then
  rsync -az tests/fixtures/sample.docx tests/fixtures/sample_text.pdf \
    "${SSH_TARGET}:${REMOTE_DIR}/workspace/input/"
fi

ssh -o BatchMode=yes "${SSH_TARGET}" bash -s <<EOF
set -euo pipefail
if ! docker image inspect python:3.12-alpine >/dev/null 2>&1; then
  docker pull docker.m.daocloud.io/library/python:3.12-alpine
  docker tag docker.m.daocloud.io/library/python:3.12-alpine python:3.12-alpine
fi
cd "${REMOTE_DIR}/src"
docker build --network=host -t "${IMAGE_NAME}" .
cd "${REMOTE_DIR}/deploy"
docker compose up -d --force-recreate
docker compose ps
docker images "${IMAGE_NAME}" --format "{{.Repository}}:{{.Tag}} {{.Size}}"
EOF

echo "api:      http://${REMOTE_HOST}:11001/health"
echo "ui:       http://${REMOTE_HOST}:11002/dashboard.html"
echo "configs:  ${REMOTE_DIR}/configs"
echo "workspace:${REMOTE_DIR}/workspace"
