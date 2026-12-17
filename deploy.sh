#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RELEASE_NAME="wlse5uhw"
CHART_DIR="${SCRIPT_DIR}/helm/wlse5uhw"
NAMESPACE="wlse5u"

echo "==> Checking Helm installation..."
if ! command -v helm >/dev/null 2>&1; then
  echo "Error: Helm is not installed. Please install Helm before running this script." >&2
  exit 1
fi
helm version --short

echo "==> Deploying / upgrading Helm release '${RELEASE_NAME}' in namespace '${NAMESPACE}'..."
helm upgrade --install "${RELEASE_NAME}" "${CHART_DIR}" \
  --namespace "${NAMESPACE}" \
  --create-namespace \
  --wait

echo ""
echo "==> Helm release status:"
helm status "${RELEASE_NAME}" --namespace "${NAMESPACE}"
