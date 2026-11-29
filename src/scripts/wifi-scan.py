#!/usr/bin/env python3
# =============================================================================
# FiiO SR11 Platform Wi-Fi Scanner Engine
# =============================================================================
# Scans available 2.4GHz & 5GHz Wi-Fi access points across platforms:
# 1. NetworkManager (nmcli)
# 2. iwinfo (OpenWrt / Busybox embedded)
# 3. iwlist / iw (Linux Wireless Tools)
# 4. wpa_cli (wpa_supplicant control interface)
# Outputs structured, deduplicated JSON sorted by signal strength.
# =============================================================================

import os, sys, json, subprocess, re, shutil

def scan_with_nmcli():
    networks = []
    if not shutil.which("nmcli"):
        return None
    try:
        # Trigger non-blocking or cached scan
        subprocess.run(["nmcli", "dev", "wifi", "rescan"], capture_output=True, timeout=4)
        out = subprocess.run(
            ["nmcli", "-t", "-f", "SSID,SIGNAL,SECURITY,BSSID,CHAN", "dev", "wifi", "list"],
            capture_output=True, text=True, timeout=4
        )
        for line in out.stdout.splitlines():
            parts = line.strip().split(":")
            if len(parts) >= 3:
                ssid = parts[0].strip()
                if not ssid or ssid == "--":
                    continue
                try:
                    sig = int(parts[1])
                except ValueError:
                    sig = 50
                sec = parts[2].strip() if len(parts) > 2 and parts[2] else "Open"
                bssid = parts[3].strip() if len(parts) > 3 else ""
                chan = parts[4].strip() if len(parts) > 4 else ""
                networks.append({
                    "ssid": ssid,
                    "signal": sig,
                    "security": sec,
                    "bssid": bssid,
                    "channel": chan
                })
        return networks
    except Exception:
        return None

def scan_with_iwinfo(iface="wlan0"):
    networks = []
    if not shutil.which("iwinfo"):
        return None
    try:
        out = subprocess.run(["iwinfo", iface, "scan"], capture_output=True, text=True, timeout=5)
        current = {}
        for line in out.stdout.splitlines():
            line = line.strip()
            if line.startswith("Cell "):
                if current.get("ssid"):
                    networks.append(current)
                current = {"ssid": "", "signal": 50, "security": "Open", "bssid": "", "channel": ""}
                bssid_m = re.search(r"Address:\s*([0-9A-Fa-f:]{17})", line)
                if bssid_m:
                    current["bssid"] = bssid_m.group(1)
            elif 'ESSID: "' in line:
                m = re.search(r'ESSID:\s*"([^"]+)"', line)
                if m:
                    current["ssid"] = m.group(1)
            elif "Signal:" in line:
                m = re.search(r"Signal:\s*(-?[0-9]+)\s*dBm", line)
                if m:
                    dbm = int(m.group(1))
                    # Map dBm to 0-100% percentage
                    quality = max(0, min(100, 2 * (dbm + 100)))
                    current["signal"] = quality
            elif "Encryption:" in line:
                if "none" not in line.lower():
                    current["security"] = "WPA2"
        if current.get("ssid"):
            networks.append(current)
        return networks
    except Exception:
        return None

def scan_with_iwlist(iface="wlan0"):
    networks = []
    if not shutil.which("iwlist"):
        return None
    try:
        out = subprocess.run(["iwlist", iface, "scan"], capture_output=True, text=True, timeout=5)
        current = {}
        for line in out.stdout.splitlines():
            line = line.strip()
            if "Cell " in line and "- Address:" in line:
                if current.get("ssid"):
                    networks.append(current)
                current = {"ssid": "", "signal": 50, "security": "Open", "bssid": "", "channel": ""}
                bssid_m = re.search(r"Address:\s*([0-9A-Fa-f:]{17})", line)
                if bssid_m:
                    current["bssid"] = bssid_m.group(1)
            elif 'ESSID:"' in line:
                m = re.search(r'ESSID:"([^"]+)"', line)
                if m:
                    current["ssid"] = m.group(1)
            elif "Quality=" in line:
                m = re.search(r"Quality=([0-9]+)/([0-9]+)", line)
                if m:
                    num = int(m.group(1))
                    den = int(m.group(2))
                    current["signal"] = int((num / den) * 100) if den > 0 else 50
            elif "Encryption key:on" in line:
                current["security"] = "WPA2"
        if current.get("ssid"):
            networks.append(current)
        return networks
    except Exception:
        return None

def scan_with_wpa_cli(iface="wlan0"):
    networks = []
    if not shutil.which("wpa_cli"):
        return None
    try:
        subprocess.run(["wpa_cli", "-i", iface, "scan"], capture_output=True, timeout=3)
        out = subprocess.run(["wpa_cli", "-i", iface, "scan_results"], capture_output=True, text=True, timeout=3)
        lines = out.stdout.splitlines()
        for line in lines[1:]: # skip header
            parts = line.strip().split("\t")
            if len(parts) >= 5:
                bssid, freq, sig_dbm, flags, ssid = parts[0], parts[1], parts[2], parts[3], parts[4]
                if not ssid:
                    continue
                try:
                    dbm = int(sig_dbm)
                    sig = max(0, min(100, 2 * (dbm + 100)))
                except ValueError:
                    sig = 50
                sec = "WPA2" if "WPA" in flags else "Open"
                networks.append({
                    "ssid": ssid,
                    "signal": sig,
                    "security": sec,
                    "bssid": bssid,
                    "channel": freq
                })
        return networks
    except Exception:
        return None

def main():
    results = scan_with_nmcli()
    if results is None:
        results = scan_with_iwinfo()
    if results is None:
        results = scan_with_iwlist()
    if results is None:
        results = scan_with_wpa_cli()
    if results is None:
        results = []

    # Deduplicate by SSID, preserving the one with highest signal
    dedup = {}
    for n in results:
        ssid = n.get("ssid", "").strip()
        if not ssid or ssid.startswith("\\x00"):
            continue
        if ssid not in dedup or n.get("signal", 0) > dedup[ssid].get("signal", 0):
            dedup[ssid] = n

    sorted_nets = sorted(dedup.values(), key=lambda x: x.get("signal", 0), reverse=True)
    print(json.dumps(sorted_nets))

if __name__ == "__main__":
    main()
