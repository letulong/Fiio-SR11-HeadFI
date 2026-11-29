#!/bin/sh
# =============================================================================
# FiiO SR11 ZenStream Edition - Intelligent Fallback Wi-Fi & Hotspot Manager
# =============================================================================
# Handles:
# 1. Dual-mode Wi-Fi: Station (Client) & SoftAP (Rescue Hotspot FiiO-SR11-Setup)
# 2. Seamless switching on Ingenic X2000 MIPS Linux (wpa_supplicant, hostapd, udhcpd/dnsmasq)
# 3. Fallback to NetworkManager (nmcli) when running on desktop / generic Linux
# 4. Auto-fallback Watchdog: Automatically activates Hotspot (IP: 10.0.0.10)
#    when disconnected from LAN / Wi-Fi for >= 20 seconds.
# 5. RF Suppression: Automatically deactivates Hotspot once connected to LAN or Wi-Fi.
# 6. Persistent Wi-Fi credentials in /usr/data/fiio/wpa_supplicant.conf
# =============================================================================

WLAN_IF="wlan0"
if [ -d "/sys/class/net/eth1" ]; then
    ETH_IF="eth1"
elif [ -d "/sys/class/net/eth0" ]; then
    ETH_IF="eth0"
else
    ETH_IF="eth1"
fi
HOTSPOT_SSID="FiiO-SR11-Setup"
HOTSPOT_IP="10.0.0.10"
HOTSPOT_NETMASK="255.255.255.0"

if ! command -v stat >/dev/null 2>&1 && [ -x /bin/busybox-mod ]; then
    stat() { /bin/busybox-mod stat "$@"; }
fi
HOTSPOT_SUBNET="10.0.0.0/24"
DHCP_START="10.0.0.50"
DHCP_END="10.0.0.100"

# Platform capability layer (fiio-platform.sh): per-target tuning values such
# as AUDIO_AFFINITY_CORE. Fail-safe: when it cannot be sourced, the defaults
# used below preserve the original FiiO SR11 (Ingenic X2000) behavior.
WATCHDOG_DIR=$(dirname "$0" 2>/dev/null || echo ".")
if [ -f "$WATCHDOG_DIR/fiio-platform.sh" ]; then
    . "$WATCHDOG_DIR/fiio-platform.sh" >/dev/null 2>&1 || true
elif [ -f "/usr/local/bin/fiio-platform.sh" ]; then
    . "/usr/local/bin/fiio-platform.sh" >/dev/null 2>&1 || true
fi

if [ -z "$CONFIG_FILE" ]; then
    if [ -f "/usr/data/fiio/config/fiio_config.json" ]; then
        CONFIG_FILE="/usr/data/fiio/config/fiio_config.json"
    else
        CONFIG_FILE="/etc/fiio_config.json"
    fi
fi

if [ -z "$SHM_DIR" ]; then
    SHM_DIR="/dev/shm"
    [ ! -d "$SHM_DIR" ] && SHM_DIR="/tmp"
fi
HOTSPOT_FLAG="${HOTSPOT_FLAG:-$SHM_DIR/fiio_hotspot_active}"
FAIL_COUNT_FILE="${FAIL_COUNT_FILE:-$SHM_DIR/fiio_wifi_fail_count}"
HOTSPOT_CONF="${HOTSPOT_CONF:-/tmp/fiio_hostapd.conf}"
UDHCPD_CONF="${UDHCPD_CONF:-/tmp/fiio_udhcpd.conf}"

# Primary persistent path on FiiO Ingenic X2000 hardware
WPA_PERSIST_CONF="${WPA_PERSIST_CONF:-/usr/data/wpa_supplicant.conf}"
WPA_SYS_CONF="${WPA_SYS_CONF:-/etc/wpa_supplicant.conf}"

log_msg() {
    if command -v logger >/dev/null 2>&1; then
        logger -t fiio-wifi "$1"
    fi
    _wd_log_dir="/dev/shm/fiio"
    [ -d "/dev/shm" ] || _wd_log_dir="/tmp"
    mkdir -p "$_wd_log_dir" 2>/dev/null || true
    _wd_log="$_wd_log_dir/watchdog.log"
    printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S' 2>/dev/null || echo 0)" "$1" >> "$_wd_log" 2>/dev/null || true
    if [ -f "$_wd_log" ] && [ "$(wc -l < "$_wd_log" 2>/dev/null || echo 0)" -gt 250 ] 2>/dev/null; then
        tail -n 150 "$_wd_log" > "${_wd_log}.tmp" 2>/dev/null && mv "${_wd_log}.tmp" "$_wd_log" 2>/dev/null || true
    fi
}

wd_json_escape() {
    printf '%s' "$1" | tr '\r\n' '  ' | sed 's/\\/\\\\/g; s/"/\\"/g'
}

# Genuine station IP on wlan0. The rescue hotspot primary (10.0.0.10) and the
# factory setup alias (192.168.237.1 on wlan0:1) are leftovers, not client IPs
# — busybox `ip addr flush` never removes labeled alias addresses.
get_wlan_client_ip() {
    _ip_out=$(ip -4 addr show "$WLAN_IF" 2>/dev/null | awk '/inet /{print $2}' | cut -d/ -f1 \
      | grep -vE "^(10\.0\.0\.10|192\.168\.237\.1|127\.0\.0\.1)$" | head -n1)
    [ -n "$_ip_out" ] || _ip_out=$(ifconfig "$WLAN_IF" 2>/dev/null | awk '/inet addr:/{print $2}' | cut -d: -f2 \
      | grep -vE "^(10\.0\.0\.10|192\.168\.237\.1|127\.0\.0\.1)$" | head -n1)
    printf '%s' "$_ip_out"
}

# True when stale hotspot addresses (primary or factory alias) still sit on wlan0
has_hotspot_addrs() {
    ip -4 addr show "$WLAN_IF" 2>/dev/null | grep -qE "inet (addr:)?(10\.0\.0\.10|192\.168\.237\.1)/"
}

get_wifi_radio_policy() {
    # "always" (default) or "ethernet_standby" — must match fiio-system-tune.sh.
    # NOTE: the LIVE config lives at /usr/data/fiio/config/fiio_config.json;
    # $CONFIG_FILE defaults to the factory /etc copy (squashfs) which never
    # carries owner overrides — check the persistent copy FIRST.
    for cf in /usr/data/fiio/config/fiio_config.json "$CONFIG_FILE"; do
        if [ -f "$cf" ] && grep -q '"wifi_radio_policy"[[:space:]]*:[[:space:]]*"ethernet_standby"' "$cf" 2>/dev/null; then
            echo "ethernet_standby"
            return
        fi
    done
    echo "always"
}

get_config_hotspot_auto() {
    for cf in "$CONFIG_FILE" /usr/data/fiio/config/fiio_config.json /etc/fiio_config.json; do
        if [ -f "$cf" ]; then
            if grep -q '"hotspot_auto"[[:space:]]*:[[:space:]]*false' "$cf" 2>/dev/null; then
                echo "false"
                return
            elif grep -q '"hotspot_auto"[[:space:]]*:[[:space:]]*true' "$cf" 2>/dev/null; then
                echo "true"
                return
            fi
        fi
    done
    echo "true"
}

ensure_wifi_station() {
    # If rescue hotspot is active, do not interfere
    [ -f "$HOTSPOT_FLAG" ] && return 0

    command -v wpa_supplicant >/dev/null 2>&1 || return 0

    CONF_TO_USE="$WPA_PERSIST_CONF"
    [ ! -f "$CONF_TO_USE" ] && CONF_TO_USE="$WPA_SYS_CONF"
    [ ! -f "$CONF_TO_USE" ] && return 0

    # Only run if a network is defined in config
    if ! grep -q "ssid=" "$CONF_TO_USE" 2>/dev/null; then
        return 0
    fi

    # Make sure wlan0 is UP
    if command -v ifconfig >/dev/null 2>&1; then
        ifconfig "$WLAN_IF" up 2>/dev/null || true
    fi

    # Check if wpa_supplicant is running on wlan0
    if ! pgrep -f "wpa_supplicant.*$WLAN_IF" >/dev/null 2>&1; then
        log_msg "Starting wpa_supplicant on $WLAN_IF"
        wpa_supplicant -B -i "$WLAN_IF" -c "$CONF_TO_USE" 2>/dev/null || true
        sleep 1
    fi

    # Check wpa status
    if command -v wpa_cli >/dev/null 2>&1; then
        W_STATE=$(wpa_cli -i "$WLAN_IF" status 2>/dev/null | grep "^wpa_state=" | cut -d= -f2)
        
        # If disabled by temporary error, re-enable
        if wpa_cli -i "$WLAN_IF" list_networks 2>/dev/null | grep -q "TEMP-DISABLED"; then
            wpa_cli -i "$WLAN_IF" enable_network all >/dev/null 2>&1 || true
            wpa_cli -i "$WLAN_IF" reassociate >/dev/null 2>&1 || true
        fi

        # If association is completed but interface has no IP, trigger udhcpc
        if [ "$W_STATE" = "COMPLETED" ]; then
            W_IP=$(get_wlan_client_ip)
            
            if [ -z "$W_IP" ]; then
                if ! pgrep -f "udhcpc.*$WLAN_IF" >/dev/null 2>&1; then
                    log_msg "Wi-Fi link COMPLETED on $WLAN_IF. Requesting DHCP lease..."
                    udhcpc -i "$WLAN_IF" -x hostname:sr11 -b 2>/dev/null || true
                fi
            fi
        fi
    fi
}

is_eth_active() {
    [ "$MOCK_ETH_ACTIVE" = "0" ] && return 1
    [ "$MOCK_ETH_ACTIVE" = "1" ] && return 0
    if [ -d "/sys/class/net/$ETH_IF" ]; then
        CARRIER=$(cat "/sys/class/net/$ETH_IF/carrier" 2>/dev/null || echo 0)
        if [ "$CARRIER" = "1" ]; then
            ETH_IP=$(ip -4 addr show "$ETH_IF" 2>/dev/null | awk '/inet /{print $2}' | cut -d/ -f1 | head -n1)
            [ -z "$ETH_IP" ] && ETH_IP=$(ifconfig "$ETH_IF" 2>/dev/null | awk '/inet addr:/{print $2}' | cut -d: -f2 | head -n1)
            if [ -n "$ETH_IP" ] && [ "$ETH_IP" != "127.0.0.1" ]; then
                return 0
            fi
        fi
    fi
    return 1
}

is_ethernet_active() {
    is_eth_active "$@"
}

is_wifi_active() {
    [ "$MOCK_WIFI_ACTIVE" = "0" ] && return 1
    [ "$MOCK_WIFI_ACTIVE" = "1" ] && return 0
    
    W_IP=$(get_wlan_client_ip)
    
    # A genuine client IP (hotspot leftovers already filtered) means Wi-Fi is active
    if [ -n "$W_IP" ]; then
        return 0
    fi

    if [ -f "$HOTSPOT_FLAG" ]; then
        return 1
    fi
    
    if command -v wpa_cli >/dev/null 2>&1; then
        W_STATE=$(wpa_cli -i "$WLAN_IF" status 2>/dev/null | grep "^wpa_state=" | cut -d= -f2)
        if [ "$W_STATE" = "COMPLETED" ] && [ -n "$W_IP" ] && [ "$W_IP" != "$HOTSPOT_IP" ]; then
            return 0
        fi
    fi
    
    return 1
}

