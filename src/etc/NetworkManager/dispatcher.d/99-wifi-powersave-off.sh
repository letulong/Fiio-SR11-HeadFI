#!/bin/sh
case "$1" in
    wlan*|wlp*)
        if [ "$2" = "up" ]; then
            iw dev "$1" set power_save off 2>/dev/null || true
            logger -t fiio-wifi "Wi-Fi $1 up: power save strictly locked OFF for ultra-low latency audio"
        fi
        ;;
esac
