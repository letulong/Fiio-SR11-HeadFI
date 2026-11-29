#!/bin/sh
# =============================================================================
# FiiO SR11 ZenStream Edition - Unified System & Kernel Tuning
# Single Source of Truth for memory, network, storage, and wireless parameters
# =============================================================================
set -e

# 1. Audiophile Network Socket Buffers (Optimized for 88MB-128MB RAM)
echo 8388608 > /proc/sys/net/core/rmem_max 2>/dev/null || true
echo 8388608 > /proc/sys/net/core/wmem_max 2>/dev/null || true
echo 262144 > /proc/sys/net/core/rmem_default 2>/dev/null || true
echo 262144 > /proc/sys/net/core/wmem_default 2>/dev/null || true

# 2. Virtual Memory Swappiness & Cache Pressure from Platform Profile
SCRIPT_DIR=$(dirname "$0" 2>/dev/null || echo ".")
if [ -f "$SCRIPT_DIR/fiio-platform.sh" ]; then
    . "$SCRIPT_DIR/fiio-platform.sh" >/dev/null 2>&1 || true
elif [ -f "/usr/local/bin/fiio-platform.sh" ]; then
    . "/usr/local/bin/fiio-platform.sh" >/dev/null 2>&1 || true
fi
VFS_PRESSURE="${RECOMMENDED_VFS_CACHE_PRESSURE:-50}"
echo 10 > /proc/sys/vm/swappiness 2>/dev/null || true
echo "$VFS_PRESSURE" > /proc/sys/vm/vfs_cache_pressure 2>/dev/null || true

# 3. USB Block Queue Read-Ahead Buffer (Smooth DSD/Hi-Res Streaming without RAM cache bloat)
for q in /sys/block/sd*/queue/read_ahead_kb; do
    [ -f "$q" ] && echo 512 > "$q" 2>/dev/null || true
done

# 4. Broadcom Wi-Fi Zero-Jitter Radio Tuning (Minimize Audio Stream Latency)
if command -v wl >/dev/null 2>&1; then
    wl -i wlan0 PM 0 2>/dev/null || true
fi
if [ -f "/sys/class/net/wlan0/tx_queue_len" ]; then
    echo 1000 > /sys/class/net/wlan0/tx_queue_len 2>/dev/null || true
elif [ -d "/sys/class/net/wlan0" ]; then
    if command -v ip >/dev/null 2>&1; then
        ip link set wlan0 txqueuelen 1000 2>/dev/null || true
    elif command -v ifconfig >/dev/null 2>&1; then
        ifconfig wlan0 txqueuelen 1000 2>/dev/null || true
    fi
fi

# ---- Audiophile IRQ isolation (Ingenic X2000 dual-core) ----
# Audio threads run pinned to CPU1. Keep the audio data path (USB host IRQ —
# DAC + storage) on CPU1 so completions wake the stream thread directly, and
# push every radio/storage-noise IRQ (Wi-Fi SDIO, MAC, eMMC) to CPU0.
# Best-effort and idempotent; every write is optional (fail-safe).
if [ -f /proc/irq/9/smp_affinity ] && [ -d /sys/devices/system/cpu/cpu1 ]; then
    for i in 9; do
        [ -f /proc/irq/$i/smp_affinity ] && echo 2 > /proc/irq/$i/smp_affinity 2>/dev/null || true
    done
    for i in 44 53 75; do
        [ -f /proc/irq/$i/smp_affinity ] && echo 1 > /proc/irq/$i/smp_affinity 2>/dev/null || true
    done
fi

# ---- Streaming TCP & memory pressure ----
# TCP must not renegotiate congestion window after each idle gap — that is a
# classic source of NAA buffer underruns on quiet passages.
echo 0 > /proc/sys/net/ipv4/tcp_slow_start_after_idle 2>/dev/null || true
echo 2000 > /proc/sys/net/core/netdev_max_backlog 2>/dev/null || true
echo 10 > /proc/sys/vm/swappiness 2>/dev/null || true