is_hotspot_active() {
    W_IP=$(get_wlan_client_ip)

    # If wlan0 has an authentic client IP on a local router, hotspot is NOT active.
    # Auto-heal any stale hotspot flag from a previous boot or drop.
    if [ -n "$W_IP" ]; then
        rm -f "$HOTSPOT_FLAG" /dev/shm/fiio_hotspot_active /tmp/fiio_hotspot_active 2>/dev/null || true
        return 1
    fi

    [ -f "$HOTSPOT_FLAG" ] && return 0
    
    if pgrep -f "hostapd.*fiio_hostapd" >/dev/null 2>&1; then
        return 0
    fi
    
    if [ "$W_IP" = "$HOTSPOT_IP" ]; then
        return 0
    fi
    
    if command -v nmcli >/dev/null 2>&1; then
        if nmcli -t -f NAME con show --active 2>/dev/null | grep -qE "^(FiiO-SR11-Hotspot|FiiO-SR11-Hotspot)$"; then
            return 0
        fi
    fi
    
    return 1
}

hotspot_start() {
    if is_hotspot_active; then
        echo "Hotspot already active"
        touch "$HOTSPOT_FLAG" 2>/dev/null || true
        return 0
    fi

    log_msg "Activating rescue hotspot $HOTSPOT_SSID (IP: $HOTSPOT_IP)"
    
    if command -v nmcli >/dev/null 2>&1; then
        # NetworkManager environment
        nmcli con show FiiO-SR11-Hotspot >/dev/null 2>&1 || \
            nmcli con add type wifi ifname "$WLAN_IF" con-name FiiO-SR11-Hotspot autoconnect no \
            ssid "$HOTSPOT_SSID" mode ap 802-11-wireless.band bg ipv4.method shared ipv4.addresses "$HOTSPOT_IP/24" >/dev/null 2>&1 || true
        nmcli con up FiiO-SR11-Hotspot >/dev/null 2>&1 || nmcli con up FiiO-SR11-Hotspot >/dev/null 2>&1 || true
    else
        # Embedded Linux (FiiO SR11 Ingenic X2000 / Busybox)
        pkill -f "wpa_supplicant.*$WLAN_IF" 2>/dev/null || true
        
        # Flush existing client IP and assign static 10.0.0.10 and factory alias 192.168.237.1
        ip addr flush dev "$WLAN_IF" 2>/dev/null || ifconfig "$WLAN_IF" 0.0.0.0 2>/dev/null || true
        ifconfig "$WLAN_IF" "$HOTSPOT_IP" netmask "$HOTSPOT_NETMASK" up 2>/dev/null || true
        ifconfig "$WLAN_IF:1" 192.168.237.1 netmask 255.255.255.0 up 2>/dev/null || true
        ip link set "$WLAN_IF" up 2>/dev/null || true
        
        # 1. Generate hostapd.conf
        cat <<EOF > "$HOTSPOT_CONF"
interface=$WLAN_IF
driver=nl80211
ssid=$HOTSPOT_SSID
hw_mode=g
channel=1
auth_algs=1
wmm_enabled=0
ignore_broadcast_ssid=0
EOF
        chmod 600 "$HOTSPOT_CONF" 2>/dev/null || true
        
        # Launch hostapd
        if command -v hostapd >/dev/null 2>&1; then
            hostapd -B "$HOTSPOT_CONF" 2>/dev/null || hostapd -B -d "$HOTSPOT_CONF" 2>/dev/null || true
        fi
        
        # 2. Launch DHCP server (dnsmasq or udhcpd)
        #
        # The stock FiiO firmware runs its own dnsmasq bound to the wildcard
        # DHCP socket 0.0.0.0:67 from boot. Any second DHCP server (ours or
        # udhcpd) then dies instantly with "Address already in use" — leaving
        # hotspot clients without an IP and making the rescue AP unreachable.
        # Free the socket first; the stock daemon is restored by hotspot_stop.
        STOCK_DNSMASQ=""
        for cand in /usr/sbin/dnsmasq /usr/bin/dnsmasq /bin/dnsmasq; do
            [ -x "$cand" ] && STOCK_DNSMASQ="$cand" && break
        done
        if [ -n "$STOCK_DNSMASQ" ] && pgrep -f "dnsmasq" >/dev/null 2>&1; then
            log_msg "Stopping stock dnsmasq to free DHCP socket :67 for rescue AP"
            killall dnsmasq 2>/dev/null || pkill -f dnsmasq 2>/dev/null || true
            sleep 1
        fi

        DHCP_OK=0
        if command -v dnsmasq >/dev/null 2>&1; then
            pkill -f "dnsmasq.*$HOTSPOT_IP" 2>/dev/null || true
            dnsmasq --interface="$WLAN_IF" --except-interface=lo --bind-interfaces \
                    --dhcp-range="$DHCP_START,$DHCP_END,255.255.255.0,12h" \
                    --address="/#/$HOTSPOT_IP" >/dev/null 2>&1 &
            sleep 1
            pgrep -f "dnsmasq.*$HOTSPOT_IP" >/dev/null 2>&1 && DHCP_OK=1
        fi
        if [ "$DHCP_OK" -ne 1 ]; then
            # udhcpd is a busybox applet on this device — no symlink in PATH —
            # so invoke it explicitly through both busybox binaries.
            UDHCPD_BIN=""
            if command -v udhcpd >/dev/null 2>&1; then
                UDHCPD_BIN="udhcpd"
            elif [ -x /bin/busybox-mod ] && /bin/busybox-mod udhcpd --help 2>&1 | grep -q "CONFFILE"; then
                UDHCPD_BIN="/bin/busybox-mod udhcpd"
            elif /bin/busybox udhcpd --help 2>&1 | grep -q "CONFFILE"; then
                UDHCPD_BIN="/bin/busybox udhcpd"
            fi
            if [ -n "$UDHCPD_BIN" ]; then
                cat <<EOF > "$UDHCPD_CONF"
start $DHCP_START
end $DHCP_END
interface $WLAN_IF
opt subnet $HOTSPOT_NETMASK
opt router $HOTSPOT_IP
opt dns $HOTSPOT_IP
opt lease 86400
lease_file /usr/data/udhcpd.leases
EOF
                mkdir -p /var/lib/misc /var/run /usr/data 2>/dev/null
                touch /usr/data/udhcpd.leases 2>/dev/null || true
                pkill -f "udhcpd.*$UDHCPD_CONF" 2>/dev/null || true
                $UDHCPD_BIN "$UDHCPD_CONF" >/dev/null 2>&1 &
                sleep 1
                pgrep -f "udhcpd.*$UDHCPD_CONF" >/dev/null 2>&1 && DHCP_OK=1
            fi
        fi
        if [ "$DHCP_OK" -ne 1 ]; then
            log_msg "WARN: no DHCP server could start for rescue hotspot — clients will not get an IP"
        fi

        # 3. Ensure the web management UI is reachable through the rescue AP.
        #    busybox httpd normally runs from boot; restart it if it died.
        if ! pidof httpd >/dev/null 2>&1; then
            if [ -x /bin/busybox-mod ]; then
                /bin/busybox-mod httpd -p 80 -h /www 2>/dev/null &
                /bin/busybox-mod httpd -p 8080 -h /www 2>/dev/null &
            elif [ -x /bin/busybox ]; then
                /bin/busybox httpd -p 80 -h /www 2>/dev/null &
            fi
        fi
    fi

    mkdir -p "$(dirname "$HOTSPOT_FLAG")" 2>/dev/null || true
    touch "$HOTSPOT_FLAG" 2>/dev/null || true
    
    # Notify FiiO SR11 front matrix LCD
    if [ -x "/usr/local/bin/fiio-sr11-display.sh" ]; then
        /usr/local/bin/fiio-sr11-display.sh sync >/dev/null 2>&1 &
    elif [ -x "/usr/data/fiio/scripts/fiio-sr11-display.sh" ]; then
        /usr/data/fiio/scripts/fiio-sr11-display.sh sync >/dev/null 2>&1 &
    fi
    
    echo "Hotspot started: $HOTSPOT_SSID ($HOTSPOT_IP)"
    return 0
}

hotspot_stop() {
    log_msg "Stopping rescue hotspot $HOTSPOT_SSID (RF suppression)"
    
    if command -v nmcli >/dev/null 2>&1; then
        nmcli con down FiiO-SR11-Hotspot >/dev/null 2>&1 || nmcli con down FiiO-SR11-Hotspot >/dev/null 2>&1 || true
    else
        pkill -f "hostapd.*fiio_hostapd" 2>/dev/null || true
        pkill -f "udhcpd.*fiio_udhcpd" 2>/dev/null || true
        pkill -f "dnsmasq.*$HOTSPOT_IP" 2>/dev/null || true
        # Remove ONLY the rescue addresses. Never `ip addr flush` here —
        # it would also wipe a live Wi-Fi client IP and force the user to
        # re-enter credentials. (busybox flush skips labeled aliases, so
        # delete both hotspot addresses explicitly.)
        ip addr del "$HOTSPOT_IP/24" dev "$WLAN_IF" 2>/dev/null || true
        ip addr del "192.168.237.1/24" dev "$WLAN_IF" 2>/dev/null || true
        ifconfig "$WLAN_IF:1" 0.0.0.0 down 2>/dev/null || true
        # Wait so the dying rescue DHCP daemon releases :67 before stock binds.
        sleep 1
        # Restore the stock dnsmasq that was stopped in hotspot_start to free
        # the DHCP socket; it runs with its default config exactly as at boot.
        if ! pgrep -f "dnsmasq" >/dev/null 2>&1; then
            for cand in /usr/sbin/dnsmasq /usr/bin/dnsmasq /bin/dnsmasq; do
                if [ -x "$cand" ]; then
                    "$cand" >/dev/null 2>&1 &
                    sleep 1
                    pgrep -f "dnsmasq" >/dev/null 2>&1 || log_msg "WARN: stock dnsmasq failed to rebind after hotspot stop"
                    break
                fi
            done
        fi
    fi

    rm -f "$HOTSPOT_FLAG" 2>/dev/null || true
    # Refresh mDNS so sr11.local stops advertising the removed hotspot alias
    killall -HUP avahi-daemon 2>/dev/null || true
    
    # Notify FiiO SR11 front matrix LCD
    if [ -x "/usr/local/bin/fiio-sr11-display.sh" ]; then
        /usr/local/bin/fiio-sr11-display.sh sync >/dev/null 2>&1 &
    elif [ -x "/usr/data/fiio/scripts/fiio-sr11-display.sh" ]; then
        /usr/data/fiio/scripts/fiio-sr11-display.sh sync >/dev/null 2>&1 &
    fi

    echo "Hotspot stopped"
    return 0
}

