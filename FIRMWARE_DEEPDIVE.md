# FIRMWARE DEEPDIVE — mq_player, WiFi bcmdhd & IPC Architecture (SR11 gốc V640)

> Ngày: 2025-10-25 · Nguồn: main_os rootfs (OTA zip) + xác minh trực tiếp trên thiết bị 192.168.1.73
> Phạm vi: mq_player (2.9MB MIPS32r2), bcmdhd/AP6256, IPC mq_player ⇄ mq_ui

---

## 1. KIẾN TRÚC IPC VENDOR (mq_player ⇄ mq_ui) — ĐÃ GIẢI MÃ

```
┌──────────┐  unix socket "/ui" (đã unlink)  ┌──────────────┐
│  mq_ui   │ ◄──────────── socketpair ──────► │  mq_player   │
│ (LCD/UI) │                                  │ (audio core) │
└──────────┘                                  └──────────────┘
```

- **mq_player giữ fd tới `/player`**, mq_ui giữ fd tới `/ui` — cả hai file bị **unlink ngay sau khi connect** (không thể attach tiến trình mới — kiểm chứng: không có path nào trong `/proc/net/unix`, chỉ còn inode nặc danh).
- Ngữ pháp thông điệp (từ chuỗi log `[PLAYER RECV]:flag=%d, data=%s` @0x575xxx):
  - `flag` = enum lệnh, `data` = payload
  - Chuỗi config hai chiều: `DSD_MODE=%d,OUT_DEV=%d,VOLUME=%d,WORK_MODE=%d,LIGHT_LEVEL=...,MEM_PLAY=%d`
  - mq_player push trạng thái phát: `status=%d,sample=%d,dsd=%d,mqa=%d,bt_code=%d`
  - JSON trạng thái đầy đủ: `{"song":{...},"love":%s,"playerflag":%d,"state":%d,"playing_num":"%s","work_mode":"%s"}`
- **Ngoài âm thanh, mq_player còn:** đọc nút bấm `/dev/input/event1`, điều khiển **backlight PWM** (fd → `.../134c0000.pwm/{config,enable}`), mở `/dev/aip_ioctl` + `/dev/mdio_ioctl`, socket riêng `/bt_control` cho BT stack, handshake file `/usr/data/fiio/ui_open_flag.txt` (="1").

**Ý nghĩa với custom fw:** muốn thay thế hoàn toàn mq_ui phải nói được giao thức flag/data này — không cần thiết vì ta đã có đường vẽ LCD trực tiếp qua aip_ioctl (lcd_label).

## 2. mq_player — AUDIO ENGINE

- **ALSA user-level đầy đủ** (libasound.so.2): `snd_pcm_writei`, `set_period_time_near`, `set_buffer_time_near`, sw params `start_threshold` — vendor tune buffer/period động theo định dạng (có log `buffer_time=%d,buffer_frames=%ld`/`period_time=%d,...`). Không hardcode 1 giá trị duy nhất.
- Chế độ phát (WORK_MODE): **AirPlay xây sẵn trong binary** (RTP: `rtp_setup`, `control_port`, `timing_port` — stack shairport-like), **Roon = `libroon.so` 870KB** (RAAT) load riêng, BT qua bluealsa + **libaptx.so / libaptxHD-1.0.0.so → hỗ trợ aptX & aptX HD**, DLNA/UPnP内置.
- DSD/PCM dual path với guard `no support sample! dsd_mode=%d, out_dev=%d`.
- BT UART: `brcm_patchram_plus ... --baudrate 3000000 /dev/ttyS0`, patchram `BCM4345C5_003.006.006.1055.1114.hcd`.

## 3. WiFi bcmdhd / AP6256 — CHỐT HỒ SƠ POWER-SAVE

