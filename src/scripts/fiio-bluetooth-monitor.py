#!/usr/bin/env python3
# =============================================================================
# FIIO SR11 ZENSTREAM - BLUETOOTH A2DP METADATA & ARBITRATION MONITOR
# =============================================================================
import subprocess
import time
import dbus

LAST_STATE = False
LAST_TRACK = ""

def notify_arbiter(action, device_name="", track_info=""):
    try:
        subprocess.run(["/usr/local/bin/fiio-audio-arbiter.sh", action, device_name, track_info], check=False)
    except Exception:
        pass

def main():
    global LAST_STATE, LAST_TRACK
    while True:
        try:
            bus = dbus.SystemBus()
            manager = dbus.Interface(bus.get_object('org.bluez', '/'), 'org.freedesktop.DBus.ObjectManager')
            objects = manager.GetManagedObjects()

            is_playing = False
            device_name = "Thiết Bị Bluetooth"
            track_title = "Bluetooth Hi-Res Stream"

            # Check connected devices and players
            for path, interfaces in objects.items():
                if 'org.bluez.Device1' in interfaces:
                    dev = interfaces['org.bluez.Device1']
                    if dev.get('Connected'):
                        device_name = str(dev.get('Alias', dev.get('Name', 'Thiết Bị Bluetooth')))

                if 'org.bluez.MediaPlayer1' in interfaces:
                    player = interfaces['org.bluez.MediaPlayer1']
                    status = str(player.get('Status', ''))
                    if status == 'playing':
                        is_playing = True
                        track = player.get('Track', {})
                        t = str(track.get('Title', ''))
                        a = str(track.get('Artist', ''))
                        if t and a:
                            track_title = f"{t} - {a}"
                        elif t:
                            track_title = t

            if is_playing:
                if not LAST_STATE or track_title != LAST_TRACK:
                    notify_arbiter("bluetooth_start", device_name, track_title)
                    LAST_STATE = True
                    LAST_TRACK = track_title
            else:
                if LAST_STATE:
                    notify_arbiter("bluetooth_stop")
                    LAST_STATE = False
                    LAST_TRACK = ""

        except Exception:
            pass

        time.sleep(1.5)

if __name__ == '__main__':
    main()