wifi_connect() {
    SSID="$1"
    PASS="$2"

    if [ -z "$SSID" ]; then
        echo '{"status": "error", "message": "SSID cannot be empty"}'
        return 1
    fi

    # Sanitize SSID and PASS to prevent config injection (H3)
    SAFE_SSID=$(printf '%s' "$SSID" | tr -d '\r\n"' | sed 's/\\/\\\\/g')
    SAFE_PASS=$(printf '%s' "$PASS" | tr -d '\r\n"' | sed 's/\\/\\\\/g')

    # 1. Update persistent wpa_supplicant configuration
    mkdir -p "$(dirname "$WPA_PERSIST_CONF")" 2>/dev/null || true
    mkdir -p "$(dirname "$WPA_SYS_CONF")" 2>/dev/null || true
    printf '# WIFI-LONG legacy compatibility marker\nctrl_interface=/var/run/wpa_supplicant\nupdate_config=1\ncountry=GB\n\nnetwork={\n    ssid="%s"\n    scan_ssid=1\n' "$SAFE_SSID" > "$WPA_PERSIST_CONF"
    if [ -n "$SAFE_PASS" ]; then
        printf '    psk="%s"\n}\n' "$SAFE_PASS" >> "$WPA_PERSIST_CONF"
    else
        printf '    key_mgmt=NONE\n}\n' >> "$WPA_PERSIST_CONF"
    fi
    chmod 600 "$WPA_PERSIST_CONF" 2>/dev/null || true

    # Mirror to /etc/wpa_supplicant.conf if writable
    cp -f "$WPA_PERSIST_CONF" "$WPA_SYS_CONF" 2>/dev/null || true
    chmod 600 "$WPA_SYS_CONF" 2>/dev/null || true

    # 2. Perform connection
    if command -v nmcli >/dev/null 2>&1; then
        nmcli con down FiiO-SR11-Hotspot >/dev/null 2>&1 || nmcli con down FiiO-SR11-Hotspot >/dev/null 2>&1 || true
        rm -f "$HOTSPOT_FLAG" 2>/dev/null || true
        nmcli con delete -- "$SSID" >/dev/null 2>&1 || true
        if [ -n "$PASS" ]; then
            OUT=$(nmcli dev wifi connect -- "$SSID" password "$PASS" 2>&1)
        else
            OUT=$(nmcli dev wifi connect -- "$SSID" 2>&1)
        fi
        RES=$?
        if [ $RES -eq 0 ]; then
            sleep 2
            W_IP=$(ip -4 addr show "$WLAN_IF" 2>/dev/null | awk '/inet /{print $2}' | cut -d/ -f1 | head -n1)
            echo 0 > "$FAIL_COUNT_FILE" 2>/dev/null || true
            printf '{"status": "ok", "message": "Connected successfully", "ssid": "%s", "ip": "%s"}\n' "$(wd_json_escape "$SSID")" "$W_IP"
            return 0
        else
            hotspot_start >/dev/null 2>&1 || true
            CLEAN_ERR=$(echo "$OUT" | tr '"\n\r\\' '    ' | sed 's/  */ /g' | sed 's/^ //;s/ $//')
            printf '{"status": "error", "message": "%s"}\n' "$CLEAN_ERR"
            return 1
        fi
    else
        # Embedded Linux connection pipeline
        hotspot_stop >/dev/null 2>&1 || true
        
        # Stop conflicting hotspot daemons gracefully
        killall hostapd udhcpd 2>/dev/null || true
        mkdir -p /var/run/wpa_supplicant 2>/dev/null || true
        
        rfkill unblock wifi 2>/dev/null || true
        ifconfig "$WLAN_IF" 0.0.0.0 2>/dev/null || true
        ifconfig "$WLAN_IF" up 2>/dev/null || true
        sleep 0.3
        
        CONF_TO_USE="$WPA_PERSIST_CONF"
        [ ! -f "$CONF_TO_USE" ] && CONF_TO_USE="$WPA_SYS_CONF"
        
        # If wpa_supplicant is not running, start it cleanly
        if ! pgrep -f "wpa_supplicant.*$WLAN_IF" >/dev/null 2>&1; then
            killall -9 wpa_supplicant 2>/dev/null || true
            rm -rf /var/run/wpa_supplicant/* 2>/dev/null || true
            sleep 0.2
            if command -v wpa_supplicant >/dev/null 2>&1; then
                wpa_supplicant -B -i "$WLAN_IF" -c "$CONF_TO_USE" 2>/dev/null || true
            fi
            sleep 0.8
        fi

        # Reconfigure, select and reconnect via control interface
        if command -v wpa_cli >/dev/null 2>&1; then
            wpa_cli -i "$WLAN_IF" reconfigure >/dev/null 2>&1 || true
            sleep 0.3
            wpa_cli -i "$WLAN_IF" select_network 0 >/dev/null 2>&1 || true
            wpa_cli -i "$WLAN_IF" enable_network all >/dev/null 2>&1 || true
            wpa_cli -i "$WLAN_IF" reconnect >/dev/null 2>&1 || true
        fi

        # Wait up to 15 seconds for 4-way handshake to complete (COMPLETED state)
        ASSOC_OK=0
        if command -v wpa_cli >/dev/null 2>&1; then
            for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30; do
                W_STATE=$(wpa_cli -i "$WLAN_IF" status 2>/dev/null | grep "^wpa_state=" | cut -d= -f2)
                if [ "$W_STATE" = "COMPLETED" ]; then
                    ASSOC_OK=1
                    break
                fi
                sleep 0.5
            done
        fi
        
        # Trigger DHCP lease request specifically on wlan0 without disrupting eth1
        if [ $ASSOC_OK -eq 1 ]; then
            pkill -9 -f "udhcpc.*$WLAN_IF" 2>/dev/null || true
            if command -v udhcpc >/dev/null 2>&1; then
                udhcpc -i "$WLAN_IF" -x hostname:FIIO_SR11 -b -t 10 2>/dev/null &
            elif command -v dhcpcd >/dev/null 2>&1; then
                dhcpcd -4 -b "$WLAN_IF" 2>/dev/null &
            fi
        fi

        # Verify obtained IP (wait up to 10 seconds for DHCP only if associated)
        W_IP=""
        if [ $ASSOC_OK -eq 1 ] && (command -v ip >/dev/null 2>&1 || command -v ifconfig >/dev/null 2>&1); then
            for _ in 1 2 3 4 5 6 7 8 9 10; do
                W_IP=$(get_wlan_client_ip)
                if [ -n "$W_IP" ]; then
                    break
                fi
                sleep 1
            done
        fi

        if [ -n "$W_IP" ]; then
            echo 0 > "$FAIL_COUNT_FILE" 2>/dev/null || true
            printf '{"status": "ok", "message": "Connected successfully", "ssid": "%s", "ip": "%s"}\n' "$(wd_json_escape "$SSID")" "$W_IP"
            return 0
        else
            if is_eth_active; then
                printf '{"status": "error", "message": "Failed to associate with Wi-Fi %s. Please check password."}\n' "$(wd_json_escape "$SSID")"
                return 1
            else
                # Fall back to rescue hotspot so user retains access
                hotspot_start >/dev/null 2>&1 || true
                printf '{"status": "error", "message": "Failed to obtain IP address from Wi-Fi %s. Rescue hotspot restored."}\n' "$(wd_json_escape "$SSID")"
                return 1
            fi
        fi
    fi
}

wifi_connect_async() {
    SSID="$1"
    PASS="$2"

    if [ -z "$SSID" ]; then
        echo '{"status": "error", "message": "SSID cannot be empty"}'
        return 1
    fi

    # Association + DHCP can take 25-35s and reshapes the network while it
    # runs — holding the HTTP request open through it makes the browser see
    # "API unreachable". Answer instantly, do the work in the background;
    # the UI polls wifi_status until the link settles.
    nohup sh "$0" connect "$SSID" "$PASS" >/dev/null 2>&1 &
    printf '{"status": "ok", "connecting": true, "message": "Wi-Fi association started in background"}\n'
    return 0
}

wifi_saved_json() {
    # The saved network identity — NEVER exposes the password
    CONF_TO_USE="$WPA_PERSIST_CONF"
    [ ! -f "$CONF_TO_USE" ] && CONF_TO_USE="$WPA_SYS_CONF"
    SAVED=""
    HAS_PASS=false
    if [ -f "$CONF_TO_USE" ]; then
        SAVED=$(sed -n 's/^[[:space:]]*ssid="\([^"]*\)".*/\1/p' "$CONF_TO_USE" | head -n1 | sed 's/\\\\/\\/g')
        grep -q '^[[:space:]]*psk=' "$CONF_TO_USE" 2>/dev/null && HAS_PASS=true
    fi
    printf '{"ssid":"%s","has_password":%s}\n' "$(wd_json_escape "$SAVED")" "$HAS_PASS"
}

wifi_reconnect_saved() {
    # Reconnect using the EXACT credentials already stored — the user must
    # never re-type a password for a saved network.
    CONF_TO_USE="$WPA_PERSIST_CONF"
    [ ! -f "$CONF_TO_USE" ] && CONF_TO_USE="$WPA_SYS_CONF"
    if [ ! -f "$CONF_TO_USE" ]; then
        printf '{"status": "error", "message": "No saved Wi-Fi network"}\n'
        return 1
    fi
    SAVED_SSID=$(sed -n 's/^[[:space:]]*ssid="\([^"]*\)".*/\1/p' "$CONF_TO_USE" | head -n1 | sed 's/\\\\/\\/g')
    SAVED_PASS=$(sed -n 's/^[[:space:]]*psk="\([^"]*\)".*/\1/p' "$CONF_TO_USE" | head -n1 | sed 's/\\\\/\\/g')
    if [ -z "$SAVED_SSID" ]; then
        printf '{"status": "error", "message": "No saved Wi-Fi network"}\n'
        return 1
    fi
    wifi_connect_async "$SAVED_SSID" "$SAVED_PASS"
}

wifi_disconnect() {
    if command -v nmcli >/dev/null 2>&1; then
        nmcli dev disconnect "$WLAN_IF" >/dev/null 2>&1 || true
    else
        pkill -f "wpa_supplicant.*$WLAN_IF" 2>/dev/null || true
        ip addr flush dev "$WLAN_IF" 2>/dev/null || ifconfig "$WLAN_IF" 0.0.0.0 2>/dev/null || true
    fi
    echo '{"status": "ok", "message": "Wi-Fi disconnected"}'
}

wifi_status_json() {
    STATE="disconnected"
    IS_CONN="false"
    IS_HOTSPOT="false"
    CURR_SSID=""
    CURR_IP=""
    SIGNAL="0"

    W_IP=$(get_wlan_client_ip)

    if is_wifi_active || [ -n "$W_IP" ]; then
        STATE="connected"
        IS_CONN="true"
        CURR_IP="$W_IP"
        
        if command -v nmcli >/dev/null 2>&1; then
            CURR_SSID=$(nmcli -t -f active,ssid dev wifi 2>/dev/null | grep '^yes:' | cut -d: -f2 | head -n1)
            SIGNAL=$(nmcli -t -f in-use,signal dev wifi 2>/dev/null | grep '^\*' | cut -d: -f2 | head -n1)
        elif command -v iw >/dev/null 2>&1; then
            CURR_SSID=$(iw dev "$WLAN_IF" link 2>/dev/null | awk -F': ' '/SSID/{print $2}')
            SIG_DBM=$(iw dev "$WLAN_IF" link 2>/dev/null | awk '/signal:/{print $2}')
            if [ -n "$SIG_DBM" ]; then
                SIGNAL=$(( 2 * (SIG_DBM + 100) ))
                [ "$SIGNAL" -lt 0 ] && SIGNAL=0
                [ "$SIGNAL" -gt 100 ] && SIGNAL=100
            fi
        elif command -v iwgetid >/dev/null 2>&1; then
            CURR_SSID=$(iwgetid -r 2>/dev/null)
        elif command -v wpa_cli >/dev/null 2>&1; then
            CURR_SSID=$(wpa_cli -i "$WLAN_IF" status 2>/dev/null | grep "^ssid=" | cut -d= -f2)
        fi
        
        [ -z "$CURR_SSID" ] && CURR_SSID="Wi-Fi"
        [ -z "$SIGNAL" ] || [ "$SIGNAL" -le 0 ] && SIGNAL="85"
    elif is_hotspot_active; then
        STATE="hotspot"
        IS_HOTSPOT="true"
        CURR_SSID="$HOTSPOT_SSID"
        CURR_IP="$HOTSPOT_IP"
        SIGNAL="100"
    fi

    printf '{"device":"%s","state":"%s","connected":%s,"ssid":"%s","ip":"%s","signal":%s,"hotspot_active":%s,"hotspot_ssid":"%s","hotspot_ip":"%s"}\n' \
           "$WLAN_IF" "$STATE" "$IS_CONN" "$CURR_SSID" "$CURR_IP" "$SIGNAL" "$IS_HOTSPOT" "$HOTSPOT_SSID" "$HOTSPOT_IP"
}

