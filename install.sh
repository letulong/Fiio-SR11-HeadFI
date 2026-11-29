#!/usr/bin/env bash
# ==============================================================================
# FiiO SR11 ZenStream Edition - 1-Click Network Deployment Script
# ==============================================================================
# Installs custom bilingual Web UI, self-healing SQLite API, dynamic hardware
# abstraction layer, and audiophile kernel tweaks directly to an active FiiO SR11
# or compatible streamer over Telnet/HTTP.
# ==============================================================================

set -eo pipefail

DEVICE_IP="${1:-sr11.local}"
HTTP_PORT="${2:-8999}"
DRY_RUN="${DRY_RUN:-0}"

echo "============================================================"
echo " FiiO SR11 ZenStream Edition - Live Deployer"
echo " Target Device: ${DEVICE_IP}"
echo "============================================================"

# Resolve host local IP address reaching DEVICE_IP
HOST_IP=""
if command -v python3 >/dev/null 2>&1; then
    HOST_IP=$(python3 -c '
import socket, sys
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    s.connect((sys.argv[1], 80))
    print(s.getsockname()[0])
except Exception:
    pass
finally:
    s.close()
' "${DEVICE_IP}" 2>/dev/null || true)
fi
if [ -z "$HOST_IP" ] && command -v ip >/dev/null 2>&1; then
    HOST_IP=$(ip route get 1 2>/dev/null | awk '{print $7; exit}')
fi
if [ -z "$HOST_IP" ] && command -v ifconfig >/dev/null 2>&1; then
    HOST_IP=$(ifconfig 2>/dev/null | grep -E "inet (192\.168\.|10\.|172\.(1[6-9]|2[0-9]|3[01])\.)" | awk '{print $2}' | head -n 1)
fi
if [ -z "$HOST_IP" ]; then
    HOST_IP="127.0.0.1"
fi
echo "[INFO] Host Machine IP: ${HOST_IP}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Bundle icons into an ephemeral tarball for fast atomic transfer (strip macOS AppleDouble)
ICONS_TAR="${SCRIPT_DIR}/src/icons.tar.gz"
echo "[INFO] Packaging UI icon set..."
COPYFILE_DISABLE=1 tar --exclude='._*' --exclude='.DS_Store' -czf "${ICONS_TAR}" -C "${SCRIPT_DIR}/src/www" icons

# Start ephemeral background HTTP server for asset delivery
echo "[INFO] Starting local staging server on port ${HTTP_PORT}..."
python3 -m http.server "${HTTP_PORT}" --directory "${SCRIPT_DIR}/src" >/dev/null 2>&1 &
SERVER_PID=$!

cleanup() {
    rm -f "${ICONS_TAR}" 2>/dev/null || true
    if [ -n "${SERVER_PID}" ]; then
        kill "${SERVER_PID}" 2>/dev/null || true
    fi
}
trap cleanup EXIT INT TERM

# Wait until HTTP server is bound (or exit if it crashed)
for _i in 1 2 3 4 5; do
    if ! kill -0 "${SERVER_PID}" 2>/dev/null; then
        echo "[ERROR] Staging HTTP server failed to start on port ${HTTP_PORT}!"
        exit 1
    fi
    if command -v curl >/dev/null 2>&1 && curl -sf "http://127.0.0.1:${HTTP_PORT}/www/index.html" >/dev/null; then
        break
    fi
    sleep 0.5
done

if [ "$DRY_RUN" = "1" ]; then
    echo "[INFO] DRY_RUN mode enabled - verifying staging server..."
    curl -sf "http://127.0.0.1:${HTTP_PORT}/www/index.html" >/dev/null || {
        echo "[ERROR] Staging server test failed!"
        exit 1
    }
    echo "[SUCCESS] Staging server verified and assets ready for deployment."
    exit 0
fi

# Execute remote deployment via Pure Python Telnet (Python 3.13+ compatible, zero external dependencies)
echo "[INFO] Connecting to ${DEVICE_IP}:23 and deploying full runtime manifest..."
python3 "${SCRIPT_DIR}/tools/deploy_client.py" "${DEVICE_IP}" "${HOST_IP}:${HTTP_PORT}"


echo "============================================================"
echo " Deployment Complete & Verified!"
echo " Web UI: http://${DEVICE_IP}/"
echo " Enjoy your FiiO SR11 ZenStream Edition!"
echo "============================================================"
