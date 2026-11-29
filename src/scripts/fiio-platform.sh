#!/bin/sh
# =============================================================================
# FiiO SR11 Platform & Hardware Capability Abstraction Layer
# =============================================================================
# Detects CPU architecture, SoC family, memory limits, and hardware capabilities.
# Dynamically resolves ALSA audio devices (USB DAC, S/PDIF, Coaxial, HDMI).
# Fails safe on unknown platforms without applying dangerous kernel/IRQ tunings.
# =============================================================================

# Busybox applet PATH fallback: the FiiO SR11 ships busybox pkill/pgrep without
# symlinks in PATH (/bin:/sbin:/usr/bin:/usr/sbin), silently breaking every
# `pkill`/`pgrep` call site. Route through the busybox-mod multi-call binary.
if ! command -v pgrep >/dev/null 2>&1; then
    pgrep() { /bin/busybox-mod pgrep "$@"; }
fi
if ! command -v pkill >/dev/null 2>&1; then
    pkill() { /bin/busybox-mod pkill "$@"; }
fi

detect_hardware_capabilities() {
    CPU_ARCH=$(uname -m 2>/dev/null || echo "unknown")
    CPU_INFO=""
    [ -f /proc/cpuinfo ] && CPU_INFO=$(cat /proc/cpuinfo 2>/dev/null)
    
    DT_MODEL=""
    if [ -f /proc/device-tree/model ]; then
        DT_MODEL=$(tr -d '\0' < /proc/device-tree/model 2>/dev/null)
    elif [ -f /sys/firmware/devicetree/base/model ]; then
        DT_MODEL=$(tr -d '\0' < /sys/firmware/devicetree/base/model 2>/dev/null)
    fi

    # Detect CPU core count safely
    CPU_CORES=1
    if [ -d /sys/devices/system/cpu ]; then
        CPU_CORES=$(find /sys/devices/system/cpu -maxdepth 1 -type d -name "cpu[0-9]*" 2>/dev/null | wc -l)
    fi
    if [ "$CPU_CORES" -le 0 ]; then
        CPU_CORES=$(grep -c '^processor' /proc/cpuinfo 2>/dev/null || echo 1)
    fi
    [ "$CPU_CORES" -le 0 ] && CPU_CORES=1

    # Detect Total RAM in KB
    MEM_TOTAL_KB=0
    if [ -f /proc/meminfo ]; then
        MEM_TOTAL_KB=$(grep MemTotal /proc/meminfo 2>/dev/null | awk '{print $2}')
    fi
    [ -z "$MEM_TOTAL_KB" ] && MEM_TOTAL_KB=0

    # -------------------------------------------------------------------------
    # Platform Identification Logic
    # Priority 1: Ingenic X2000 (FiiO SR11)
    # Priority 2: Amlogic S905X family (Amlogic S905X Box / SEI Robotics)
    # Priority 3: Generic Linux (Fail-safe)
    # -------------------------------------------------------------------------
    IS_INGENIC=0
    IS_AMLOGIC=0

    # Check for Ingenic X2000 / FiiO SR11 signatures
    IS_MIPS=0
    case "$CPU_ARCH" in
        mips*|mipsel*)
            IS_MIPS=1
            ;;
    esac

    if echo "$CPU_INFO" | grep -iqE "Ingenic|XBurst|X2000"; then
        IS_INGENIC=1
    elif echo "$DT_MODEL" | grep -iqE "SR11|FiiO|X2000"; then
        IS_INGENIC=1
    elif [ -f /etc/issue ] && grep -iqE "FiiO|SR11" /etc/issue 2>/dev/null; then
        IS_INGENIC=1
    elif [ "$IS_MIPS" -eq 1 ] && [ -d /usr/data/fiio ]; then
        # FiiO firmware specific filesystem mount on MIPS architecture
        IS_INGENIC=1
    fi

    # Check for Amlogic S905X signatures
    if echo "$CPU_INFO" | grep -iqE "Amlogic|Meson|Hardkernel"; then
        IS_AMLOGIC=1
    fi
    if echo "$DT_MODEL" | grep -iqE "SEI500|Amlogic|S905"; then
        IS_AMLOGIC=1
    fi

    if [ "$IS_INGENIC" -eq 1 ]; then
        PLATFORM_ID="fiio_sr11"
        PLATFORM_NAME="FiiO SR11 Audiophile Transport (Custom V640 Edition)"
        SOC_FAMILY="Ingenic X2000 MIPS"
        CPU_MODEL=$(echo "$CPU_INFO" | grep -m1 "cpu model" | cut -d: -f2 | xargs 2>/dev/null)
        [ -z "$CPU_MODEL" ] && CPU_MODEL="Ingenic XBurst2 Dual-Core MIPS"
        HAS_MALI_GPU="false"
        HAS_HDMI_AUDIO="false"
        HAS_COAXIAL_AUDIO="true"
        HAS_OPTICAL_AUDIO="true"
        HAS_FRONT_DISPLAY="true"
        USB_IRQ_PIN_SUPPORTED="false"
        FIXED_USB_IRQ=""
        
        # Audio core pinning: on 2-core X2000, isolate Core 1 for MPD audio, Core 0 for OS
        if [ "$CPU_CORES" -ge 2 ]; then
            AUDIO_AFFINITY_CORE="1"
            OS_AFFINITY_MASK="1" # binary 01 = core 0
        else
            AUDIO_AFFINITY_CORE=""
            OS_AFFINITY_MASK=""
        fi

        # Conservative RAM buffer sizing for embedded low-RAM target
        if [ "$MEM_TOTAL_KB" -gt 0 ] && [ "$MEM_TOTAL_KB" -le 131072 ]; then
            # 64MB - 128MB RAM
            DEFAULT_AUDIO_BUF_KB="4096"
            DEFAULT_MAX_OUTPUT_BUF_KB="8192"
            RECOMMENDED_ZRAM_MB="32"
            MAX_RAM_CACHE_MB="16"
            RECOMMENDED_VFS_CACHE_PRESSURE="50"
        elif [ "$MEM_TOTAL_KB" -gt 0 ] && [ "$MEM_TOTAL_KB" -le 262144 ]; then
            # 256MB RAM
            DEFAULT_AUDIO_BUF_KB="8192"
            DEFAULT_MAX_OUTPUT_BUF_KB="16384"
            RECOMMENDED_ZRAM_MB="64"
            MAX_RAM_CACHE_MB="32"
            RECOMMENDED_VFS_CACHE_PRESSURE="50"
        else
            DEFAULT_AUDIO_BUF_KB="16384"
            DEFAULT_MAX_OUTPUT_BUF_KB="32768"
            RECOMMENDED_ZRAM_MB="64"
            MAX_RAM_CACHE_MB="64"
            RECOMMENDED_VFS_CACHE_PRESSURE="50"
        fi

    elif [ "$IS_AMLOGIC" -eq 1 ]; then
        PLATFORM_ID="s905x_box"
        PLATFORM_NAME="Amlogic S905X Box (Amlogic S905X)"
        SOC_FAMILY="Amlogic S905X"
        CPU_MODEL=$(echo "$CPU_INFO" | grep -m1 "model name" | cut -d: -f2 | xargs 2>/dev/null)
        [ -z "$CPU_MODEL" ] && CPU_MODEL="ARM Cortex-A53 Quad-Core"
        HAS_MALI_GPU="true"
        HAS_HDMI_AUDIO="true"
        USB_IRQ_PIN_SUPPORTED="true"
        FIXED_USB_IRQ="22"

        if [ "$CPU_CORES" -ge 4 ]; then
            AUDIO_AFFINITY_CORE="3"
            OS_AFFINITY_MASK="7" # binary 0111 = cores 0,1,2
        elif [ "$CPU_CORES" -ge 2 ]; then
            AUDIO_AFFINITY_CORE="1"
            OS_AFFINITY_MASK="1"
        else
            AUDIO_AFFINITY_CORE=""
            OS_AFFINITY_MASK=""
        fi

        DEFAULT_AUDIO_BUF_KB="65536"
        DEFAULT_MAX_OUTPUT_BUF_KB="131072"
        RECOMMENDED_ZRAM_MB="256"
        MAX_RAM_CACHE_MB="128"
        RECOMMENDED_VFS_CACHE_PRESSURE="50"

    else
        # Generic Fail-Safe: Do not assume proprietary IRQs, cores, or GPUs
        PLATFORM_ID="generic_failsafe"
        PLATFORM_NAME="Generic Linux Audio Streamer"
        SOC_FAMILY="Standard Linux SoC"
        CPU_MODEL=$(echo "$CPU_INFO" | grep -m1 -E "model name|cpu model|Processor" | cut -d: -f2 | xargs 2>/dev/null)
        [ -z "$CPU_MODEL" ] && CPU_MODEL="$CPU_ARCH Processor"
        HAS_MALI_GPU="false"
        HAS_HDMI_AUDIO="false"
        USB_IRQ_PIN_SUPPORTED="false"
        FIXED_USB_IRQ=""
        AUDIO_AFFINITY_CORE=""
        OS_AFFINITY_MASK=""
        RECOMMENDED_VFS_CACHE_PRESSURE="100"

        DEFAULT_AUDIO_BUF_KB="16384"
        DEFAULT_MAX_OUTPUT_BUF_KB="32768"
        RECOMMENDED_ZRAM_MB="64"
        MAX_RAM_CACHE_MB="32"
    fi

    export PLATFORM_ID PLATFORM_NAME SOC_FAMILY CPU_ARCH CPU_MODEL CPU_CORES
    export MEM_TOTAL_KB HAS_MALI_GPU HAS_HDMI_AUDIO HAS_COAXIAL_AUDIO HAS_OPTICAL_AUDIO HAS_FRONT_DISPLAY USB_IRQ_PIN_SUPPORTED FIXED_USB_IRQ
    export AUDIO_AFFINITY_CORE OS_AFFINITY_MASK DEFAULT_AUDIO_BUF_KB DEFAULT_MAX_OUTPUT_BUF_KB
    export RECOMMENDED_ZRAM_MB MAX_RAM_CACHE_MB DT_MODEL
}