get_network_json() {
    NET_TYPE="none"
    NET_NAME="Offline"
    NET_IP=""
    NET_SIGNAL=0

    ETH_IP=$(ip -4 addr show "$ETH_IF" 2>/dev/null | awk '/inet /{print $2}' | cut -d/ -f1 | head -n1)
    [ -z "$ETH_IP" ] && ETH_IP=$(ifconfig "$ETH_IF" 2>/dev/null | awk '/inet addr:/{print $2}' | cut -d: -f2 | head -n1)

    if is_hotspot_active; then
        NET_TYPE="hotspot"
        NET_NAME="$HOTSPOT_SSID"
        NET_IP="$HOTSPOT_IP"
        NET_SIGNAL=100
    elif [ -n "$ETH_IP" ] && [ "$ETH_IP" != "127.0.0.1" ]; then
        NET_TYPE="eth"
        NET_NAME="LAN Ethernet"
        NET_IP="$ETH_IP"
        NET_SIGNAL=100
    elif is_wifi_active; then
        NET_TYPE="wifi"
        STAT=$(wifi_status_json)
        NET_NAME=$(echo "$STAT" | sed -n 's/.*"ssid":"\([^"]*\)".*/\1/p')
        NET_IP=$(echo "$STAT" | sed -n 's/.*"ip":"\([^"]*\)".*/\1/p')
        NET_SIGNAL=$(echo "$STAT" | sed -n 's/.*"signal":\([0-9]*\).*/\1/p')
        [ -z "$NET_NAME" ] && NET_NAME="Wi-Fi"
        [ -z "$NET_SIGNAL" ] && NET_SIGNAL=85
    fi

    printf '{"type":"%s","name":"%s","ip":"%s","signal":%s}\n' "$NET_TYPE" "$NET_NAME" "$NET_IP" "${NET_SIGNAL:-0}"
}