# ---- ARP-flux prevention (2 interfaces on the same subnet) ----
# eth1 (Ethernet) + wlan0 (WiFi) both get a 192.168.1.x address from the same
# router. With both on one subnet the kernel answers ARP for an IP on the WRONG
# interface (ARP-flux), so peers cache the wrong MAC and every unicast/TCP fails
# with "No route to host" even though mDNS/ARP still work. This bit us for days
# (2026-11-12: device unreachable until this is applied). Fix in three layers:
#  1) arp_ignore=1   -> only answer ARP for an IP configured on the interface
#                       the request ARRIVED on (never cross-answer).
#  2) arp_announce=2 -> always advertise the best source address.
#  3) route metric   -> prefer eth1 for the LAN subnet (Ethernet = stable flash
#                       path; WiFi is only a fallback).
if [ -d /sys/class/net/eth1 ] && [ -d /sys/class/net/wlan0 ]; then
    echo 1 > /proc/sys/net/ipv4/conf/all/arp_ignore 2>/dev/null || true
    echo 2 > /proc/sys/net/ipv4/conf/all/arp_announce 2>/dev/null || true
    if command -v ip >/dev/null 2>&1 && [ "$(cat /sys/class/net/eth1/carrier 2>/dev/null)" = "1" ]; then
        ETH_SUBNET=$(ip -4 route show dev eth1 scope link 2>/dev/null | awk '{print $1; exit}')
        if [ -n "$ETH_SUBNET" ]; then
            ip route replace "$ETH_SUBNET" dev eth1 metric 10 2>/dev/null || true
            if ip -4 route show dev wlan0 scope link 2>/dev/null | grep -Fq "$ETH_SUBNET"; then
                ip route replace "$ETH_SUBNET" dev wlan0 metric 200 2>/dev/null || true
            fi
        fi
    fi
fi

# ---- WiFi radio policy BEGIN (2026-11-15, noise-floor investigation) ----
# "wifi_radio_policy" in fiio_config.json:
#   "always" (default)     -> radio untouched; WiFi-first users unaffected.
#   "ethernet_standby"     -> radio powered DOWN while Ethernet carries the
#                             link (EMI hygiene for the USB DAC noise floor)
#                             and brought back the moment Ethernet drops —
#                             the device never loses its wireless fallback.
# The watchdog's wifi-station maintenance respects this policy too, so the
# two scripts never fight over the link state.
NET_SYSFS="${NET_SYSFS:-/sys/class/net}"
WIFI_RADIO_CONFIG="${WIFI_RADIO_CONFIG:-/usr/data/fiio/config/fiio_config.json}"
get_wifi_radio_policy() {
    for cf in "$WIFI_RADIO_CONFIG" /etc/fiio_config.json; do
        if [ -f "$cf" ] && grep -q '"wifi_radio_policy"[[:space:]]*:[[:space:]]*"ethernet_standby"' "$cf" 2>/dev/null; then
            echo "ethernet_standby"
            return
        fi
    done
    echo "always"
}
wifi_radio_apply() {
    [ "$(get_wifi_radio_policy)" = "ethernet_standby" ] || return 0
    ETH_LIVE=0
    if [ -f "$NET_SYSFS/eth1/carrier" ] && [ "$(cat "$NET_SYSFS/eth1/carrier" 2>/dev/null)" = "1" ]; then
        ifconfig eth1 2>/dev/null | grep -q "inet addr" && ETH_LIVE=1
    fi
    if [ "$ETH_LIVE" = "1" ]; then
        ip link set wlan0 down 2>/dev/null || ifconfig wlan0 down 2>/dev/null || true
        # keep the watchdog's wifi-retry throttle quiet while we hold the radio down
        # (use Unix epoch to match fiio-wifi-watchdog.sh's date +%s comparison)
        NOW=$(date +%s 2>/dev/null || cut -d. -f1 /proc/uptime 2>/dev/null || echo 0)
        echo $((NOW + 3600)) > "${WIFI_RETRY_TS_PATH:-/dev/shm/fiio_wifi_retry_ts}" 2>/dev/null || true
    else
        # Ethernet gone: hand the network back to WiFi
        ip link set wlan0 up 2>/dev/null || ifconfig wlan0 up 2>/dev/null || true
    fi
    return 0
}
wifi_radio_apply
# ---- WiFi radio policy END ----

sync 2>/dev/null || true
exit 0
