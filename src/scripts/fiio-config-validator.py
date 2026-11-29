#!/usr/bin/env python3
# =============================================================================
# FiiO SR11 ZenStream - Unified Audiophile Configuration Schema & Validator
# =============================================================================
import json, sys, os

SCHEMA = {
    "out_dev": {"type": "enum", "values": ["usb", "hdmi", "spdif", "coax", "opt", "internal", "both"], "default": "usb"},
    "usb_tweak": {"type": "enum", "values": ["tweak1", "tweak2", "tweak3", "none"], "default": "tweak3"},
    "usb_latency": {"type": "enum", "values": ["ultra_low", "low", "balanced", "audiophile_deep"], "default": "audiophile_deep"},
    "dac_power_lock": {"type": "bool", "default": True},
    "usb_irq_pin": {"type": "bool", "default": True},
    "dsd_mode": {"type": "enum", "values": ["native", "dop", "dop11", "pcm", "d2p"], "default": "dop"},
    "d2p_filter": {"type": "enum", "values": ["30khz", "40khz", "50khz"], "default": "30khz"},
    "dsd_gain": {"type": "enum", "values": ["0db", "3db", "6db"], "default": "6db"},
    "vol_mode": {"type": "enum", "values": ["bitperfect", "hardware", "software"], "default": "bitperfect"},
    "vol_lock": {"type": "bool", "default": True},
    "resample_mode": {"type": "enum", "values": ["native", "fixed_192", "fixed_384"], "default": "native"},
    "sox_quality": {"type": "enum", "values": ["high", "very_high"], "default": "very_high"},
    "sox_phase": {"type": "enum", "values": ["linear", "intermediate", "minimum"], "default": "linear"},
    "sox_dither": {"type": "enum", "values": ["none", "shaped", "triangular"], "default": "none"},
    "ram_cache": {"type": "enum", "values": ["2mb", "4mb", "8mb", "16mb", "64mb", "256mb", "512mb"], "default": "4mb"},
    "gapless": {"type": "bool", "default": True},
    "buffer_fill": {"type": "int", "min": 0, "max": 100, "default": 50},
    "hdmi_mode": {"type": "enum", "values": ["pure_audio", "standard", "off"], "default": "pure_audio"},
    "cpu_gov": {"type": "enum", "values": ["performance", "ondemand", "schedutil"], "default": "performance"},
    "rt_priority": {"type": "enum", "values": ["sched_rr", "sched_fifo", "other"], "default": "sched_rr"},
    "core_affinity": {"type": "enum", "values": ["isolated", "all"], "default": "isolated"},
    "wifi_power_save": {"type": "bool", "default": False},
    "ram_playback": {"type": "bool", "default": False},
    "wifi_radio_policy": {"type": "str", "default": "always", "choices": ["always", "ethernet_standby"]},
    "hotspot_auto": {"type": "bool", "default": True},
    "web_auth": {"type": "bool", "default": False},
    "work_mode": {
        "type": "enum",
        "values": [
            "local", "pure_mpd", "bt", "pure_bt", "dlna", "pure_dlna",
            "airplay", "spotify", "pure_airplay", "pure_spotify",
            "roon", "pure_roon", "naa", "pure_naa",
            "squeezelite", "lms", "pure_lms", "mix",
            "1", "2", "4", "5", "6", "8", "9", "11"
        ],
        "default": "local"
    }
}

class ValidationError(ValueError):
    pass