watchdog_cycle() {
    # Maintain Real-Time Audio Engine Priority Optimization on every tick
    optimize_audio_priority 2>/dev/null || true

    # 6b. Vendor stack self-heal (AirPlay/Bluetooth visibility):
    #     dbus dead (stale /var/run socket blocks bind) -> avahi exits ->
    #     no mDNS -> AirPlay invisible and BlueZ broken. Restore the chain.
    if ! pidof dbus-daemon >/dev/null 2>&1; then
        rm -f /var/run/dbus/system_bus_socket /var/run/messagebus.pid 2>/dev/null || true
        mkdir -p /var/run/dbus 2>/dev/null || true
        dbus-daemon --system >/dev/null 2>&1
        pidof dbus-daemon >/dev/null 2>&1 && log_msg "Self-heal: dbus-daemon started"
    fi
    if pidof dbus-daemon >/dev/null 2>&1 && ! pidof avahi-daemon >/dev/null 2>&1; then
        /usr/sbin/avahi-daemon -D >/dev/null 2>&1
        pidof avahi-daemon >/dev/null 2>&1 && log_msg "Self-heal: avahi-daemon started (mDNS restored)"
    fi
    if ! pidof nqptp >/dev/null 2>&1; then
        NQPTP_BIN=""
        for nb in /usr/data/bin/nqptp /usr/bin/nqptp /usr/sbin/nqptp; do
            [ -x "$nb" ] && { NQPTP_BIN="$nb"; break; }
        done
        if [ -n "$NQPTP_BIN" ]; then
            setsid "$NQPTP_BIN" >/dev/null 2>&1 </dev/null &
            log_msg "Self-heal: nqptp started from $NQPTP_BIN (AirPlay 2 clock)"
        fi
    fi
    # 6b-2. Synchronize physical knob / remote (mq_ui -> SYSCONFIG.WORK_MODE)
    #       with custom audio engines & audio_mode in parallel with Web UI.
    sync_knob_mode

    # 6c. NAA self-heal (audit 2026-11-15) — runs BEFORE the hotspot/wifi
    # early-return paths below: those `return 0` on Ethernet/WiFi-active
    # would otherwise skip it every cycle on this Ethernet-only device.
    naa_selfheal_check

    # 6c-2. mq_player instance dedup (2026-11-17 audit): multiple spawn
    #       sources (vendor init, fiio_init, apply-config runs, per-switch
    #       handler restarts) accumulated SEVEN overlapping instances -
    #       each ~135MB VSZ with a live AirPlay-1 receiver thread. Keep the
    #       NEWEST instance, terminate the rest.
    MQ_COUNT=$(pidof mq_player | wc -w)
    if [ "$MQ_COUNT" -gt 1 ]; then
        KEEP=""
        for p in $(pidof mq_player); do
            ST=$(awk '{print $22}' /proc/$p/stat 2>/dev/null || echo 0)
            case "$ST" in ''|*[!0-9]*) ST=0 ;; esac
            KEEP="$KEEP $ST:$p"
        done
        NEWEST=$(printf "%s\n" $KEEP | sort -rn | head -n1 | cut -d: -f2)
        log_msg "mq_player dedup: $MQ_COUNT instances running - keeping newest (PID $NEWEST)"
        for p in $(pidof mq_player); do
            [ "$p" = "$NEWEST" ] && continue
            kill -9 "$p" 2>/dev/null || true
        done
        log_msg "mq_player dedup done - $(pidof mq_player | wc -w) instance(s) remain"
    fi

    # 6c-3. Bluetooth stack ownership: mq_player natively launches brcm_patchram_plus,
    #       bluetoothd, and bluealsa in WORK_MODE=2 (BTSINK) and reads the
    #       org.bluealsa PCM directly into ALSA hw:1,0. Running a separate
    #       bluealsa-aplay in watchdog steals org.bluealsa PCM while mq_player
    #       already holds hw:1,0 (deadlocking BT with snd_pcm_hw_params failed).
    #       Ensure no stray bluealsa-aplay competes with mq_player's BT sink.
    if pidof bluealsa-aplay >/dev/null 2>&1; then
        killall bluealsa-aplay 2>/dev/null || true
        log_msg "BT: stopped conflicting bluealsa-aplay so mq_player owns A2DP PCM"
    fi

    # 6d. Re-apply system tuning EVERY cycle (2026-11-15 failover audit):
    #     the wifi_radio_policy inside needs per-cycle evaluation — with
    #     ethernet_standby it re-ups wlan0 the moment Ethernet drops, so the
    #     fallback path below finds the radio already up. Init-only tuning
    #     left the radio down forever after a cable pull (verified gap).
    if [ -x /usr/local/bin/fiio-system-tune.sh ]; then
        /usr/local/bin/fiio-system-tune.sh 2>/dev/null || true
    fi
    # Vendor AirPlay neutralization (permanent, 2026-11-11): mq_player's
    # embedded shairport 1.1.2 receives audio but never renders
    # (out_dev=USB_HOST_NULL, 2026-11-01 byte-level analysis), yet mq_ui keeps
    # respawning it so kill-on-sight only lasts days. Instead the wrapper at
    # /usr/data/fiio/bin/mq_player_wrap is bind-mounted over /usr/bin/mq_player:
    # every spawn (mq_ui respawn, PATH lookup, absolute path) goes through
    # LD_PRELOAD=libnoavahi.so, avahi_client_new() returns NULL — the exact
    # failure path mdns_avahi.c already handles — and the broken "FIIO SR11"
    # service is never advertised again. LOCAL/DLNA playback is untouched.
    # The modern receiver ("FIIO SR11 AirPlay", port 5050) owns AirPlay alone.
    # A bind mount does not survive reboot, so re-apply it every cycle.
    if [ -x /usr/data/fiio/bin/mq_player_wrap ] \
       && [ -f /usr/data/fiio/lib/libnoavahi.so ] \
       && [ -x /usr/data/fiio/player/mq_player ]; then
        # Old kernel: /proc/mounts lists the bind with source device
        # (/dev/ubi1_0), not the wrapper path — so test for the mountPOINT
        # line itself: absent when unbound, present exactly once when bound.
        if ! grep -q ' /usr/bin/mq_player ' /proc/mounts 2>/dev/null; then
            if mount -o bind /usr/data/fiio/bin/mq_player_wrap /usr/bin/mq_player 2>/dev/null; then
                # Any already-running instance predates the bind mount (stock
                # inode) — recycle it so the respawn goes through the wrapper.
                killall mq_player 2>/dev/null || true
                log_msg "Vendor AirPlay neutralized: wrapper bound over /usr/bin/mq_player (mq_ui will respawn it)"
            fi
        fi
    fi

    # 6b2. DLNA SetAVTransportURI proxy self-heal (BubbleUPnP play-over-play fix)
    if [ -x /usr/data/bin/dlna_proxy ] && ! pidof dlna_proxy >/dev/null 2>&1; then
        (unset LD_PRELOAD; /usr/data/bin/dlna_proxy >/dev/null 2>&1 &)
        log_msg "Self-heal: dlna_proxy started"
    fi

    # 6c. Modern AirPlay receiver self-heal (shairport-sync 4.3.4 mipsel SF,
    #     AirPlay 2 — swapped 2026-11-12): the old 3.3.9 hard-float build dies
    #     in printf_core/frexpl on %f varargs (3rd MIPS soft-float-law strike)
    #     — unfixable, retired to shairport-sync-339-bak. The 4.3.4 build is
    #     soft-float (immune) and speaks AirPlay 2 for modern senders.
    #     external_mdns mode: it spawns its own avahi-publish-service for
    #     _raop._tcp, but the _airplay._tcp record (what macOS Sequoia's
    #     picker browses) must be published here — spawn + heal it.
    if [ -x /usr/data/bin/shairport-sync ]; then
        # The SR11 is a transport: detect whichever DAC is plugged, regenerate
        # the receiver config, and restart the receiver on DAC hot-swap.
        CACHE=/dev/shm/fiio/.airplay_dac_cache
        PREV=$(cat "$CACHE" 2>/dev/null)
        if [ -x /usr/data/fiio/scripts/airplay-detect-dac.sh ]; then
            DETECT=$(/usr/data/fiio/scripts/airplay-detect-dac.sh 2>/dev/null)
            [ -n "$DETECT" ] && log_msg "AirPlay: $DETECT"
        fi
        NOW=$(cat "$CACHE" 2>/dev/null)
        if [ -n "$PREV" ] && [ -n "$NOW" ] && [ "$PREV" != "$NOW" ] && pidof shairport-sync >/dev/null 2>&1; then
            log_msg "AirPlay: DAC changed ($PREV -> $NOW) — restarting receiver"
            killall shairport-sync 2>/dev/null
            killall avahi-publish-service 2>/dev/null
            sleep 1
        fi
        if ! pidof shairport-sync >/dev/null 2>&1 || ! ps 2>/dev/null | grep -v grep | grep -q "_raop._tcp"; then
            # Orphaned avahi-publish-service children outlive their dead parent
            # and keep advertising ghost ports — flush them before restart.
            # Also handles mq_ui running "killall -9 avahi-publish-service" on
            # mode switch, which otherwise kills _raop._tcp while shairport-sync
            # stays alive and leaves macOS showing a duplicate ghost picker entry.
            killall shairport-sync 2>/dev/null || true
            killall avahi-publish-service 2>/dev/null || true
            sleep 0.2
            # alsa_min.conf: the vendor alsa.conf path is retired (3.3.9-era);
            # the minimal conf defines pcm.!default + pcm.plughw (needed: the
            # "plughw:C,D" name is a conf definition, NOT a builtin) with the
            # integer-safe linear rate converter.
            ALSA_CONFIG_PATH=/usr/data/etc/alsa_min.conf setsid /usr/data/bin/shairport-sync >/tmp/aps.log 2>&1 </dev/null &
            sleep 0.3
            log_msg "Self-heal: shairport-sync 4.3.4 (AirPlay 2 receiver) started"
        fi
        # External _airplay._tcp advertisement (macOS AirPlay 2 pickers browse
        # this service). TXT mirrors what shairport-sync 4.3.4 prints at -v:
        # features 0x405fca00,0x1c340. The deviceid TXT is derived from THIS
        # unit's eth1 MAC (fallback wlan0) — never hardcode one unit's MAC:
        # the firmware must stay portable across SR11 devices (2026-11-15
        # share-readiness audit).
        AP_MAC=$(cat /sys/class/net/eth1/address 2>/dev/null \
                 || cat /sys/class/net/wlan0/address 2>/dev/null \
                 || echo "00:00:00:00:00:00")
        # Apple AirPlay / macOS Sequoia requires colon-separated uppercase MAC
        # (XX:XX:XX:XX:XX:XX) in _airplay._tcp deviceid= TXT to merge cleanly
        # with shairport-sync's 12-hex-no-colon _raop._tcp instance name into
        # ONE single Sound Picker entry. Stripping colons broke merging on macOS.
        AP_MAC=$(echo "$AP_MAC" | tr 'a-f' 'A-F')
        if pidof shairport-sync >/dev/null 2>&1 \
           && ps 2>/dev/null | grep -v grep | grep -q "_raop._tcp" \
           && ! ps 2>/dev/null | grep -v grep | grep -q "_airplay._tcp"; then
            # Z5: publish the DISTINCT receiver name (never the vendor name
            # "FIIO SR11") so the _airplay._tcp and _raop._tcp records merge
            # into one picker entry.
            setsid avahi-publish-service "FIIO SR11 AirPlay" _airplay._tcp 5050 \
                deviceid=$AP_MAC \
                features=0x405fca00,0x1c340 \
                model=ShairportSync srcvers=366.0 flags=0x4 vv=2 \
                >/dev/null 2>&1 </dev/null &
            log_msg "Self-heal: _airplay._tcp advertisement (AirPlay 2 picker) started (deviceid=$AP_MAC)"
        fi
        # An avahi-daemon restart silently drops every published service, so a
        # living receiver can still be invisible (observed 2026-11-11: avahi
        # pid newer than shairport's). If the mDNS daemon is younger than the
        # receiver, recycle the receiver so it re-announces.
        SP=$(pidof shairport-sync 2>/dev/null | awk '{print $1}')
        AV=$(pidof avahi-daemon 2>/dev/null | awk '{print $1}')
        if [ -n "$SP" ] && [ -n "$AV" ]; then
            SP_T=$(awk '{print $22}' /proc/$SP/stat 2>/dev/null)
            AV_T=$(awk '{print $22}' /proc/$AV/stat 2>/dev/null)
            if [ -n "$SP_T" ] && [ -n "$AV_T" ] && [ "$AV_T" -gt "$SP_T" ] 2>/dev/null; then
                killall shairport-sync 2>/dev/null
                killall avahi-publish-service 2>/dev/null
                sleep 1
                ALSA_CONFIG_PATH=/usr/data/etc/alsa_min.conf setsid /usr/data/bin/shairport-sync >/tmp/aps.log 2>&1 </dev/null &
                log_msg "Self-heal: shairport-sync re-registered (avahi restarted after it)"
            fi
        fi
    fi


    # Ethernet DHCP self-heal: mq_ui/mq_player invoke ifconfig eth1 down + killall udhcpc
    ensure_eth_dhcp

    # Self-heal the custom LCD daemon so the NAA/SETUP badges never disappear
    if [ -x /usr/data/bin/zs_displayd ] && ! pidof zs_displayd >/dev/null 2>&1; then
        log_msg "zs_displayd not running — restarting custom LCD daemon"
        /usr/data/bin/zs_displayd >/dev/null 2>&1 &
    fi

    # USB library auto-hook: the device has no udev, so a drive mounted by the
    # stock hotplug (/tmp/udisk*) or by us (/media/MUSIK) never triggers the
    # indexer. Fire the mount script once per device per boot — it owns UUID
    # dedup, DB placement on the drive, and flock-guarded reindexing.
    # Detection order: already-mounted (hotplug ran) OR raw block device
    # plugged before boot (no hotplug event fires for it on this firmware).
    USB_HOOK_DEV=$(grep -m 1 -E ' /media/MUSIK | /tmp/udisk[01] ' /proc/mounts 2>/dev/null | awk '{print $1}')
    if [ -z "$USB_HOOK_DEV" ]; then
        for RAW in /dev/sda1 /dev/sdb1 /dev/sda /dev/sdb; do
            if [ -b "$RAW" ]; then USB_HOOK_DEV="$RAW"; break; fi
        done
    fi
    if [ -n "$USB_HOOK_DEV" ]; then
        USB_HOOK_KEY="$SHM_DIR/fiio_usb_hooked_$(basename "$USB_HOOK_DEV")"
        DO_USB_HOOK=0
        NOW_EPOCH=$(date +%s 2>/dev/null || echo 0)
        if [ ! -f "$USB_HOOK_KEY" ]; then
            DO_USB_HOOK=1
        elif ! grep -qs ' /media/MUSIK ' /proc/mounts 2>/dev/null; then
            # Retry mount if drive wasn't ready at boot (up to 4 retries, 15s apart)
            if ! pgrep -f 'fiio-usb-mount.sh' >/dev/null 2>&1; then
                PREV_INFO=$(cat "$USB_HOOK_KEY" 2>/dev/null || echo "0 0")
                PREV_TS=${PREV_INFO%% *}
                PREV_TRY=${PREV_INFO##* }
                [ "$PREV_TS" = "$PREV_TRY" ] && PREV_TRY=0
                ELAPSED=$(( ${NOW_EPOCH:-0} - ${PREV_TS:-0} ))
                if [ "$ELAPSED" -ge 15 ] && [ "${PREV_TRY:-0}" -lt 4 ]; then
                    DO_USB_HOOK=1
                fi
            fi
        fi
        if [ "$DO_USB_HOOK" -eq 1 ]; then
            NEXT_TRY=0
            if [ -f "$USB_HOOK_KEY" ]; then
                PREV_INFO=$(cat "$USB_HOOK_KEY" 2>/dev/null || echo "0 0")
                PREV_TRY=${PREV_INFO##* }
                [ -z "$PREV_TRY" ] || [ "$PREV_TRY" = "${PREV_INFO%% *}" ] && PREV_TRY=0
                NEXT_TRY=$((PREV_TRY + 1))
            fi
            echo "${NOW_EPOCH:-0} $NEXT_TRY" > "$USB_HOOK_KEY" 2>/dev/null || true
            USB_HOOK_BIN=""
            for ub in /usr/data/fiio/scripts/fiio-usb-mount.sh /usr/local/bin/fiio-usb-mount.sh; do
                [ -x "$ub" ] && USB_HOOK_BIN="$ub" && break
            done
            if [ -n "$USB_HOOK_BIN" ]; then
                log_msg "USB auto-hook: starting library mount/index for $USB_HOOK_DEV (attempt $((NEXT_TRY + 1)))"
                "$USB_HOOK_BIN" add "$(basename "$USB_HOOK_DEV")" >/dev/null 2>&1 &
            fi
        fi
    else
        rm -f "$SHM_DIR"/fiio_usb_hooked_* 2>/dev/null || true
    fi

    HOTSPOT_AUTO=$(get_config_hotspot_auto)
    if [ "$HOTSPOT_AUTO" != "true" ]; then
        return 0
    fi

    # WiFi radio policy (2026-11-15): with ethernet_standby and a live
    # Ethernet link, system-tune holds wlan0 down (EMI hygiene) — station
    # maintenance and rescue logic here would fight it every cycle.
    if [ "$(get_wifi_radio_policy)" = "ethernet_standby" ] && is_eth_active; then
        return 0
    fi

    # Maintain background Wi-Fi station connectivity if saved network exists
    ensure_wifi_station

    # 1. If Ethernet is active, shut down hotspot for RF suppression
    if is_eth_active; then
        echo 0 > "$FAIL_COUNT_FILE" 2>/dev/null || true
        if is_hotspot_active || has_hotspot_addrs; then
            log_msg "Ethernet connection detected. Automatically stopping rescue hotspot for audio purity."
            hotspot_stop >/dev/null 2>&1 || true
        fi
        return 0
    fi

    # 2. If Wi-Fi Station is active, shut down hotspot for RF suppression
    if is_wifi_active; then
        echo 0 > "$FAIL_COUNT_FILE" 2>/dev/null || true
        if is_hotspot_active || has_hotspot_addrs; then
            log_msg "Wi-Fi client connection active. Automatically stopping rescue hotspot for audio purity."
            hotspot_stop >/dev/null 2>&1 || true
        fi
        return 0
    fi

    # 3. Neither Ethernet nor Wi-Fi client is active
    mkdir -p "$(dirname "$FAIL_COUNT_FILE")" 2>/dev/null || true
    CURR_FAIL=$(cat "$FAIL_COUNT_FILE" 2>/dev/null || echo 0)
    CURR_FAIL=$((CURR_FAIL + 1))
    echo "$CURR_FAIL" > "$FAIL_COUNT_FILE" 2>/dev/null || true

    # Each cycle runs every 5 seconds. 4 cycles = 20 seconds.
    if [ "$CURR_FAIL" -ge 4 ]; then
        # The device must REMEMBER its Wi-Fi: retry the saved network first
        # (wifi_connect itself falls back to the rescue hotspot on failure).
        # Throttled to one attempt per 2 minutes; skipped while one runs.
        if [ -s "$WPA_PERSIST_CONF" ] && grep -q "ssid=" "$WPA_PERSIST_CONF" 2>/dev/null; then
            NOW_TS=$(date +%s)
            LAST_RETRY=0
            [ -s "$SHM_DIR/fiio_wifi_retry_ts" ] && LAST_RETRY=$(cat "$SHM_DIR/fiio_wifi_retry_ts" 2>/dev/null)
            case "$LAST_RETRY" in ''|*[!0-9]*) LAST_RETRY=0 ;; esac
            if [ $((NOW_TS - LAST_RETRY)) -ge 120 ] && \
               ! /bin/busybox-mod pgrep -f "watchdog.sh connect" >/dev/null 2>&1; then
                echo "$NOW_TS" > "$SHM_DIR/fiio_wifi_retry_ts" 2>/dev/null || true
                SAVED_SSID=$(sed -n 's/^[[:space:]]*ssid="\([^"]*\)".*/\1/p' "$WPA_PERSIST_CONF" | head -n1 | sed 's/\\\\/\\/g')
                SAVED_PASS=$(sed -n 's/^[[:space:]]*psk="\([^"]*\)".*/\1/p' "$WPA_PERSIST_CONF" | head -n1 | sed 's/\\\\/\\/g')
                if [ -n "$SAVED_SSID" ]; then
                    log_msg "No network 20s — retrying saved Wi-Fi '$SAVED_SSID'"
                    nohup sh "$0" connect "$SAVED_SSID" "$SAVED_PASS" >/dev/null 2>&1 &
                fi
            fi
        elif ! is_hotspot_active; then
            log_msg "No network connectivity detected for 20 seconds. Launching rescue hotspot $HOTSPOT_SSID ($HOTSPOT_IP)."
            hotspot_start >/dev/null 2>&1 || true
        fi
    fi
}

