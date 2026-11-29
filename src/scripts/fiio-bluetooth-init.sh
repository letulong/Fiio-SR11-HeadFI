#!/bin/sh
# =============================================================================
# FIIO SR11 ZENSTREAM - BLUETOOTH A2DP SINK INITIALIZER
# Configures Broadcom AP6359S / BCM4359C0 as Hi-Fi Audio Receiver
# =============================================================================

# Busybox applet PATH fallback: FiiO SR11 ships no pkill/pgrep symlinks in PATH.
if ! command -v pgrep >/dev/null 2>&1; then
    pgrep() { /bin/busybox-mod pgrep "$@"; }
fi
if ! command -v pkill >/dev/null 2>&1; then
    pkill() { /bin/busybox-mod pkill "$@"; }
fi
# Wait for bluetooth daemon to start
sleep 2

# Power on controller and set friendly name
bluetoothctl power on >/dev/null 2>&1
bluetoothctl system-alias "FiiO SR11 Hi-Res" >/dev/null 2>&1
bluetoothctl discoverable on >/dev/null 2>&1
bluetoothctl pairable on >/dev/null 2>&1

# Set Bluetooth Class: 0x200414 (Audio/Video Hi-Fi Loudspeaker/Headphones)
HCI_DEV="hci0"
[ ! -d /sys/class/bluetooth/hci0 ] && [ -d /sys/class/bluetooth/hci1 ] && HCI_DEV="hci1"
if command -v hciconfig >/dev/null 2>&1; then
    hciconfig "$HCI_DEV" class 0x200414 2>/dev/null || true
    hciconfig "$HCI_DEV" pscan iscan 2>/dev/null || true
fi

# Start auto-accept pairing agent in background if not running (NoInputNoOutput)
if command -v bt-agent >/dev/null 2>&1 && ! pgrep -f "bt-agent -c NoInputNoOutput" >/dev/null; then
    bt-agent -c NoInputNoOutput -d >/dev/null 2>&1 &
fi

# Ensure bluealsa-aplay is active
if command -v systemctl >/dev/null 2>&1; then
    systemctl is-active --quiet bluealsa-aplay || systemctl start bluealsa-aplay >/dev/null 2>&1 || true
fi

exit 0