| Hạng mục | Dữ liệu |
|---|---|
| Driver | 101.10.591.91.40 (build 2024-11-05) |
| Firmware chip | wl0 7.45.96.203 (Apr 16 2024), CLM 9.2.9, Chip 4345 Rev 9 |
| RF | 1×1 SISO (rxchain=1/txchain=1), ccode=**DE**, btc_mode=1 (BT coex) |
| **Power-save** | **TẮT Ở CẤP CHIP**: layer `dhd_conf` của driver đọc `/lib/firmware/wifi_bcm/config.txt` → `wl_preinit: mpc=0, PM=0` áp lúc insmod. Không cần `iw`/`nmcli` (máy không có — vô hại) |
| Hiện trường | -31 dBm, quality 70, **0 retry/discarded**, FTP 10.9 MB/s |

**Núm vặn còn bỏ ngỏ (module params, ghi được qua sysfs, reversible):**
- `clockoverride=0` → =1 ép clock bus tối đa (giảm jitter SDIO, đổi lấy điện năng)
- `dhd_dpcpoll=0`, `disable_proptx=0` — các chế độ throughput/latency

## 4. AN NINH — KIỂM TRA BỔ SUNG

- `/dev/ttyGS0` (USB gadget serial console) xuất hiện trong strings mq_player → **KIỂM TRA TRÊN MÁY THẬT: KHÔNG tồn tại** (không có g_serial/libcomposite, UDC "not attached") — không暴露.
- Không tìm thấy credential/URL lạ trong mq_player (survey strings).
- `brcm_patchram_plus` + hcd nằm chuẩn firmware path.

## 5. HÀNH ĐỘNG KHẢ DỤNG (backlog)

1. **Thử `clockoverride=1`** khi stream 384k qua WiFi (echo 1 > /sys/module/bcmdhd/parameters/clockoverride — cần reload hoặc áp lúc insmod tùy driver; đo lại jitter/throughput). Low-risk, reversible.
2. Nghiên cứu `libroon.so` (RAAT) nếu muốn tương tác sâu hơn với Roon mode.
3. Giao thức IPC flag/data — nền cho daemon hiển thị/state thay thế mq_ui trong tương lai.

---
*Công cụ: pyelftools + capstone (xref lui/addiu), unsquashfs, kiểm chứng live qua telnet. Bởi ZCode — firmware-analyst pass.*

---

## 6. ADDENDUM — libroon.so (RAAT) & clockoverride field-test (2026-10-25)

### libroon.so — hiện thực RAAT của FiiO (870KB, MIPS32, có nhúng Lua 5.3.1)
- **Kiến trúc plugin RAAT chuẩn**: `fiio_output_plugin` + `fiio_volume_plugin` + `fiio_transport_plugin` (play/pause/next/prev/seek) — đăng ký qua `RAAT__device_set_*`.
- **Mở ALSA TRỰC TIẾP** (`snd_pcm_open` + thread riêng `fiio_output_thread`) — đường Roon độc lập với playback local của mq_player.
- **Bộ chuyển DSD riêng**: `DsdConvertM7`, `DsdConvert32bit`, `usbDsdConvert`, `ConvertDSDtoPCM`, `dsd2pcm_byte`, `pack_dop_samples_32` (DoP), lệnh `invoke_alltodsd` — Roon mode hỗ trợ DSD end-to-end.
- Đáng chú ý: `fiio_output_plugin_set_bt_src_samplerate` — có nhịp bridge Roon→Bluetooth.
- Discovery RAAT đầy đủ (broadcast/respond) — khớp hành vi xuất hiện trong LMS/network.
- Volume plugin map thẳng volume/mute/enable của máy.

### clockoverride=1 — ĐÃ THỰC NGHIỆM TRÊN THIẾT BỊ, KẾT LUẬN: KHÔNG BẬT
- Áp runtime OK (`echo 1 > /sys/module/bcmdhd/parameters/clockoverride`).
- Kết quả: FTP 9.15/7.50 MB/s (baseline 10.9-10.4) — **không cải thiện, có phần tệ hơn** → đã revert về 0, FTP hồi 10.41 MB/s.
- Ghi chú môi trường: trong buổi đo ping device→Mac mất 15% (trước VÀ sau revert) — do điều kiện WiFi phía Mac lúc đó, không liên quan clockoverride.
- **Quyết định: giữ mặc định 0. Không đưa vào watchdog/OTA.**