# === KNOB MODE SYNC BEGIN ===
# Two-way parallel mode sync: mq_ui (hardware rotary knob / IR remote) writes
# SYSCONFIG.WORK_MODE directly to SQLite without touching /dev/shm/.mode_apply_gen.
# Whenever .mode_apply_gen did NOT advance (not a Web UI api.cgi switch) and
# DB WORK_MODE changed, reconcile audio_mode + custom engines (naa-sr11d /
# squeezelite / stale stream status) to match the hardware selection.
sync_knob_mode() {
    _km_db="${KNOB_SYNC_DB:-/usr/data/fiio/db/sysconfig.db}"
    [ -f "$_km_db" ] || return 0

    _km_shm="${SHM_DIR:-/dev/shm}"
    [ -d "$_km_shm" ] || _km_shm="/tmp"
    _km_busy="${KNOB_MODE_BUSY_FILE:-$_km_shm/.mode_apply_busy}"
    if [ -f "$_km_busy" ]; then
        _km_now=$(date +%s 2>/dev/null || echo 0)
        _km_mt=$(stat -c %Y "$_km_busy" 2>/dev/null || stat -f %m "$_km_busy" 2>/dev/null || echo 0)
        case "$_km_now" in ''|*[!0-9]*) _km_now=0 ;; esac
        case "$_km_mt" in ''|*[!0-9]*) _km_mt=0 ;; esac
        if [ "$_km_now" -gt 0 ] && [ "$_km_mt" -gt 0 ] && [ $((_km_now - _km_mt)) -lt 25 ]; then
            return 0
        fi
        rm -f "$_km_busy" 2>/dev/null || true
    fi

    _km_sql=""
    for _sb in ${KNOB_SQLITE_BIN:-} /usr/data/bin/sqlite3 /usr/bin/sqlite3 sqlite3; do
        [ -n "$_sb" ] && command -v "$_sb" >/dev/null 2>&1 && _km_sql="$_sb" && break
    done
    [ -n "$_km_sql" ] || return 0

    _km_db_wm=$("$_km_sql" "$_km_db" 'SELECT WORK_MODE FROM SYSCONFIG WHERE ID=1;' 2>/dev/null | tr -d '\r\n ')
    case "$_km_db_wm" in
        ''|*[!0-9]*) return 0 ;;
    esac

    _km_am_file="${KNOB_AUDIO_MODE_FILE:-}"
    if [ -z "$_km_am_file" ]; then
        _km_am_file="/usr/data/fiio/audio_mode"
        [ ! -d "/usr/data/fiio" ] && _km_am_file="/tmp/audio_mode"
    fi
    _km_last_am_file="${KNOB_LAST_AUDIO_MODE_FILE:-/usr/data/fiio/last_audio_mode}"
    _km_gen_file="${KNOB_MODE_GEN_FILE:-$_km_shm/.mode_apply_gen}"
    _km_last_db_file="${KNOB_LAST_DB_WM_FILE:-$_km_shm/.watchdog_last_db_wm}"
    _km_last_gen_file="${KNOB_LAST_GEN_FILE:-$_km_shm/.watchdog_last_mode_gen}"
    _km_stream_file="${KNOB_STREAM_FILE:-$_km_shm/fiio_active_stream.json}"

    _km_naa="${KNOB_NAA_BACKEND:-}"
    if [ -z "$_km_naa" ]; then
        for _b in /usr/local/bin/fiio-naa-backend.sh /usr/data/fiio/scripts/fiio-naa-backend.sh; do
            [ -x "$_b" ] && _km_naa="$_b" && break
        done
    fi
    _km_sq="${KNOB_SQ_BACKEND:-}"
    if [ -z "$_km_sq" ]; then
        for _b in /usr/local/bin/fiio-squeezelite-backend.sh /usr/data/fiio/scripts/fiio-squeezelite-backend.sh; do
            [ -x "$_b" ] && _km_sq="$_b" && break
        done
    fi

    _km_gen_now=$(cat "$_km_gen_file" 2>/dev/null | tr -d '\r\n ')
    _km_last_gen=$(cat "$_km_last_gen_file" 2>/dev/null | tr -d '\r\n ')
    _km_last_db=$(cat "$_km_last_db_file" 2>/dev/null | tr -d '\r\n ')
    _km_cur_am=$(cat "$_km_am_file" 2>/dev/null | tr -d '\r\n ')

    _km_target=""
    case "$_km_db_wm" in
        11) _km_target="naa" ;;
        8)
            "$_km_sql" "$_km_db" "UPDATE SYSCONFIG SET WORK_MODE = 11 WHERE ID = 1;" 2>/dev/null || true
            _km_db_wm="11"
            _km_target="naa"
            ;;
        9)
            "$_km_sql" "$_km_db" "UPDATE SYSCONFIG SET WORK_MODE = 11 WHERE ID = 1;" 2>/dev/null || true
            _km_db_wm="11"
            _km_target="squeezelite"
            ;;
        6)  _km_target="roon" ;;
        5)  _km_target="airplay" ;;
        4)  _km_target="dlna" ;;
        2)  _km_target="bt" ;;
        1)  _km_target="local" ;;
        *)  return 0 ;;
    esac

    _km_ap_active=0
    if netstat -tn 2>/dev/null | grep -q ":5050[[:space:]].*ESTABLISHED"; then
        _km_ap_active=1
    fi

    # Web UI api.cgi advanced .mode_apply_gen -> update baselines and defer to it.
    if [ -n "$_km_gen_now" ] && [ "$_km_gen_now" != "$_km_last_gen" ]; then
        printf '%s' "$_km_gen_now" > "$_km_last_gen_file" 2>/dev/null || true
        printf '%s' "$_km_db_wm" > "$_km_last_db_file" 2>/dev/null || true
        return 0
    fi

    _km_should_apply=0
    _km_db_changed=0
    if [ -z "$_km_last_db" ]; then
        # Baseline initialization (cold start / deploy): only reconcile obvious
        # drift without touching Web-UI AirPlay remap (DB_WM=1 + audio_mode=airplay).
        printf '%s' "$_km_gen_now" > "$_km_last_gen_file" 2>/dev/null || true
        printf '%s' "$_km_db_wm" > "$_km_last_db_file" 2>/dev/null || true
        if [ "$_km_target" = "naa" ] && [ "$_km_cur_am" != "squeezelite" ]; then
            if [ "$_km_cur_am" != "naa" ] || ! pidof naa-sr11d >/dev/null 2>&1; then
                _km_should_apply=1
            fi
        elif [ "$_km_target" != "naa" ] && pidof naa-sr11d >/dev/null 2>&1; then
            _km_should_apply=1
        fi
    elif [ "$_km_db_wm" != "$_km_last_db" ]; then
        # DB WORK_MODE changed without .mode_apply_gen moving -> hardware knob / mq_ui / arbiter
        _km_db_changed=1
        _km_should_apply=1
    else
        # Drift guard on steady DB_WM
        if [ "$_km_target" = "naa" ] && [ "$_km_cur_am" = "squeezelite" ]; then
            if ! pidof squeezelite >/dev/null 2>&1 && [ -n "$_km_sq" ]; then
                log_msg "Drift guard: restarting squeezelite daemon (audio_mode=squeezelite)"
                "$_km_sq" start >/dev/null 2>&1 || true
            fi
        elif [ "$_km_target" = "naa" ] && [ "$_km_cur_am" = "naa" ] && ! pidof naa-sr11d >/dev/null 2>&1; then
            _km_should_apply=1
        elif [ "$_km_target" != "naa" ] && pidof naa-sr11d >/dev/null 2>&1; then
            if ! netstat -tn 2>/dev/null | grep -q ":43210[[:space:]].*ESTABLISHED"; then
                _km_should_apply=1
            fi
        fi
    fi

    [ "$_km_should_apply" = "1" ] || return 0

    if [ "$_km_target" = "naa" ]; then
        [ "$_km_ap_active" -eq 1 ] && return 0
        [ "$_km_db_changed" -eq 1 ] && printf '%s' "$_km_db_wm" > "$_km_last_db_file" 2>/dev/null || true
        if [ -n "$_km_sq" ] && pidof squeezelite >/dev/null 2>&1; then
            "$_km_sq" stop >/dev/null 2>&1 || true
        fi
        mkdir -p "$(dirname "$_km_am_file")" 2>/dev/null || true
        echo "naa" > "$_km_am_file" 2>/dev/null || true
        [ -d "$(dirname "$_km_last_am_file")" ] && echo "naa" > "$_km_last_am_file" 2>/dev/null || true
        if [ -n "$_km_naa" ] && ! pidof naa-sr11d >/dev/null 2>&1; then
            log_msg "Knob/DB mode sync (WORK_MODE=$_km_db_wm): starting HQPlayer NAA engine"
            "$_km_naa" start >/dev/null 2>&1 || true
        fi
    else
        [ "$_km_db_changed" -eq 1 ] && printf '%s' "$_km_db_wm" > "$_km_last_db_file" 2>/dev/null || true
        if [ -n "$_km_naa" ] && pidof naa-sr11d >/dev/null 2>&1; then
            log_msg "Knob/DB mode sync (WORK_MODE=$_km_db_wm -> $_km_target): stopping NAA engine"
            "$_km_naa" stop >/dev/null 2>&1 || true
            _km_w=0
            while [ "$_km_w" -lt 20 ] && pidof naa-sr11d >/dev/null 2>&1; do
                sleep 0.1
                _km_w=$((_km_w + 1))
            done
        fi
        if [ "$_km_target" != "squeezelite" ] && [ -n "$_km_sq" ] && pidof squeezelite >/dev/null 2>&1; then
            "$_km_sq" stop >/dev/null 2>&1 || true
        elif [ "$_km_target" = "squeezelite" ] && [ -n "$_km_sq" ] && ! pidof squeezelite >/dev/null 2>&1; then
            "$_km_sq" start >/dev/null 2>&1 || true
        fi
        if [ "$_km_target" != "local" ]; then
            for _lp in /usr/local/bin/fiio-local-player.sh /usr/data/fiio/scripts/fiio-local-player.sh; do
                [ -x "$_lp" ] && { "$_lp" stop >/dev/null 2>&1 || true; break; }
            done
        fi
        if [ "$_km_target" != "airplay" ] && [ "$_km_ap_active" -eq 0 ]; then
            if [ -f "$_km_stream_file" ]; then
                echo '{"active": false}' > "$_km_stream_file" 2>/dev/null || true
                rm -f "$_km_stream_file" 2>/dev/null || true
            fi
            [ -e /tmp/fiio_active_stream.json ] && rm -f /tmp/fiio_active_stream.json 2>/dev/null || true
        fi
        mkdir -p "$(dirname "$_km_am_file")" 2>/dev/null || true
        echo "$_km_target" > "$_km_am_file" 2>/dev/null || true
        [ -d "$(dirname "$_km_last_am_file")" ] && echo "$_km_target" > "$_km_last_am_file" 2>/dev/null || true
        log_msg "Knob/DB mode sync: audio_mode -> $_km_target (WORK_MODE=$_km_db_wm)"
    fi
}
# === KNOB MODE SYNC END ===

