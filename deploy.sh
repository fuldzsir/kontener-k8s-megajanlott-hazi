#!/usr/bin/env bash
set -euo pipefail

export PATH="$HOME/.local/bin:$PATH"

RELEASE_NAME="webapp"
CHART_PATH="./helm/webapp"
NAMESPACE="jxzdgy"

if ! command -v helm >/dev/null 2>&1; then
  echo "Hiba: A 'helm' nincs telepítve vagy nem található a PATH-ban." >&2
  exit 1
fi

echo "Telepítés / frissítés indítása (release: ${RELEASE_NAME}, namespace: ${NAMESPACE})..."
helm upgrade --install "${RELEASE_NAME}" "${CHART_PATH}" \
  --namespace "${NAMESPACE}" \
  --create-namespace

echo ""
echo "Helm release állapota:"
helm status "${RELEASE_NAME}" --namespace "${NAMESPACE}"
