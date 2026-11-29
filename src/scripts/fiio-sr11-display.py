#!/usr/bin/env python3
# =============================================================================
# FiiO SR11 Front Panel Display & Rotary Encoder Daemon
# Custom Firmware V630 Edition
# =============================================================================
# Synchronizes real-time audio playback status, sample rate, bit-depth,
# output mode ([USB], [COAX], [OPT]), and volume level to FiiO SR11's front LCD.
# =============================================================================

import os
import sys
import json
import time

STATE_FILE = os.environ.get("FIIO_DISPLAY_STATE", "/dev/shm/fiio_display.json")
STREAM_FILE = os.environ.get("STATUS_FILE", "/dev/shm/fiio_active_stream.json")
CONFIG_FILE = os.environ.get("CONFIG_FILE", "/etc/fiio_config.json")
PIPE_PATH = os.environ.get("FIIO_DISPLAY_PIPE", "/tmp/sr11_display.pipe")
TTY_DEV = os.environ.get("FIIO_DISPLAY_TTY", "/dev/ttyS1")

def get_hw_params():
    """Reads actual ALSA hardware parameters from active sound cards."""
    params = {"rate": "Closed", "format": "Closed", "card": 0}
    cards_to_check = []
    for reg_path in (os.environ.get("DAC_REGISTRY_PATH", ""), "/run/fiio/dac.json", "/dev/shm/fiio/dac.json", "/tmp/fiio/dac.json"):
        if reg_path and os.path.exists(reg_path):
            try:
                with open(reg_path, "r", encoding="utf-8") as rf:
                    rd = json.load(rf)
                if rd.get("present") and rd.get("card_index") is not None:
                    cards_to_check.append(int(rd["card_index"]))
                    break
            except Exception:
                pass
    for c in (1, 2, 0):
        if c not in cards_to_check:
            cards_to_check.append(c)

    for card_num in cards_to_check:
        hw_path = f"/proc/asound/card{card_num}/pcm0p/sub0/hw_params"
        if os.path.exists(hw_path):
            try:
                with open(hw_path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                if "closed" not in content.lower():
                    for line in content.splitlines():
                        if line.startswith("rate:"):
                            params["rate"] = line.split()[1]
                        elif line.startswith("format:"):
                            params["format"] = line.split()[1]
                    params["card"] = card_num
                    break
            except Exception:
                pass
    return params

def get_stream_info():
    """Reads external streaming status (AirPlay, Spotify, Roon, Bluetooth)."""
    target = STREAM_FILE
    if not os.path.exists(target) and os.path.exists("/tmp/fiio_active_stream.json"):
        target = "/tmp/fiio_active_stream.json"
    if os.path.exists(target):
        try:
            with open(target, "r", encoding="utf-8") as f:
                d = json.load(f)
            if d.get("active"):
                return d
        except Exception:
            pass
    return None

def get_config():
    """Reads active FiiO SR11 configuration."""
    cfg = {"out_dev": "usb", "vol_mode": "bitperfect", "dsd_mode": "dop"}
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
            cfg["out_dev"] = d.get("out_dev", "usb")
            cfg["vol_mode"] = d.get("vol_mode", "bitperfect")
            cfg["dsd_mode"] = d.get("dsd_mode", "dop")
        except Exception:
            pass
    return cfg

def format_display_state():
    hw = get_hw_params()
    stream = get_stream_info()
    cfg = get_config()

    is_playing = (hw["rate"] != "Closed") or (stream is not None)
    
    # Map Output Mode for FiiO SR11 LCD
    out_mode = cfg.get("out_dev", "usb").lower()
    if out_mode in ("spdif_coax", "coax"):
        out_badge = "COAX"
    elif out_mode in ("spdif_opt", "opt"):
        out_badge = "OPT"
    elif out_mode in ("both", "spdif_both"):
        out_badge = "COAX+OPT"
    else:
        out_badge = "USB"

    # Check if Rescue Hotspot is active
    is_hotspot = (
        os.path.exists("/dev/shm/fiio_hotspot_active") or 
        os.path.exists("/tmp/fiio_hotspot_active") or 
        os.environ.get("FIIO_HOTSPOT_ACTIVE") == "1"
    )

    # Check for an active pairing PIN (C5 web auth bootstrap) — overrides all
    # idle states so the user can always read the code off the matrix display.
    pairing_pin = None
    pin_candidates = [
        os.environ.get("FIIO_PAIRING_PIN_FILE", ""),
        "/dev/shm/fiio_pairing_pin",
        "/tmp/fiio_pairing_pin",
    ]
    for pin_path in pin_candidates:
        if not pin_path or not os.path.isfile(pin_path):
            continue
        try:
            raw = open(pin_path).read().strip().split("|")
            pin, expires = raw[0], int(raw[1]) if len(raw) > 1 and raw[1].isdigit() else 0
            if len(pin) == 6 and (not expires or time.time() <= expires):
                pairing_pin = pin
                break
        except (OSError, ValueError, IndexError):
            continue
    if not pairing_pin and os.environ.get("FIIO_PAIRING_PIN", "").strip():
        pairing_pin = os.environ["FIIO_PAIRING_PIN"].strip()

    # Map Source / Service — a pending pairing PIN always takes display priority
    if pairing_pin:
        source_badge = "PAIR"
    elif stream:
        src = stream.get("service", "").lower()
        disp = stream.get("display_name", "").upper()
        if "naa" in src or "naa" in disp or "hqplayer" in disp.lower():
            source_badge = "NAA"
        elif "squeezelite" in src or "lms" in src or "squeeze" in disp.lower() or "lyrion" in disp.lower():
            source_badge = "LMS"
        elif "airplay" in src:
            source_badge = "AIRPLAY"
        elif "spotify" in src:
            source_badge = "SPOTIFY"
        elif "roon" in src:
            source_badge = "ROON"
        elif "dlna" in src:
            source_badge = "DLNA"
        else:
            source_badge = stream.get("display_name", stream.get("service", "STREAM")).upper()
    elif os.path.exists("/dev/shm/fiio_naa_active") or os.path.exists("/tmp/fiio_naa_active"):
        source_badge = "NAA"
    elif os.path.exists("/dev/shm/fiio_squeezelite_active") or os.path.exists("/tmp/fiio_squeezelite_active"):
        source_badge = "LMS"
    elif is_playing:
        source_badge = "LOCAL"
    elif is_hotspot:
        source_badge = "SETUP"
    else:
        source_badge = "IDLE"

    # Map Format & Sample Rate
    rate_str = hw["rate"]
    fmt_str = hw["format"]
    stream_fmt = (stream.get("format", "") if stream else "").lower()
    
    if pairing_pin:
        format_badge = "PIN"
        rate_badge = pairing_pin
    elif is_hotspot and not is_playing:
        format_badge = "WIFI"
        rate_badge = "10.0.0.10"
    elif "dsd" in fmt_str.lower() or "dsd" in stream_fmt:
        format_badge = "DSD"
    else:
        format_badge = "PCM"

    if pairing_pin:
        rate_badge = pairing_pin
    elif is_hotspot and not is_playing:
        rate_badge = "10.0.0.10"
    elif rate_str != "Closed" and rate_str.isdigit():
        r = int(rate_str)
        if format_badge == "DSD":
            if r in (11289600, 705600):
                rate_badge = "11.2M"
            elif r in (5644800, 352800):
                rate_badge = "5.6M"
            elif r in (2822400, 176400):
                rate_badge = "2.8M"
            elif r in (22579200, 1411200):
                rate_badge = "22.5M"
            elif r >= 1000000:
                rate_badge = f"{r / 1000000:.1f}M".replace(".0M", "M")
            elif r >= 1000:
                rate_badge = f"{r / 1000:.1f}k".replace(".0k", "k")
            else:
                rate_badge = f"{r}Hz"
        else:
            if r >= 1000000:
                rate_badge = f"{r / 1000000:.1f}M".replace(".0M", "M")
            elif r >= 1000:
                rate_badge = f"{r / 1000:.1f}k".replace(".0k", "k")
            else:
                rate_badge = f"{r}Hz"
    elif stream and stream.get("rate") and str(stream.get("rate")).isdigit():
        r = int(stream.get("rate"))
        if format_badge == "DSD":
            if r in (11289600, 705600):
                rate_badge = "11.2M"
            elif r in (5644800, 352800):
                rate_badge = "5.6M"
            elif r in (2822400, 176400):
                rate_badge = "2.8M"
            elif r in (22579200, 1411200):
                rate_badge = "22.5M"
            elif r >= 1000000:
                rate_badge = f"{r / 1000000:.1f}M".replace(".0M", "M")
            elif r >= 1000:
                rate_badge = f"{r / 1000:.1f}k".replace(".0k", "k")
            else:
                rate_badge = f"{r}Hz"
        else:
            if r >= 1000:
                rate_badge = f"{r / 1000:.1f}k".replace(".0k", "k")
            else:
                rate_badge = f"{r}Hz"
    elif stream and stream.get("format"):
        rate_badge = stream.get("format")
    else:
        rate_badge = "--"

    # Volume status on LCD
    if cfg.get("vol_mode") == "bitperfect":
        vol_badge = "BP"
    else:
        vol_badge = "VOL"

    state = {
        "device": "FiiO SR11",
        "firmware": "Custom V640 ZenStream Edition",
        "is_playing": is_playing,
        "output": out_badge,
        "source": source_badge,
        "format": format_badge,
        "sample_rate": rate_badge,
        "volume": vol_badge,
        "client_ip": stream.get("client_ip", "") if stream else "",
        "timestamp": int(time.time())
    }
    return state

def sync_display():
    state = format_display_state()
    # 1. Update shared memory status for Web UI and API
    try:
        tmp_target = STATE_FILE + ".tmp"
        with open(tmp_target, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        os.replace(tmp_target, STATE_FILE)
    except Exception:
        pass

    # 2. Transmit packet to FiiO hardware display interface if available
    line = f"[FIIO_LCD] OUT:{state['output']} | SRC:{state['source']} | FMT:{state['format']} | RATE:{state['sample_rate']} | VOL:{state['volume']}\n"
    
    if os.path.exists(PIPE_PATH):
        try:
            with open(PIPE_PATH, "w", encoding="utf-8", errors="ignore") as pf:
                pf.write(line)
        except Exception:
            pass

    if os.path.exists(TTY_DEV):
        try:
            with open(TTY_DEV, "w", encoding="utf-8", errors="ignore") as tf:
                tf.write(line)
        except Exception:
            pass

    return state

def main():
    if "--daemon" in sys.argv:
        while True:
            try:
                sync_display()
            except Exception:
                pass
            time.sleep(1.0)
    else:
        state = sync_display()
        if "--json" in sys.argv:
            print(json.dumps(state, indent=2))
        else:
            print(f"FiiO SR11 Display Synchronized: [{state['output']}] {state['source']} • {state['format']} {state['sample_rate']} • {state['volume']}")

if __name__ == "__main__":
    main()