# -----------------------------------------------------------------------------
# Dynamic ALSA Device Resolver
# Resolves USB Audio DAC and internal outputs by card ID/name instead of fixed hw:1,0
# -----------------------------------------------------------------------------
resolve_audio_devices() {
    PRE_USB_CARD="$USB_DAC_CARD"
    PRE_USB_IDENT="$USB_ALSA_IDENT"
    PRE_INT_CARD="$INTERNAL_CARD"
    PRE_INT_IDENT="$INTERNAL_ALSA_IDENT"
    USB_DAC_CARD=""
    USB_DAC_ID=""
    USB_DAC_NAME=""
    USB_DAC_DEV="0"
    INTERNAL_CARD=""
    INTERNAL_ID=""
    INTERNAL_NAME=""

    if [ -f /proc/asound/cards ]; then
        while IFS= read -r line; do
            case "$line" in
                *"["*"]:"*)
                    c_num=$(echo "$line" | sed -n 's/^[[:space:]]*\([0-9][0-9]*\)[[:space:]]*\[.*/\1/p')
                    c_id=$(echo "$line" | sed -n 's/^[[:space:]]*[0-9][0-9]*[[:space:]]*\[\([^]]*\)\].*/\1/p' | xargs)
                    c_desc=$(echo "$line" | sed -n 's/^[[:space:]]*[0-9][0-9]*[[:space:]]*\[[^]]*\]:[[:space:]]*\(.*\)/\1/p')
                    
                    if echo "$c_desc" | grep -qi "USB-Audio"; then
                        if [ -z "$USB_DAC_CARD" ]; then
                            USB_DAC_CARD="$c_num"
                            USB_DAC_ID="$c_id"
                            USB_DAC_NAME=$(echo "$c_desc" | sed 's/.*USB-Audio[[:space:]]*-[[:space:]]*//' | xargs)
                            [ -z "$USB_DAC_NAME" ] && USB_DAC_NAME="$c_id"
                        fi
                    else
                        if [ -z "$INTERNAL_CARD" ]; then
                            INTERNAL_CARD="$c_num"
                            INTERNAL_ID="$c_id"
                            INTERNAL_NAME="$c_desc"
                        fi
                    fi
                    ;;
            esac
        done < /proc/asound/cards
    fi

    # Respect pre-existing environment overrides if /proc/asound had no device
    if [ -z "$USB_DAC_CARD" ] && [ -n "$PRE_USB_CARD" ]; then
        USB_DAC_CARD="$PRE_USB_CARD"
    fi
    if [ -z "$USB_ALSA_IDENT" ] && [ -n "$PRE_USB_IDENT" ]; then
        USB_ALSA_IDENT="$PRE_USB_IDENT"
    fi
    if [ -z "$INTERNAL_CARD" ] && [ -n "$PRE_INT_CARD" ]; then
        INTERNAL_CARD="$PRE_INT_CARD"
    fi
    if [ -z "$INTERNAL_ALSA_IDENT" ] && [ -n "$PRE_INT_IDENT" ]; then
        INTERNAL_ALSA_IDENT="$PRE_INT_IDENT"
    fi

    # Determine persistent ALSA output identifier for USB DAC
    if [ -n "$USB_DAC_ID" ]; then
        USB_ALSA_IDENT="hw:CARD=$USB_DAC_ID,DEV=$USB_DAC_DEV"
        USB_ALSA_NAME="$USB_DAC_NAME"
    elif [ -n "$USB_DAC_CARD" ]; then
        [ -z "$USB_ALSA_IDENT" ] && USB_ALSA_IDENT="hw:$USB_DAC_CARD,$USB_DAC_DEV"
        USB_ALSA_NAME="${USB_DAC_NAME:-USB Audio DAC}"
    else
        USB_ALSA_IDENT=""
        USB_ALSA_NAME="Chưa kết nối USB DAC"
    fi

    # Determine internal audio device identifier (e.g. S/PDIF, Coaxial, HDMI)
    if [ -n "$INTERNAL_ID" ]; then
        INTERNAL_ALSA_IDENT="hw:CARD=$INTERNAL_ID,DEV=0"
    elif [ -n "$INTERNAL_CARD" ]; then
        INTERNAL_ALSA_IDENT="hw:$INTERNAL_CARD,0"
    else
        INTERNAL_ALSA_IDENT=""
    fi

    export USB_DAC_CARD USB_DAC_ID USB_DAC_NAME USB_DAC_DEV USB_ALSA_IDENT USB_ALSA_NAME
    export INTERNAL_CARD INTERNAL_ID INTERNAL_NAME INTERNAL_ALSA_IDENT
}