def validate_config(raw_dict, strict=False):
    """
    Validates and sanitizes configuration dictionary against SCHEMA.
    If strict=True, raises ValidationError on unknown keys or invalid enum/type values.
    If strict=False, normalizes invalid/missing keys to sensible defaults.
    Returns: cleaned dictionary.
    """
    if not isinstance(raw_dict, dict):
        raise ValidationError("Configuration payload must be a JSON object")

    if "config" in raw_dict and isinstance(raw_dict["config"], dict):
        raw_dict = raw_dict["config"]

    if strict:
        for k in raw_dict:
            if k not in SCHEMA:
                raise ValidationError(f"Unknown configuration key: '{k}'")

    clean = {}
    for key, rules in SCHEMA.items():
        if key not in raw_dict:
            clean[key] = rules["default"]
            continue

        val = raw_dict[key]
        expected_type = rules["type"]

        if expected_type == "bool":
            if isinstance(val, bool):
                clean[key] = val
            elif str(val).lower() in ("true", "1", "yes", "on"):
                clean[key] = True
            elif str(val).lower() in ("false", "0", "no", "off"):
                clean[key] = False
            else:
                if strict:
                    raise ValidationError(f"Invalid boolean value for key '{key}': {val}")
                clean[key] = rules["default"]

        elif expected_type == "int":
            if isinstance(val, bool):
                if strict:
                    raise ValidationError(f"Invalid integer value for key '{key}': {val}")
                clean[key] = rules["default"]
                continue
            try:
                int_val = int(val)
                if rules["min"] <= int_val <= rules["max"]:
                    clean[key] = int_val
                else:
                    if strict:
                        raise ValidationError(f"Integer out of range [{rules['min']}, {rules['max']}] for key '{key}': {val}")
                    clean[key] = rules["default"]
            except (ValueError, TypeError):
                if strict:
                    raise ValidationError(f"Invalid integer value for key '{key}': {val}")
                clean[key] = rules["default"]

        elif expected_type == "enum":
            val_str = str(val).lower().strip()
            if val_str in rules["values"]:
                clean[key] = val_str
            else:
                if strict:
                    raise ValidationError(f"Invalid enum value for key '{key}': '{val}'. Allowed: {rules['values']}")
                clean[key] = rules["default"]

        elif expected_type == "str":
            # N87: the schema declares str-typed keys (e.g. wifi_radio_policy
            # with choices) but this branch never existed, so every
            # save_settings silently DROPPED them from the clean config.
            val_str = str(val).strip()
            # N114: cap the length — an unbounded string would flow straight
            # into the config file the watchdog re-reads.
            if len(val_str) > 256:
                if strict:
                    raise ValidationError(f"Value too long for key '{key}' (max 256 chars)")
                val_str = rules["default"]
            choices = rules.get("choices")
            if not choices or val_str in choices:
                clean[key] = val_str
            else:
                if strict:
                    raise ValidationError(f"Invalid value for key '{key}': '{val}'. Allowed: {choices}")
                clean[key] = rules["default"]

    return clean

def get_default_config():
    """Generates canonical known-good default configuration from SCHEMA."""
    return {k: v["default"] for k, v in SCHEMA.items()}

def main():
    if len(sys.argv) < 2:
        print("Usage: fiio-config-validator.py <config.json> [--strict] [--env] [--output <out.json>]", file=sys.stderr)
        print("       fiio-config-validator.py --write-defaults [<out.json>]", file=sys.stderr)
        sys.exit(1)

    if "--write-defaults" in sys.argv:
        try:
            w_idx = sys.argv.index("--write-defaults")
            next_arg = sys.argv[w_idx + 1] if w_idx + 1 < len(sys.argv) else None
            target_out = next_arg if (next_arg and not next_arg.startswith("-")) else None
        except IndexError:
            target_out = None
        defaults = get_default_config()
        if target_out:
            os.makedirs(os.path.dirname(os.path.abspath(target_out)), exist_ok=True)
            tmp_out = target_out + ".tmp"
            with open(tmp_out, "w", encoding="utf-8") as f:
                json.dump(defaults, f, indent=2)
            os.replace(tmp_out, target_out)
            os.chmod(target_out, 0o644)
            print(f"[SUCCESS] Written default configuration to {target_out}")
            sys.exit(0)
        else:
            print(json.dumps(defaults, indent=2))
            sys.exit(0)

    input_file = sys.argv[1]
    strict = "--strict" in sys.argv
    emit_env = "--env" in sys.argv
    out_file = None
    if "--output" in sys.argv:
        try:
            out_idx = sys.argv.index("--output")
            out_file = sys.argv[out_idx + 1]
        except IndexError:
            pass

    try:
        with open(input_file, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as e:
        print(f"[ERROR] Failed to load JSON from {input_file}: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        clean = validate_config(raw, strict=strict)
    except ValidationError as e:
        print(f"[ERROR] Validation failed: {e}", file=sys.stderr)
        sys.exit(2)

    if out_file:
        os.makedirs(os.path.dirname(os.path.abspath(out_file)), exist_ok=True)
        tmp_out = out_file + ".tmp"
        with open(tmp_out, "w", encoding="utf-8") as f:
            json.dump(clean, f, indent=2)
        os.replace(tmp_out, out_file)
        os.chmod(out_file, 0o644)

    if emit_env:
        for k, v in clean.items():
            if isinstance(v, bool):
                v_str = "true" if v else "false"
            else:
                v_str = str(v)
            print(f"{k.upper()}={v_str}")
    else:
        print(json.dumps(clean, indent=2))

if __name__ == "__main__":
    main()