# === NAA SELF-HEAL BEGIN ===
# Incident 2026-11-15: after a client disconnects mid-handshake, naa-sr11d
# stays up but its discovery thread stops answering — HQPlayer then can never
# see the device again until the backend is restarted by hand. Guard:
#   fires ONLY when owner mode = naa, the daemon process exists, and HQPlayer
#   has NO open session on 43210 (never disturbs a playing stream).
#   Deafness = a localhost UDP discovery probe produces NO naa.log growth
#   (the daemon logs every query it receives).
# All knobs are env-overridable for the test harness (mocks).
NAA_SELFHEAL_EVERY="${NAA_SELFHEAL_EVERY:-12}"   # cycles (5s each) => ~60s
naa_selfheal_check() {
    _sh_state="${NAA_SELFHEAL_STATE:-/dev/shm/fiio/.naa_selfheal_last}"
    _sh_log="${NAA_LOG_FILE:-/usr/data/fiio/log/naa.log}"
    _sh_nc="${NAA_NC:-/bin/busybox-mod nc -u -w 1}"

    mkdir -p "$(dirname "$_sh_state")" 2>/dev/null || true

    # cheap cadence gate first
    _sh_cycle=$(( $(cat "$_sh_state" 2>/dev/null || echo 0) + 1 ))
    echo "$_sh_cycle" > "$_sh_state" 2>/dev/null || true
    [ "$NAA_SELFHEAL_EVERY" -gt 1 ] 2>/dev/null && [ $(( (_sh_cycle - 1) % NAA_SELFHEAL_EVERY )) -ne 0 ] && return 0

    # owner mode must be naa
    _sh_mode=""
    for _sh_af in /usr/data/fiio/audio_mode /tmp/audio_mode; do
        if [ -f "$_sh_af" ]; then
            _sh_mode=$(cat "$_sh_af" 2>/dev/null | tr -d '\r\n')
            [ -n "$_sh_mode" ] && break
        fi
    done
    [ "$_sh_mode" = "naa" ] || return 0

    # daemon must be running (dead daemon is handled by the autostart path)
    pidof naa-sr11d >/dev/null 2>&1 || return 0

    # NEVER touch a stream HQPlayer has open
    if netstat -tn 2>/dev/null | grep -q "43210.*ESTABLISHED"; then
        return 0
    fi
    # NEVER touch the receiver while an AirPlay session streams on port 5050
    # (owner switched output at the macOS level — audio_mode may lag)
    if netstat -tn 2>/dev/null | grep -q ":5050.*ESTABLISHED"; then
        return 0
    fi

    # Multicast membership check (2026-11-17 audit): the golden daemon joins
    # the NAA groups ONCE at startup - if it started before DHCP had an
    # address the join failed silently and the daemon stays deaf to
    # HQPlayer's multicast discovery while still answering unicast probes.
    # Groups in /proc/net/igmp are LITTLE-ENDIAN hex: 224.0.0.199 = C70000E0.
    _sh_igmp="${NAA_IGMP_FILE:-/proc/net/igmp}"
    if [ -f "$_sh_igmp" ] && ! grep -q "C70000E0" "$_sh_igmp" 2>/dev/null; then
        log_msg "NAA self-heal: multicast membership missing - restarting NAA backend"
        if [ -x /usr/data/fiio/scripts/fiio-naa-backend.sh ]; then
            /usr/data/fiio/scripts/fiio-naa-backend.sh restart >/dev/null 2>&1 || true
        elif [ -x /usr/local/bin/fiio-naa-backend.sh ]; then
            /usr/local/bin/fiio-naa-backend.sh restart >/dev/null 2>&1 || true
        fi
        return 0
    fi
    [ -f "$_sh_log" ] || return 0
    _sh_before=$(wc -c < "$_sh_log" 2>/dev/null)

    printf '<networkaudio><discover version="ZenStream selfheal">network audio</discover></networkaudio>' \
        | $_sh_nc 127.0.0.1 43210 >/dev/null 2>&1

    sleep 2

    _sh_after=$(wc -c < "$_sh_log" 2>/dev/null)
    if [ -z "$_sh_after" ] || [ "$_sh_after" = "$_sh_before" ]; then
        log_msg "NAA self-heal: discovery deaf (no probe reply) — restarting NAA backend"
        if [ -x /usr/data/fiio/scripts/fiio-naa-backend.sh ]; then
            /usr/data/fiio/scripts/fiio-naa-backend.sh restart >/dev/null 2>&1 || true
        elif [ -x /usr/local/bin/fiio-naa-backend.sh ]; then
            /usr/local/bin/fiio-naa-backend.sh restart >/dev/null 2>&1 || true
        fi
        return 0
    fi

    # registry freshness guard: keep the DAC hot-swap scanner alive
    if ! pgrep -f "fiio-dac-detect.sh daemon" >/dev/null 2>&1; then
        if [ -x /usr/data/fiio/scripts/fiio-dac-detect.sh ]; then
            log_msg "NAA self-heal: dac-detect daemon missing — starting it"
            /usr/data/fiio/scripts/fiio-dac-detect.sh daemon >/dev/null 2>&1 &
        elif [ -x /usr/local/bin/fiio-dac-detect.sh ]; then
            /usr/local/bin/fiio-dac-detect.sh daemon >/dev/null 2>&1 &
        fi
    fi
    return 0
}
# === NAA SELF-HEAL END ===

LAST_OPTIMIZED_PLAYER_PID=""

optimize_audio_priority() {
    PID_PLAYER=$(pidof mq_player 2>/dev/null | awk '{print $1}')
    if [ -n "$PID_PLAYER" ] && [ "$PID_PLAYER" != "$LAST_OPTIMIZED_PLAYER_PID" ]; then
        # Resolve taskset with fallback to /bin/busybox-mod
        TASKSET_BIN="taskset"
        if ! command -v taskset >/dev/null 2>&1 && [ -x /bin/busybox-mod ]; then
            TASKSET_BIN="/bin/busybox-mod taskset"
        fi

        if command -v chrt >/dev/null 2>&1; then
            chrt -r -p 50 "$PID_PLAYER" 2>/dev/null || true
            renice -n -20 -p "$PID_PLAYER" 2>/dev/null || true
        fi
        if command -v ionice >/dev/null 2>&1; then
            ionice -c 2 -n 0 -p "$PID_PLAYER" 2>/dev/null || true
        elif [ -x /bin/busybox-mod ]; then
            /bin/busybox-mod ionice -c 2 -n 0 -p "$PID_PLAYER" 2>/dev/null || true
        fi

        # Pin to the audio core named by the platform profile
        # (FiiO SR11 / Ingenic X2000: core 1 = mask 2, as before).
        AUDIO_CORE="${AUDIO_AFFINITY_CORE:-1}"
        AUDIO_MASK=$((1 << AUDIO_CORE))
        CORE_ONLINE="0"
        if [ -f "/sys/devices/system/cpu/cpu${AUDIO_CORE}/online" ]; then
            CORE_ONLINE=$(cat "/sys/devices/system/cpu/cpu${AUDIO_CORE}/online" 2>/dev/null || echo 0)
        fi
        if [ "$CORE_ONLINE" = "1" ] || [ ! -f "/sys/devices/system/cpu/cpu${AUDIO_CORE}/online" ]; then
            $TASKSET_BIN -p "$AUDIO_MASK" "$PID_PLAYER" 2>/dev/null || true
            for tid_dir in /proc/"$PID_PLAYER"/task/*; do
                [ -d "$tid_dir" ] && $TASKSET_BIN -p "$AUDIO_MASK" "${tid_dir##*/}" 2>/dev/null || true
            done
        fi
        LAST_OPTIMIZED_PLAYER_PID="$PID_PLAYER"
    elif [ -z "$PID_PLAYER" ]; then
        LAST_OPTIMIZED_PLAYER_PID=""
    fi
}