# Run detection when sourced or executed
detect_hardware_capabilities
resolve_audio_devices

if [ "$1" = "--json" ]; then
    cat <<EOF
{
  "platform_id": "$PLATFORM_ID",
  "platform_name": "$PLATFORM_NAME",
  "soc_family": "$SOC_FAMILY",
  "cpu_arch": "$CPU_ARCH",
  "cpu_model": "$CPU_MODEL",
  "cpu_cores": $CPU_CORES,
  "mem_total_kb": $MEM_TOTAL_KB,
  "has_mali_gpu": $HAS_MALI_GPU,
  "has_hdmi_audio": $HAS_HDMI_AUDIO,
  "usb_irq_pin_supported": $USB_IRQ_PIN_SUPPORTED,
  "audio_affinity_core": "${AUDIO_AFFINITY_CORE:-none}",
  "recommended_audio_buf_kb": $DEFAULT_AUDIO_BUF_KB,
  "recommended_zram_mb": $RECOMMENDED_ZRAM_MB,
  "usb_dac": {
    "card": "${USB_DAC_CARD:-none}",
    "id": "${USB_DAC_ID:-none}",
    "name": "$USB_ALSA_NAME",
    "device_ident": "${USB_ALSA_IDENT:-none}"
  },
  "internal_audio": {
    "card": "${INTERNAL_CARD:-none}",
    "id": "${INTERNAL_ID:-none}",
    "name": "${INTERNAL_NAME:-none}",
    "device_ident": "${INTERNAL_ALSA_IDENT:-none}"
  }
}
EOF
fi
