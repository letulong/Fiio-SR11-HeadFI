#!/bin/sh
# Auto-detect the plugged USB DAC and write /usr/data/etc/shairport-sync.conf.
# The SR11 is a transport: any DAC must work. Reads the DAC's native ALSA
# capabilities and picks the best AirPlay output settings:
#  - 44100 supported -> bit-perfect classic AirPlay rate
#  - otherwise      -> the DAC's native rate (e.g. AB13X: 48000/S16_LE)
CONF="${CONF:-/usr/data/etc/shairport-sync.conf}"
PROC_ASOUND="${PROC_ASOUND:-/proc/asound}"
AIRPLAY_DAC_CACHE="${AIRPLAY_DAC_CACHE:-/dev/shm/fiio/.airplay_dac_cache}"
mkdir -p "$(dirname "$CONF")" 2>/dev/null || true

CARD=""
CARDID=""
for d in "$PROC_ASOUND"/card[0-9]*; do
    [ -f "$d/id" ] || continue
    id=$(cat "$d/id")
    [ "$id" = "sr11" ] && continue          # internal SoC, not a transport target
    [ -f "$d/pcm0p/sub0/hw_params" ] || continue
    CARD=$(basename "$d" | sed 's/^card//')
    CARDID="$id"
    break
done

if [ -z "$CARD" ]; then
    echo "airplay-detect-dac: no USB DAC found; keeping existing conf" >&2
    exit 0
fi

STREAM="$PROC_ASOUND/card$CARD/stream0"
FORMAT="S16_LE"
RATE="auto"
if [ -f "$STREAM" ]; then
    # collect every altset's format list
    FORMATS=$(grep "^    Format:" "$STREAM" | awk '{print $2}' | sort -u)
    FIRST=$(echo "$FORMATS" | head -n1)
    [ -n "$FIRST" ] && FORMAT="$FIRST"
    r=$(grep -m1 "^    Rates:" "$STREAM" | awk '{print $2}')
    [ -n "$r" ] && RATE="$r"
    if grep -m1 "^    Rates:" "$STREAM" | grep -qw 44100; then
        RATE=44100
        # AirPlay ALAC is 16-bit: S16_LE @ 44100 is a zero-conversion,
        # bit-perfect path — prefer it whenever the DAC offers it.
        echo "$FORMATS" | grep -q "^S16_LE$" && FORMAT="S16_LE"
    else
        # shairport-sync 4.3.4 only accepts 44.1k-family rates (or "auto");
        # a 48k-family DAC falls back to auto — the soft-float build's plug
        # resamples 44.1->48 through the integer-safe linear converter.
        case "$RATE" in
            44100|88200|176400|352800) ;;
            *) RATE="auto" ;;
        esac
    fi
fi

# libconfig requires string values ("auto") to be quoted, integers unquoted.
if [ "$RATE" = "auto" ]; then
    RATE_CFG='"auto"'
else
    RATE_CFG="$RATE"
fi

TMP_CONF="${CONF}.tmp.$$"
cat > "$TMP_CONF" <<EOF
general = {
    name = "FIIO SR11 AirPlay";
    port = 5050;
    audio_backend_buffer_desired_length = 13230;
};
sessioncontrol = {
    run_this_before_entering_active_state = "/usr/local/bin/fiio-audio-arbiter.sh airplay_start";
    run_this_after_exiting_active_state = "/usr/local/bin/fiio-audio-arbiter.sh airplay_stop";
    wait_for_completion = "yes";
};
alsa = { output_device = "plughw:$CARD,0"; output_format = "$FORMAT"; output_rate = $RATE_CFG; use_mmap_if_available = "no"; };
EOF

if [ ! -f "$CONF" ] || ! cmp -s "$TMP_CONF" "$CONF"; then
    mv -f "$TMP_CONF" "$CONF"
    chmod 644 "$CONF" 2>/dev/null || true
    CHANGED=1
else
    rm -f "$TMP_CONF"
    CHANGED=0
fi

RESULT="card$CARD ($CARDID) -> $FORMAT @ $RATE"
mkdir -p "$(dirname "$AIRPLAY_DAC_CACHE")" 2>/dev/null || true
if [ "$(cat "$AIRPLAY_DAC_CACHE" 2>/dev/null)" != "$RESULT" ]; then
    echo "$RESULT" > "$AIRPLAY_DAC_CACHE" 2>/dev/null || true
fi
[ "$CHANGED" = "1" ] && echo "airplay-detect-dac: $RESULT"
exit 0