init_zenstream_system() {
    log_msg "Initializing ZenStream system overlays and audiophile tuning..."

    # 0. One-Time Runtime Legacy Migration (FPT -> FiiO Namespace)
    MIG_SCRIPT=""
    if [ -x /usr/local/bin/fiio-migrate-legacy.sh ]; then
        MIG_SCRIPT="/usr/local/bin/fiio-migrate-legacy.sh"
    elif [ -x /usr/data/fiio/scripts/fiio-migrate-legacy.sh ]; then
        MIG_SCRIPT="/usr/data/fiio/scripts/fiio-migrate-legacy.sh"
    fi
    if [ -n "$MIG_SCRIPT" ]; then
        if ! "$MIG_SCRIPT"; then
            log_msg "[WARN] Legacy migration failed (MIGRATION_FAILED). Retrying next boot."
            echo "MIGRATION_FAILED" > /tmp/fiio_migration_status 2>/dev/null || true
        else
            rm -f /tmp/fiio_migration_status 2>/dev/null || true
        fi
    fi

    # 0b. /media lives on the read-only squashfs root — overlay it with tmpfs
    # so fiio-usb-mount.sh can create /media/MUSIK for USB library mounts.
    mkdir -p /media 2>/dev/null || true
    if ! grep -qs ' /media ' /proc/mounts 2>/dev/null; then
        mount -t tmpfs -o size=64k,noatime tmpfs /media 2>/dev/null || true
    fi

    # 1. Overlay Web Management Suite if present in /usr/data/fiio/www_patch
    if [ -f "/usr/data/fiio/www_patch/cgi-bin/api.cgi" ]; then
        mkdir -p /www/cgi-bin 2>/dev/null
        [ ! -e /www/cgi-bin/api.cgi ] && touch /www/cgi-bin/api.cgi 2>/dev/null && chmod 755 /www/cgi-bin/api.cgi 2>/dev/null
        if ! grep -F -qs "/usr/data/fiio/www_patch/cgi-bin/api.cgi" /proc/mounts 2>/dev/null; then
            umount /www/cgi-bin/api.cgi 2>/dev/null || true
            mount -o bind /usr/data/fiio/www_patch/cgi-bin/api.cgi /www/cgi-bin/api.cgi 2>/dev/null || true
        elif ! cmp -s "/usr/data/fiio/www_patch/cgi-bin/api.cgi" "/www/cgi-bin/api.cgi" 2>/dev/null; then
            # 2026-11-15: a live-deploy via mv (new inode) leaves the old
            # bind-mount pointing at the stale inode — remount on content
            # mismatch or the update never reaches /www (verified live).
            umount /www/cgi-bin/api.cgi 2>/dev/null || true
            mount -o bind /usr/data/fiio/www_patch/cgi-bin/api.cgi /www/cgi-bin/api.cgi 2>/dev/null || true
        fi
    fi
    if [ -f "/usr/data/fiio/www_patch/index.html" ]; then
        mkdir -p /www 2>/dev/null
        [ ! -e /www/index.html ] && touch /www/index.html 2>/dev/null && chmod 644 /www/index.html 2>/dev/null
        if ! grep -F -qs "/usr/data/fiio/www_patch/index.html" /proc/mounts 2>/dev/null; then
            umount /www/index.html 2>/dev/null || true
            mount -o bind /usr/data/fiio/www_patch/index.html /www/index.html 2>/dev/null || true
        elif ! cmp -s "/usr/data/fiio/www_patch/index.html" "/www/index.html" 2>/dev/null; then
            umount /www/index.html 2>/dev/null || true
            mount -o bind /usr/data/fiio/www_patch/index.html /www/index.html 2>/dev/null || true
        fi
    fi

    # 1b. Persistent mDNS Hostname (sr11.local) & Avahi Broadcast
    mkdir -p /usr/data/fiio/etc 2>/dev/null || true
    if [ ! -f "/usr/data/fiio/etc/hostname" ]; then
        echo "sr11" > /usr/data/fiio/etc/hostname 2>/dev/null || true
    fi
    if [ -f "/usr/data/fiio/etc/hostname" ]; then
        if ! grep -F -qs "/usr/data/fiio/etc/hostname" /proc/mounts 2>/dev/null; then
            mount -o bind /usr/data/fiio/etc/hostname /etc/hostname 2>/dev/null || true
        fi
    fi
    if [ ! -f "/usr/data/fiio/etc/avahi-daemon.conf" ] && [ -f "/etc/avahi/avahi-daemon.conf" ]; then
        sed 's/#host-name=foo/host-name=sr11/' /etc/avahi/avahi-daemon.conf > /usr/data/fiio/etc/avahi-daemon.conf 2>/dev/null || true
    fi
    if [ -f "/usr/data/fiio/etc/avahi-daemon.conf" ]; then
        if ! grep -F -qs "/usr/data/fiio/etc/avahi-daemon.conf" /proc/mounts 2>/dev/null; then
            mount -o bind /usr/data/fiio/etc/avahi-daemon.conf /etc/avahi/avahi-daemon.conf 2>/dev/null || true
        fi
    fi

    # Set runtime hostname & restart Avahi to force re-reading [sr11.local]
    hostname sr11 2>/dev/null || true
    if [ -x /etc/init.d/S50avahi-daemon ]; then
        /etc/init.d/S50avahi-daemon stop 2>/dev/null || true
        /etc/init.d/S50avahi-daemon start 2>/dev/null || true
    elif command -v avahi-daemon >/dev/null 2>&1 || pidof avahi-daemon >/dev/null 2>&1; then
        killall avahi-daemon 2>/dev/null || true
        /usr/sbin/avahi-daemon -D 2>/dev/null || true
    fi

    # 2. Overlay ALL runtime scripts present in /usr/data/fiio/scripts
    mkdir -p /usr/local/bin 2>/dev/null
    for _src_script in /usr/data/fiio/scripts/*; do
        [ -f "$_src_script" ] || continue
        script=$(basename "$_src_script")
        case "$script" in
            ._*) continue ;;
        esac
        [ ! -e "/usr/local/bin/$script" ] && touch "/usr/local/bin/$script" 2>/dev/null && chmod 755 "/usr/local/bin/$script" 2>/dev/null
        [ -e "/usr/local/bin/$script" ] || continue
        if grep -q " /usr/local/bin/$script " /proc/mounts 2>/dev/null; then
            if ! cmp -s "$_src_script" "/usr/local/bin/$script" 2>/dev/null; then
                umount -l "/usr/local/bin/$script" 2>/dev/null || true
                mount -o bind "$_src_script" "/usr/local/bin/$script" 2>/dev/null || true
            fi
        else
            umount -l "/usr/local/bin/$script" 2>/dev/null || true
            mount -o bind "$_src_script" "/usr/local/bin/$script" 2>/dev/null || true
        fi
    done

    # 3. Audiophile Network & Kernel Buffer Tuning (Single Source of Truth)
    if [ -x /usr/local/bin/fiio-system-tune.sh ]; then
        /usr/local/bin/fiio-system-tune.sh 2>/dev/null || true
    elif [ -x /usr/data/fiio/scripts/fiio-system-tune.sh ]; then
        /usr/data/fiio/scripts/fiio-system-tune.sh 2>/dev/null || true
    else
        echo 8388608 > /proc/sys/net/core/rmem_max 2>/dev/null || true
        echo 8388608 > /proc/sys/net/core/wmem_max 2>/dev/null || true
        echo 262144 > /proc/sys/net/core/rmem_default 2>/dev/null || true
        echo 262144 > /proc/sys/net/core/wmem_default 2>/dev/null || true
        echo 60 > /proc/sys/vm/swappiness 2>/dev/null || true
        for q in /sys/block/sd*/queue/read_ahead_kb; do
            [ -f "$q" ] && echo 512 > "$q" 2>/dev/null || true
        done
        if command -v wl >/dev/null 2>&1; then
            wl -i wlan0 PM 0 2>/dev/null || true
        fi
    fi

    # 4. Real-Time Audio Engine Priority Optimization
    optimize_audio_priority 2>/dev/null || true

    # 5. Flash Memory Isolation & Zero-Jitter Log Tmpfs (ZLog Protection)
    mkdir -p /usr/data/fiio/log 2>/dev/null
    if ! grep -F -qs "/usr/data/fiio/log" /proc/mounts 2>/dev/null; then
        mount -t tmpfs -o size=4M,noatime tmpfs /usr/data/fiio/log 2>/dev/null || true
    fi
    if [ -f "/usr/project/config/zlog.conf" ] && [ ! -f "/usr/data/fiio/log/zlog.conf" ]; then
        cp -f /usr/project/config/zlog.conf /usr/data/fiio/log/zlog.conf 2>/dev/null || true
    fi

    # 6. POSIX Message Queue Sanitization (Cold-boot only guard)
    BOOT_MQUEUE_MARKER="/run/fiio_mqueue_boot_cleaned"
    [ ! -d "/run" ] && BOOT_MQUEUE_MARKER="/tmp/fiio_mqueue_boot_cleaned"
    if [ ! -f "$BOOT_MQUEUE_MARKER" ]; then
        if [ -d "/dev/mqueue" ]; then
            if ! pidof mq_player >/dev/null 2>&1 && ! pidof mq_ui >/dev/null 2>&1; then
                rm -f /dev/mqueue/mq_* /dev/mqueue/control_* /dev/mqueue/bt_sink_* 2>/dev/null || true
            fi
        fi
        touch "$BOOT_MQUEUE_MARKER" 2>/dev/null || true
    fi

    # 7. ZenStream Daemons Autostart (survives boots without systemd units):
    #    custom LCD daemon + NAA engine when work_mode is naa.
    if [ -x /usr/data/bin/zs_displayd ] && ! pidof zs_displayd >/dev/null 2>&1; then
        log_msg "Starting zs_displayd (custom LCD daemon)"
        /usr/data/bin/zs_displayd >/dev/null 2>&1 &
    fi
    # NAA is the active engine when audio_mode says so (authoritative at boot)
    # or when the owner's config names it explicitly.
    WORK_MODE_CFG=""
    for CFG_CAND in /usr/data/fiio/config/fiio_config.json /etc/fiio_config.json "$CONFIG_FILE"; do
        if [ -f "$CFG_CAND" ]; then
            WM=$(sed -n 's/.*"work_mode"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$CFG_CAND" 2>/dev/null | head -n1)
            [ -n "$WM" ] && WORK_MODE_CFG="$WM" && break
        fi
    done
    AUDIO_MODE_NOW=""
    for AF in /usr/data/fiio/audio_mode /tmp/audio_mode; do
        if [ -f "$AF" ]; then
            AUDIO_MODE_NOW=$(tr -d '\r\n' < "$AF" 2>/dev/null)
            [ -n "$AUDIO_MODE_NOW" ] && break
        fi
    done
    # last_audio_mode (persisted for boot restore) is ONLY valid in the boot
    # window — consulting it every cycle resurrected NAA after the owner
    # deliberately switched to another mode (2026-11-08 bug).
    if [ -z "$AUDIO_MODE_NOW" ] && [ "$(cut -d. -f1 /proc/uptime)" -lt 180 ]; then
        [ -f /usr/data/fiio/last_audio_mode ] && AUDIO_MODE_NOW=$(tr -d '\r\n' < /usr/data/fiio/last_audio_mode 2>/dev/null)
    fi
    # Owner choice authority = sysconfig DB WORK_MODE (written by set_work_mode).
    # 11 = custom-engine display mode; the engine inside 11 is audio_mode.
    # Stale audio_mode files must NOT resurrect NAA after the owner switched
    # to another mode (2026-11-08 recurrence), and a blanket `8|11` must NOT
    # start NAA when the owner chose squeezelite (F1 follow-up, audit
    # 2026-11-15: "device keeps reverting to NAA" — squeezelite also writes
    # WORK_MODE=11 via set_work_mode).
    DB_WM=""
    if [ -f /usr/data/fiio/db/sysconfig.db ]; then
        for sb in /usr/data/bin/sqlite3 /usr/bin/sqlite3 sqlite3; do
            [ -x "$sb" ] && DB_WM=$("$sb" /usr/data/fiio/db/sysconfig.db 'SELECT WORK_MODE FROM SYSCONFIG WHERE ID=1;' 2>/dev/null | tr -d '\r\n') && break
        done
    fi
    NAA_WANTED=0
    SQUEEZE_WANTED=0
    case "$DB_WM" in
        8) NAA_WANTED=1 ;;
        9) SQUEEZE_WANTED=1 ;;
        11)
            case "$AUDIO_MODE_NOW" in
                naa) NAA_WANTED=1 ;;
                squeezelite) SQUEEZE_WANTED=1 ;;
            esac ;;
        5|2|4|6|1|"") # non-NAA or unreadable DB
            if [ "$AUDIO_MODE_NOW" = "naa" ] && [ "$DB_WM" = "" ]; then NAA_WANTED=1; fi ;;
    esac
    _RESTORE_DONE="$SHM_DIR/fiio_boot_mode_restored"
    _RESTORE_LOCK="$SHM_DIR/fiio_boot_mode_restore.lock"
    if [ ! -f "$_RESTORE_DONE" ] && mkdir "$_RESTORE_LOCK" 2>/dev/null; then
        if [ ! -f "$_RESTORE_DONE" ]; then
            if [ "$NAA_WANTED" = "1" ] && [ -x /usr/data/bin/naa-sr11d ] && ! pidof naa-sr11d >/dev/null 2>&1; then
                log_msg "Boot work_mode=naa — starting HQPlayer NAA engine"
                if [ -x /usr/data/fiio/scripts/fiio-naa-backend.sh ]; then
                    /usr/data/fiio/scripts/fiio-naa-backend.sh start >/dev/null 2>&1 || true
                elif [ -x /usr/local/bin/fiio-naa-backend.sh ]; then
                    /usr/local/bin/fiio-naa-backend.sh start >/dev/null 2>&1 || true
                fi
            fi
            if [ "$SQUEEZE_WANTED" = "1" ] && ! pidof squeezelite >/dev/null 2>&1; then
                log_msg "Boot work_mode=squeezelite — starting Squeezelite engine"
                if [ -x /usr/data/fiio/scripts/fiio-squeezelite-backend.sh ]; then
                    /usr/data/fiio/scripts/fiio-squeezelite-backend.sh start >/dev/null 2>&1 || true
                elif [ -x /usr/local/bin/fiio-squeezelite-backend.sh ]; then
                    /usr/local/bin/fiio-squeezelite-backend.sh start >/dev/null 2>&1 || true
                fi
            fi
            touch "$_RESTORE_DONE" 2>/dev/null || true
        fi
        rmdir "$_RESTORE_LOCK" 2>/dev/null || true
    fi
}

ensure_eth_dhcp() {
    for _eif in eth1 eth0; do
        [ -r "/sys/class/net/$_eif/carrier" ] || continue
        [ "$(cat "/sys/class/net/$_eif/carrier" 2>/dev/null)" = "1" ] || continue
        _e_ip=$(ifconfig "$_eif" 2>/dev/null | sed -n 's/.*inet addr:\([0-9.]*\).*/\1/p' | head -n1)
        if [ -z "$_e_ip" ]; then
            ifconfig "$_eif" up 2>/dev/null || true
            if ! ps 2>/dev/null | grep -v grep | grep -q "udhcpc.*$_eif"; then
                udhcpc -i "$_eif" -x hostname:FIIO_SR11 -b -t 6 -T 2 >/dev/null 2>&1 &
                log_msg "Self-heal: restored DHCP on Ethernet interface $_eif"
            fi
        fi
    done
}

watchdog_daemon() {
    log_msg "Starting FiiO SR11 Wi-Fi & Hotspot Watchdog Daemon (20s Auto-Fallback active)"
    init_zenstream_system
    while true; do
        watchdog_cycle
        # Fast-poll hardware knob/button DB transitions every 1s so switching modes
        # on the front panel activates NAA/AirPlay/Roon within ~1s while preserving
        # the 5s full watchdog cycle cadence.
        _wd_tick=0
        while [ "$_wd_tick" -lt 5 ]; do
            sleep 1
            sync_knob_mode
            _wd_tick=$((_wd_tick + 1))
        done
    done
}

case "$1" in
    start|hotspot_start)
        hotspot_start
        ;;
    stop|hotspot_stop)
        hotspot_stop
        ;;
    connect)
        wifi_connect "$2" "$3"
        ;;
    connect_async)
        wifi_connect_async "$2" "$3"
        ;;
    saved_wifi)
        wifi_saved_json
        ;;
    reconnect_saved)
        wifi_reconnect_saved
        ;;
    disconnect)
        wifi_disconnect
        ;;
    status)
        wifi_status_json
        ;;
    get_network)
        get_network_json
        ;;
    watchdog_cycle)
        watchdog_cycle
        ;;
    init|init_zenstream)
        init_zenstream_system
        ;;
    daemon)
        watchdog_daemon
        ;;
    *)
        echo "Usage: $0 {hotspot_start|hotspot_stop|connect <ssid> [pass]|connect_async <ssid> [pass]|reconnect_saved|saved_wifi|disconnect|status|get_network|watchdog_cycle|init|daemon}"
        exit 1
        ;;
esac
