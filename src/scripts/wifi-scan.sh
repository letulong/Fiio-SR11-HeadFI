#!/bin/sh
# FiiO SR11 Pure POSIX Shell / Busybox Wi-Fi Scanner (Zero Python dependency)
# Busybox applet PATH fallback: FiiO SR11 ships no pkill/pgrep symlinks in PATH.
if ! command -v pgrep >/dev/null 2>&1; then
    pgrep() { /bin/busybox-mod pgrep "$@"; }
fi
if ! command -v pkill >/dev/null 2>&1; then
    pkill() { /bin/busybox-mod pkill "$@"; }
fi

WLAN_IF="${1:-wlan0}"

# Auto-heal: Ensure wpa_supplicant is running on wlan0 before scanning
if command -v wpa_supplicant >/dev/null 2>&1 && ! pgrep -f "wpa_supplicant.*$WLAN_IF" >/dev/null 2>&1; then
    CONF="/usr/data/wpa_supplicant.conf"
    [ ! -f "$CONF" ] && CONF="/etc/wpa_supplicant.conf"
    ifconfig "$WLAN_IF" up 2>/dev/null || true
    wpa_supplicant -B -i "$WLAN_IF" -c "$CONF" 2>/dev/null || true
    sleep 0.8
fi

# Use cached scan results immediately; refresh in background or only wait if empty
if command -v wpa_cli >/dev/null 2>&1; then
    RESULTS=$(wpa_cli -i "$WLAN_IF" scan_results 2>/dev/null)
    LINES=$(echo "$RESULTS" | grep -v '^$' | wc -l)
    if [ "$LINES" -le 1 ]; then
        wpa_cli -i "$WLAN_IF" scan >/dev/null 2>&1 || true
        sleep 2
        RESULTS=$(wpa_cli -i "$WLAN_IF" scan_results 2>/dev/null)
    else
        # Background refresh for next scan
        (wpa_cli -i "$WLAN_IF" scan >/dev/null 2>&1 || true) &
    fi

    echo "$RESULTS" | awk -F'\t' '
    NR > 1 && $5 != "" {
        dbm = $3 + 0;
        sig = 2 * (dbm + 100);
        if (sig < 0) sig = 0;
        if (sig > 100) sig = 100;
        sec = ($4 ~ /WPA/) ? "WPA2" : "Open";
        ssid = $5;
        gsub(/\\/, "\\\\", ssid);
        gsub(/"/, "\\\"", ssid);
        if (!seen[ssid] || sig > best_sig[ssid]) {
            seen[ssid] = 1;
            best_sig[ssid] = sig;
            best_sec[ssid] = sec;
            best_bssid[ssid] = $1;
            best_chan[ssid] = $2;
        }
    }
    END {
        printf("[");
        first = 1;
        for (s in seen) {
            if (!first) printf(",");
            printf("{\"ssid\":\"%s\",\"signal\":%d,\"security\":\"%s\",\"bssid\":\"%s\",\"channel\":\"%s\"}",
                   s, best_sig[s], best_sec[s], best_bssid[s], best_chan[s]);
            first = 0;
        }
        printf("]\n");
    }'
else
    echo "[]"
fi
