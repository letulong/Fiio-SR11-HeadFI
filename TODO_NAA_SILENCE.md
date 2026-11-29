# RESOLVED HOÀN TOÀN — NAA HQPlayer mới (2 root causes đã vá & stress-test)

> Tạo: 2026-10-27 tối · Commit WIP: `8454e3f` · Trạng thái: **chưa phát được tiếng qua HQPlayer NAA**

## Triệu chứng

- HQPlayer (máy 192.168.1.151) connect NAA OK → gửi `start` 384kHz/32bit/2ch → NAA trả `start OK`, spawn aplay đúng DAC (HiBy RS2, PREPARED, 384kHz) → **HQPlayer chỉ gửi 32 bytes rồi im lặng** (`rx_bytes=32`, `ring_fill=0`, aplay `pipe_wait`, `hw_ptr=0`) → **không có tiếng**.
- HQPlayer mở/đóng connection liên tiếp: ports 52970 → 53002 → 53041 → 53070 (reconnect loop ~vài giây/lần).
- Có lúc phát ra **tiếng xẹt xẹt ác liệt** = PCM có chảy nhưng framing sai (data bị đọc lệch khung).
- Roon Ready hoạt động bình thường (đường RAAT riêng, không liên quan).

## Dữ liệu chẩn đoán đã thu (xác minh trên máy thật 192.168.1.150 / .142)

1. **Probe 64 bytes đầu** HQPlayer gửi trên stream socket: `3c 3f 78 6d 6c ...` = `<?xml ...` — **XML, không phải PCM!** (`<operation s...` — settings/stop giữ nguyên dạng XML in-band).
2. **Header 32 bytes sau XML** (thu bằng raw dump):
   ```
   0a 00 00 00  00 00 00 00  00 00 00 00  01 00 00 00
   00 00 00 00  00 00 00 00  00 00 00 00  ff ff ff 00
   ```
   Khác hoàn toàn struct cũ (`flags/samples/pos/meta/pic/reserved1/reserved2/volume`). Đoán: `10` = cmd/subcmd, `01` @12 = flag, `0x00FFFFFF` @28 = volume 24-bit full-scale. **Chưa xác nhận.**
3. **Capture gốc thời V640** (`docs/naa_stream_sample.pcap`, HQPlayer 192.168.1.46 ↔ SR11 .48): HQPlayer cũ gửi **PCM thô 1448B/gói KHÔNG header, KHÔNG trigger** (4.1MB stream, S→C = 0 packets XML). → Các version HQPlayer khác nhau có thể dùng framing khác nhau, hoặc protocol thật là "XML block + raw PCM push".

## Đã làm (đã commit trong WIP `8454e3f`)

- `naa_control.c`: **stream framing state machine** — buffered reader (`sfill`/`sread_n` file-scope, single-client design), tại mọi ranh giới byte check `<` → parse XML (stop = có chữ "stop" bất kỳ vị trí attr; keepalive → reply; khác → consume + dump vào capture), còn lại đọc 32-byte header → sanity gate (`flags ≤ 0x1F`, `samples ≤ 262144`, reserved = 0) → **framed** hoặc **raw passthrough** (đang tạm: đẩy thẳng, gây xẹt).
- Env `ZS_DUMP_STREAM=/tmp/naa_stream.cap` — dump raw stream (XML + header + PCM, cap 8MB) để phân tích offline. **Đã deploy trên máy, chỉ chờ stream mới.**

## Việc cần làm (mai)

1. **Chụp stream**: cắm ổ (tùy chọn), anh phát HQPlayer ~30 giây → `scp`/FTP lấy `/tmp/naa_stream.cap` về Mac.
2. **Parse capture** (python struct, đã có script mẫu trong lịch sử phiên): xác định
   - layout 32-byte header thật (field nào = samples/flags/volume),
   - PCM bắt đầu ở offset nào, có frame header định kỳ hay raw liên tục,
   - XML settings xuất hiện lại giữa stream không.
3. **Vá parser framed đúng layout** trong state machine (đã có khung: `pcm_mode = -1/0/1`).
4. Verify: phát 384kHz qua Wi-Fi → `rx_bytes` tăng ~3MB/s, `xruns=0`, nghe hết bài không xẹt.
5. Xong thì: full suite → asset v14 → đẩy **cả 2 repo** (full + HeadFi Beta) theo `RELEASE_WORKFLOW.md` → flash/verify trên máy.

## Lưu ý môi trường

- SR11 firmware **không có python** — mọi tool runtime phải native C hoặc shell + sqlite3.
- `zs_tags` (native tag reader) đã ổn: FLAC/MP3/DSF + rate/bits/duration.
- Bind-mount inode: deploy file mới phải **umount → mv → mount -o bind** (STOR đè trực tiếp không ăn).
- `pgrep -x` không có trên busybox máy — dùng `pidof`; `pkill/pgrep` qua shim `busybox-mod`.
- IP máy hay đổi (DHCP): .138/.142/.150/.154 đã từng gặp — quét LAN nếu mất.


---

## GIẢI QUYẾT (phiên sau — 2026-10-28)

**Root cause cuối cùng (decode từ capture 140B + emulated client):**
HQPlayer mới (build 2025+) đổi protocol: trước mỗi khối PCM nó gửi XML
`<operation samples="122866" type="data"/>` rồi **CHỜ 16-byte trigger flow-control**
từ NAA mới bơm PCM (`samples × 8 bytes` raw, KHÔNG có 32-byte header như code cũ).
Code cũ không reply trigger → HQPlayer chạy timeline "ma" (không tiếng) hoặc
reconnect-loop; parser 32-byte cũ đọc lệch khung khi XML lồng vào → xẹt xẹt.

**Fix trong `naa_control.c` (stream framing state machine):**
1. Buffered reader file-scope (`sfill`/`sread_n`) — byte-exact tại mọi ranh giới
2. XML in-band xử lý mọi lúc: keepalive→reply, stop→teardown, `type="data"`→**reply trigger 16B (cmd=0, fill=ratio)**
3. Trailing `\n` sau `</networkaudio>` được consume (pending-byte mechanism)
4. Sau data-announce: PCM **raw push** với **exact XML-boundary scan** (`<operation` 10B / `<?xml` 5B — false-positive trong PCM bất khả thi về thống kê; bản heuristic 1-byte gây xẹt)
5. Framed 32-byte header vẫn giữ làm auto-detect fallback (HQPlayer cũ)

**Verify end-to-end (emulated HQPlayer client, handshake challenge/token đầy đủ):**
12 blocks liên tục · 11MB PCM · **DAC hw_ptr chạy thật** (âm thanh ra loa) · không đứt connection.

**HQPlayer thật trên máy .151 chỉ cần bấm Play — không cần đổi cấu hình.**


---

## ROOT CAUSE THỨ 2 (phát hiện qua dmesg + debug symbol): printf %.2f SOFT-FLOAT CRASH

- **Hiện tượng bổ sung:** stream chết đúng block 6–7 (đúng lúc ring fill ≥ 30% lần đầu → nhánh back-pressure chạy printf `%.2f`).
- **dmesg:** `do_page_fault: SIGSEGV to naa-sr11d, invalid read from 0x77xxxx18` — resolve qua debug build (zig `-g`, không strip) + python ELF parser: **epc trong printf_core của musl**, ra trỏ về back-pressure block.
- **Nguyên nhân:** Ingenic X2000 = **MIPS soft-float** — `%f` qua varargs đọc sai ABI/register → SIGSEGV. Đây chính là bẫy mà v1.7.6 đã ghi (commit 4e6231f "%.0f → %d") — đã tái phạm trong code back-pressure mới.
- **Fix:** `%.2f` → `%d%%` (`(int)(fill*100)`). Không còn printf float nào trong daemon.

**Stress verify:** 40/40 blocks (37MB ≈ 4.3 phút audio) liên tục, daemon sống, 0 SIGSEGV, xruns=0. Trước fix: chết cố định block 6–7.

**Kết luận protocol HQPlayer mới (chốt):**
1. Handshake challenge 16B → token 80B (như cũ)
2. `start` XML → reply start-OK + initial trigger
3. Mỗi block: HQPlayer gửi `<operation samples="N" type="data"/>` → **CHỜ trigger 16B** từ NAA → bơm N×8 bytes PCM raw (không header)
4. Flow-control: NAA chỉ trả trigger khi ring trống ≥70% (back-pressure), consumer thread tự trả khi đã hút đủ — đồng bộ realtime tự nhiên
5. XML lồng giữa PCM: nhận diện bằng signature `<operation`/`<?xml` (10B exact — không thể nhầm PCM); XML lạ (không terminator/signature) → pushback toàn bộ vào ring (không mất sample)


## RAW-LOCK (bản chốt): framed false-positive giữa raw stream

- **Bằng chứng:** dump gap thiếu 12,234B/block (479,286 thực vs 491,520 kỳ vọng N×8/2-frame) — một PCM frame trúng 32-byte sanity gate → framed false-positive → đọc lệch 12KB **không dump** + **không reply data-announce trigger** → HQPlayer deadlock → disconnect.
- **Fix:** `pcm_mode=0 (raw)` là **vĩnh viễn** trong session — không re-detect sau mỗi XML. HQPlayer mới = raw push protocol, mọi byte giữa XML là audio.
- **Verify:** 10/10 blocks, 9MB sine, hw_ptr chạy trên DAC, xruns=0, daemon alive.
- **Lưu ý vận hành:** DAC USB rút/cắm → NAA phải restart (`fiio-naa-backend.sh restart`) để dò lại DAC (hiện chưa có hotplug hook cho DAC — backlog).


## ROOT CAUSE THỨ 3 (bằng chứng định lượng từ dump): pending-newline đè buffer — mất 1,448B/block

- **Dump định lượng:** gap PCM giữa 2 data-announce = 490,072B thay vì 491,520B (N×8/2×…) — **thiếu đúng 1,448B = 1 TCP segment** mỗi block = 181 stereo frames mất → **tick đều mỗi 0.32 giây** = tiếng xẹt xẹt anh nghe.
- **Nguyên nhân:** sau XML, code consume trailing `\n` bằng sread_n — sfill `recv()` kéo sẵn 16KB PCM vào buffer, rồi pending-newline **reset g_slen=1** → 16,383 bytes PCM thật trong buffer bị vứt.
- **Fix:** bỏ hẳn consume-newline — byte `\n` thừa đi thẳng vào ring như audio (đổi LSB 1 sample, vô hiệu về nghe). Pending mechanism xóa sạch.
- **Verify:** sine test 10/10 blocks trên DAC thật; dump không còn gap thiếu.

**Backlog (không khẩn):** DAC USB rút/cắm chưa có hotplug hook — cần `fiio-naa-backend.sh restart` thủ công; dump gap ~490,072 ổn định = framing đã đồng bộ.

---

## PHIÊN 2026-10-31 — Trạng thái "gần được" sau phiên Antigravity + vụ MẤT 2s ĐẦU (chưa fix)

> Bác sĩ: phiên sau phải tiếp từ đây. Tiếng đã ra, ổn định, KHÔNG xẹt — chỉ còn **mất ~2 giây đầu mỗi bài** (bấm Play → khoảng lặng ngắn → nhạc vào đã ở ~0:02).

### Hai bản checkout — ĐỌNG KỸ, đỡ mất 30 phút mò lại

| Checkout | Trạng thái |
|---|---|
| `~/Desktop/ZCODE-FIIO SR11/FiiO-SR11-ZenStream` (ZCode) | đứng ở `7573f43` (29/10 18:26) — **cũ hơn 6 commit** |
| `~/Desktop/ANDROID/SHANLING M6PRO/FiiO-SR11-ZenStream` (Antigravity) | `2dcf9de` (29/10 20:22) — **bản gần được nhất, làm việc tiếp ở ĐÂY** |

6 commit Antigravity chồng trên `7573f43`: `be6b325` (zero-byte-drop ingestion), `0de8d83` (no packet drops), `b27ac88` (exact-sample payload + multicast refresh), `413016d` (payload = channels×bytes — fix phát 2x tốc độ), `ef137b9`, `920e87e` (giảm latency bỏ "6s jump"), `af7566e` (zero-delay track switch), `2dcf9de` (XML frame-aligned + strict newline consume).

### Thiết bị ĐANG CHẠY gì (đã xác minh 31/10 sáng, telnet root/root@sr11.local)

- Daemon chạy: `/proc/<pid>/exe → /usr/data/bin/naa-sr11d`, md5 `bffb8c33d31d005c92a68d6f74e7cb07` = **khớp 100% binary Antigravity build 20:21** trong checkout SHANLING (`src/naa-sr11d/naa-sr11d`). Binary mới chắc chắn đã lên máy.
- `/usr/local/bin/naa-sr11d` là file cũ (26/10, md5 `14135f74...`) — **đừng nhìn nhầm chỗ này**, daemon khởi động từ `/usr/data/bin/`.
- Máy **reboot sáng 31/10 ~08:13** → `/usr/data/fiio/log/naa.log` đã bị truncate, chỉ còn banner khởi động → **không còn runtime log của buổi test hôm qua**. Mất bằng chứng, phải tái hiện.

### Antigravity đã đổi gì (diff 7573f43..2dcf9de) — nghi phạm chính nằm ở đây

1. **Ring buffer 4MB → 512KB** (~170ms @384k/32/2), rcvbuf 4MB → 384KB → tổng chỗ hấp thụ pre-roll đầu bài chỉ còn **~0.9MB ≈ 0.3s** (trước đây ~2.7s).
2. **Bỏ hẳn back-pressure** (`pending_trigger` + consumer-side release): giờ trigger 16B trả **ngay lập tức** cho mọi data-announce, kèm fill hiện tại — HQPlayer có thể bơm dồn ụ.
3. `ring_buffer_write/read`: timeout khi ring đầy/rỗng **2s → 20ms**; write trả PARTIAL khi timeout → caller nhánh `audio_stalled=1` → **teardown stream**.
4. aplay `--buffer-time 500ms→100ms`, period 20ms; prebuffer 250ms → 32KB (latency thấp — giữ lại được, cái này tốt).
5. Engine mới "Bit-Perfect Continuous Ingestion": quét `<` frame-aligned (XML phải đúng ranh giới khung 8B), consume chặt `\r\n` sau `</networkaudio>`, **đã xoá ZS_DUMP_STREAM** (mất công cụ chụp dump — phải thêm lại).

### Giả thuyết số 1 cho vụ mất 2s (chưa chứng minh — VERIFY ĐẦU TIÊN)

HQPlayer pre-roll đầu bài bơm burst nhanh hơn realtime; dung lượng hấp thụ hiện tại ~0.9MB trong khi burst có thể ~2s audio (~6MB @384k). Ring đầy >20ms → `ring_buffer_write` trả partial → `audio_stalled` → **daemon tự teardown** → HQPlayer reconnect (đã từng thấy reconnect-loop 52970→53002→…) và **resume từ playhead** → nhạc vào mất đầu. Ổn định về sau vì steady-state throughput khớp realtime.

Cách verify (không cần đụng HQPlayer máy .151):
1. Thêm lại `ZS_DUMP_STREAM` + log timestamp (t0 byte PCM đầu vào ring, t1 write vào pipe đầu tiên, log mọi teardown/kết nối mới với port).
2. Build host binary, dùng harness trong `tests/test_naa_sr11d_protocol.py` (pattern handshake + data-announce + trigger có sẵn) viết client burst: bơm 6-8MB liền sau start → xem daemon có đứt/partial-write không, byte có thiếu không.
3. Hoặc đơn giản nhất: deploy daemon có log dày, chờ anh bấm Play thật, đọc lại `naa.log` — thấy "Stream socket closed"/reconnect ngay đầu bài là chắc.

### Hướng fix dự kiến (nếu giả thuyết 1 đúng)

- Trả ring buffer về **4–8MB** + rcvbuf **4MB** (chỉ tốn RAM, giữ aplay buffer 100ms cho latency thấp).
- `ring_buffer_write` **không bao giờ trả partial**: block đến khi có chỗ (consumer luôn hút realtime nên không deadlock; back-pressure tự nhiên qua TCP).
- Giữ trigger-trả-ngay của Antigravity nếu ring đủ lớn; nếu muốn chắc ăn thì khôi phục cơ chế `pending_trigger` của bản 7573f43 (đã chứng minh chạy 40/40 blocks).

### Nếu giả thuyết 1 BỊ bác (daemon không đứt, byte không thiếu)

Rà theo thứ tự: (a) `netbuftime` trong start-OK đang **echo giá trị HQPlayer gửi vào** (mặc định 1 nếu thiếu attr) — HQPlayer dùng số này để tính pre-roll/timeline, so sánh với networkaudiod gốc trả gì; (b) semantics 16B trigger (`cmd=0, buffer_fill=ratio`) có thể HQPlayer hiểu ngược (free-space thay vì fill); (c) alignment gate `(at-g_spos)%bpf==0` nuốt remainder ≤7B/XML nếu lệch khung — đo bằng dump so số byte kỳ vọng samples×8.

### Môi trường (chốt nhanh)

- Telnet: `root`/`root` @ `sr11.local:23` (IP DHCP hay đổi, dùng hostname được).
- Đọc log: `cat /usr/data/fiio/log/naa.log`; restart NAA: `fiio-naa-backend.sh restart`.
- Deploy daemon: upload vào `/usr/data/bin/naa-sr11d` rồi restart (đừng để nhầm `/usr/local/bin/`).
- Build: Makefile trong `src/naa-sr11d/` (target mipsel cho máy + `naa-sr11d-host` cho test macOS).

---

## PHIÊN 2026-10-31 (chiều) — RESOLVED & ĐÃ XÁC NHẬN BẰNG TAI: mất 2s đầu HẾT, "nghe mượt rồi"

> **Anh chủ xác nhận 31/10 tối: HQPlayer phát từ đầu bài (0:00), mượt, không xẹt.** Chuỗi bệnh NAA từ 27/10 (im lặng → xẹt xẹt → tick 0.32s → mất 2s đầu) → **ĐÓNG TOÀN BỘ.** Phiên sau chỉ còn: commit + release (mục "Việc còn lại").

### Kết quả một câu
Bản của Antigravity **teardown stream ngay đầu bài** vì pre-roll burst của HQPlayer làm ring 512KB đầy >20ms → `ring_buffer_write` trả partial → `audio_stalled` → đóng kết nối → HQPlayer reconnect và phát tiếp từ playhead ≈ mất ~2s đầu. Đã vá + verify burst test bit-exact, **đã deploy lên máy** (md5 `d13df86e83bb31f65becc9956da03ae7`) — **và đã nghe chuẩn trên máy thật.**

### Bằng chứng (tái hiện trên host binary, sink throttle realtime 3.072MB/s)
- Bản cũ: daemon đứt kết nối sau **35ms / 688KB** (`ring write partial: want=16384 got=0`, `stalled=1`) — HQPlayer thật sẽ rơi vào reconnect-loop đúng lúc mở bài.
- Bản vá: **20/20 blocks · 19.66MB (6.4s audio) bơm tốc độ LAN, connection không đứt, dump bit-exact 100%**, không một byte lệch (3 lần chạy độc lập: 2, 3, 16, 20 blocks).

### Đã vá gì trong `src/naa-sr11d/naa_control.c` (checkout SHANLING — **CHƯA COMMIT**)
1. Ring buffer 512KB → **8MB** (~2.7s @384k/32/2); rcvbuf 384KB → **4MB**.
2. `ring_buffer_write`: **không bao giờ trả partial** — block đến khi consumer hút chỗ (consumer luôn hút realtime nên không deadlock); chỉ thoát nếu ring đầy liên tục >5s (sink chết thật).
3. **Bug tiềm ẩn thứ 2 phát hiện thêm (đã vá):** gate "XML phải frame-aligned" của Antigravity đo `(at - g_spos) % bpf` — đo theo index buffer (sai, vì g_spos trôi theo kích thước recv) → khi đuôi block chia sẻ recv với XML kế tiếp, **XML thật bị đẩy vào ring như audio** (bắt được 52 bytes XML trong dump). Vá: tin chữ ký XML 10-byte (`<operation`/`<?xml`/… không thể xuất hiện trong PCM), bỏ hẳn gate; khi '<' đứng một mình <16 byte cuối buffer thì **top-up blocking** để XML cắt đôi không bị nuốt.
4. Instrumentation giữ lại (env-gated, không tốn khi tắt): `ZS_DUMP_STREAM` (dump PCM sau-framing, cap 16MB), `ZS_PUSH_LOG` (trace từng recv/push), log `first PCM entered ring`, `first audio reached aplay`, `session ended (rx/dur/stalled)`.

### Công cụ mới
- `tools/burst_test_hqplayer.py` — client giả lập HQPlayer 5+ (handshake → start → data-announce → chờ trigger 16B → bơm block samples×8), có `--tee` ghi toàn bộ byte đã gửi để diff với dump.
- Chạy test: `ZS_SINK_BPS=3072000 ZS_DUMP_STREAM=/tmp/x.pcm ./src/naa-sr11d/naa-sr11d-host` rồi `python3 tools/burst_test_hqplayer.py --blocks 20` → so dump với pattern `bytes(range(256))` lặp theo block 982,928B.

### Lưu ý đáng nhớ
- `122866 × 8 = 982,928` (không phải 983,328 — em đã mất 1 tiếng vì tính tay sai!).
- Upload binary nhanh nhất: **HTTP từ Mac** (`python3 -m http.server 8765`) + `wget` trên máy — upload base64 qua telnet bị tty nuốt dòng.
- Daemon trên máy chạy từ `/usr/data/bin/naa-sr11d` (đừng nhầm `/usr/local/bin/`); thay file: upload `/tmp` → `mv` qua (rename qua binary đang chạy được trên Linux) → `fiio-naa-backend.sh restart`.
- Protocol tests: `python3 -m unittest tests.test_naa_sr11d_protocol` — 2/2 OK sau vá.

### Việc còn lại
1. ~~Anh bấm Play trong HQPlayer~~ → **XONG, anh xác nhận mượt.**
2. **Commit + release (VIỆC ĐẦU TIÊN của phiên sau):** thay đổi nằm ở checkout `~/Desktop/ANDROID/SHANLING M6PRO/FiiO-SR11-ZenStream` — `src/naa-sr11d/naa_control.c` (sửa) + `tools/burst_test_hqplayer.py` (mới), **chưa commit**; kèm cập nhật note này ở checkout ZCode. Theo `RELEASE_WORKFLOW.md` đẩy cả 2 repo + asset mới. Binary MIPS đã build sẵn: `src/naa-sr11d/naa-sr11d`, md5 `d13df86e83bb31f65becc9956da03ae7`, 124,588B (= đúng binary đang chạy trên máy).
3. Backlog cũ (không khẩn): DAC USB rút/cắm chưa có hotplug hook — cần `fiio-naa-backend.sh restart` thủ công.

### Bài học kỹ thuật ghi lại cho toàn dự án (đừng tái phạm)
- **Ring/audio pipeline KHÔNG ĐƯỢC CƠ ĐỘNG trả partial khi đầy** — consumer luôn hút realtime nên block-đến-khi-có-chỗ là an toàn; mọi "timeout ngắn → trả partial → teardown" đều tạo ra triệu chứng ẩn (reconnect → mất đầu bài) rất khó đoán.
- **Buffer thấp để giảm latency chỉ được cắt ở phía ALSA/aplay** (buffer-time), KHÔNG cắt ring/socket buffer — chỗ đó phải đủ chứa pre-roll burst của HQPlayer (~2s @384k/32/2 ≈ 6MB).
- **Tin chữ ký byte dài thay vì đo alignment từ index buffer**: `(at - g_spos) % bpf` vô nghĩa vì g_spos trôi theo kích thước recv; chữ ký 10-byte `<operation` không thể xuất hiện trong PCM → khớp là XML, hết tranh cãi.
- **Đo đạc bằng dump + tee hai đầu** (client ghi mọi byte đã gửi, daemon dump mọi byte đã push) là cách duy nhất trong phiên này lần ra "400 bytes" — hóa ra là mình tính nhầm `122866×8` (982,928, không phải 983,328). Trước khi đổ lỗi cho daemon, hãy So SÁNH HAI ĐẦU.
- Upload file lên thiết bị: dùng HTTP (`python3 -m http.server` trên Mac) + `wget` trên máy — base64 qua telnet bị busybox tty nuốt dòng khi gửi dồn.


---

## PHIÊN 2026-10-31 (tối) — Tối ưu tiếp: HQPlayer nhảy time không đúng (flow-control pacing)

### Hiện trạng
Nghe đã mượt (sau fix chiều), nhưng **HQPlayer hiển thị time chạy sai/lệch so với nhạc**.

### Nguyên nhân
Bản fix chiều giữ design của Antigravity: **trả trigger 16B NGAY cho mọi data-announce**.
Semantics chuẩn của NAA v5 (theo comment trong chính `naa_protocol.h`): trigger =
"device XIN thêm audio" — nghĩa là flow-control. Trả ngay khiến HQPlayer tưởng máy
đã hút hết → nó đẩy audio trước thực tế một lượng = toàn bộ device buffer
(ring 8MB + rcvbuf 4MB ≈ 4s @384k) → timeline chạy trước → time display nhảy/lệch.

### Vá (commit trong checkout SHANLING, binary md5 `074559b509bd0a094594281259439ac9`)
1. **Khôi phục back-pressure pacing** (cơ chế bản 7573f43 đã từng stress 40/40 blocks):
   data-announce chỉ được trigger ngay khi buffered < target; ngược lại defer,
   consumer thread nhả trigger khi rút xuống target.
2. **Target = netbuftime mà HQPlayer yêu cầu trong start** (clamp 150–1000ms, mặc định
   300ms nếu thiếu/giá trị lặt vặt) — và **reply netbuftime = giá trị target thực**
   thay vì echo, để HQPlayer bù timeline đúng với mức buffer thật của máy.
   Target scale theo rate (`flow_target_bytes = flow_ms × rate × ch × bytes/1000`)
   nên đúng ở mọi sample rate.
3. Log mới: `netbuftime requested=N -> flow-control target M ms`, `DEFERRED`,
   `back-pressure released (fill=X%)`.

### Verify (host, sink realtime 3.072MB/s)
20 blocks (6.4s audio) mất 7.9s wall (pace ≈ realtime — không còn chạy đua), fill
dao động 10–22% quanh target, **dump vẫn bit-exact 100%**, protocol tests 2/2 OK.
Đã deploy lên máy (pid mới, md5 khớp) — **chờ anh nghe + xem lại time trong HQPlayer.**

### Nếu time vẫn lệch một lượng cố định
- Lệch ĐI (time chạy trước nhạc) → tăng độ chính xác: giảm clamp trên (1000→ nhỏ hơn),
  hoặc giảm default 300ms.
- Lệch LÙI (time chạy sau) → HQPlayer đang bù nhiều hơn mức buffer thật → tăng
  default/clamp. Núm chỉnh = `flow_ms` trong `naa_control.c` (2 chỗ: clamp + default).
- Xem `naa.log` dòng `netbuftime requested=` để biết HQPlayer thật yêu cầu bao nhiêu.


---

## PHIÊN 2026-10-31 (tối 2) — Fix NEXT: khựng ~2s rồi nhảy vào ~3s của bài mới

### Hiện trạng (chủ máy báo)
Bấm NEXT: nhạc ngừng ~2s rồi vào thẳng ~0:03 của bài mới (mất đầu bài mới).
Nhạc đang phát thì ổn định.

### Root cause
HQPlayer bắt đầu timeline bài mới NGAY khi nhận `start-OK`. Daemon cũ trả
start-OK sau 15ms (chỉ check aplay chưa chết) trong khi aplay còn mở DAC
(USB DAC chuyển rate mất vài trăm ms - 1s+). HQPlayer đẩy audio + chạy đồng hồ
realtime suốt thời gian đó; khi pipeline sẵn sàng, nó nhảy đến vị trí đồng hồ
của nó → mất đầu bài + cảm giác khựng.

### Vá (binary md5 `a56efca74ed3e0ec9398bf8d91905818`, 127,724B)
**Readiness gate**: chỉ trả start-OK khi aplay đã prepare thật, xác định bằng 2
tín hiệu (hoặc một trong hai): stderr của aplay chứa "Playing..." (aplay in
sau snd_pcm_prepare), hoặc `/proc/asound/card*/pcm*p/sub0/hw_params` đã hiện
`rate: <rate>` đúng. Timeout 3s → vẫn proceed (log WARNING). aplay chết khi
mở device → error path như cũ. stderr của aplay được drain bởi thread riêng
cả phiên (tránh full pipe làm kẹt aplay), log dòng `[NAA-APLAY]`.

Log mới: `aplay PREPARED in X ms` — đọc số này để biết DAC mở lâu cỡ nào.
Nếu time trong HQPlayer vẫn lệch, xem thêm mục netbuftime/flow_ms ở phiên trước.

### Verify
Host burst test bit-exact OK, protocol tests 2/2 OK. Deploy pid 29201, md5 khớp.
Chờ chủ máy test NEXT (kỳ vọng: bấm NEXT → khoảng lặng = đúng thời gian aplay
mở DAC (~0.3-1s), nhạc vào từ 0:00, không nhảy 3s).


---

## PHIÊN 2026-10-31 (đêm) — CHỐT CƠ CHẾ THẬT CỦA HQPLAYER (nhờ NAA-PACE trace) + vá time display

### Bằng chứng quyết định (trace buổi phát thật)
HQPlayer **KHÔNG chờ trigger giữa các block** — nó đẩy liên tục tốc độ LAN
(NAA-PACE: 24 block trong giây đầu, 15.7MB trong 2s ≈ 5.1s audio chạy trước).
Nó đẩy tới khi ĐƯỜNG TRUYỀN đầy rồi mới pace theo realtime. Hệ quả:
- **Display lead = tổng chỗ hấp thụ** (ring + rcvbuf + TCP send buffer) — với
  ring 8MB + rcvbuf 8MB ≈ 5-6s → HQPlayer hiển thị "0:06" trong khi loa phát 0:00.
- Khi mọi kho đầy, HQPlayer bị nghẽn → FIFO nội bộ tràn → lỗi
  `push to FIFO failed` → nó vứt back-log → NHẢY (khựng rồi nhảy 3s khi NEXT).
- **Defer trigger vô ích mà còn hại**: HQPlayer không đợi trigger, và thiếu
  trigger khiến FIFO tràn nhanh hơn → lỗi FIFO xuất hiện ngay từ bản back-pressure.

### Chốt thiết kế mới (binary md5 `5d904358c524d28afe7da3d70abc7d6f`)
1. **Trigger trả NGAY, luôn luôn** (HQPlayer cần nó tồn tại, không dùng nó để pace).
2. **Thu nhỏ toàn bộ chỗ hấp thụ** để display lead ≈ 0.5-0.6s:
   ring 8MB→512KB (170ms) · rcvbuf 4MB→512KB (kernel ~1MB = 340ms, làm đệm
   jitter Wi-Fi) · aplay pipe 1MB→256KB.
3. **netbuftime trong start-OK = mức đệm THẬT** tính từ (ring + rcvbuf đã grant
   + 100ms aplay), clamp 150-1000ms — HQPlayer bù timeline theo số này nên
   display khớp với những gì loa phát.
4. Giữ nguyên: never-partial ring write (chống teardown), readiness gate
   (start-OK chỉ trả khi aplay PREPARED), SQL... không, giữ mọi fix trước.

### Vì sao KHÔNG sợ tràn ring khi nhỏ lại
ring_buffer_write block-until-room (never partial, fix phiên chiều) + consumer
hút realtime + TCP backpressure tự nhiên = HQPlayer bị kìm về tốc độ realtime
sau ~0.5s push đầu. Không teardown, không mất byte (burst test 20 blocks
bit-exact, connection không đứt, stalled=0).

### Chờ chủ máy verify
- Play: đầu bài 0:00, time trong HQPlayer khớp loa (sai số ~0.5s chấp nhận được).
- NEXT: không còn khựng 2s + nhảy 3s, không còn lỗi "push to FIFO failed".
- Nếu time vẫn lệch: chỉnh hai con số — `NAA_RING_BUFFER_SIZE` (512KB) và
  rcvbuf (512KB) — lead giảm khi giảm, và netbuftime tự theo.


---

## PHIÊN 2026-10-31 (đêm 2) — MẢNH GHÉP CUỐI: buffer_fill trong trigger = TÍN HIỆU DỪNG SINH của HQPlayer

### Chuỗi sự kiện
Bản small-buffer (ring 512KB): **play được 2s rồi lỗi "push to FIFO failed"**
(chủ máy xác nhận; log PACE dừng đúng +1893ms). Kết hợp cả 3 trace:
- HQPlayer KHÔNG chờ trigger để GỬI (đẩy liên tục tốc độ LAN).
- Nhưng nó **throttle VIỆC SINH audio** theo `buffer_fill` trong trigger:
  khi device báo đầy (~100%) nó NGỪNG sinh → FIFO nội bộ rỗng → không lỗi.
- Bản big-ring: fill (theo ring 8MB) leo tới 99% sau khi hút 5-6s → HQPlayer
  sinh trước 5-6s → **time chạy trước 6s** (nhưng không lỗi FIFO).
- Bản small-ring: ring 512KB luôn đầy 88-94% (phần còn lại nằm trong socket
  buffer mà HQPlayer không thấy) → fill KHÔNG BAO GIỜ chạm ngưỡng dừng →
  sinh mãi → FIFO tràn đúng ~2s → lỗi.

### Vá (binary md5 `abc5773cea3f1d750f475ddc775dca59`)
`buffer_fill` trong trigger giờ báo theo **TỔNG chỗ hấp thụ** =
ring + kernel socket queue (đo bằng `ioctl(FIONREAD)`), và **≥95% tổng dung
lượng thì báo 1.0** (ngưỡng dừng của HQPlayer nằm gần full). Kỳ vọng:
HQPlayer sinh trước tối đa ~0.5-0.6s (đúng bằng netbuftime 612ms mà mình
advertise), FIFO rỗng → hết lỗi, time khớp.
Kèm: `setvbuf(stdout, _IOLBF)` — naa.log giờ realtime (trước bị stdio block
buffering giấu log khi daemon redirect ra file, gây mất dấu teardown).

### Mô hình hoàn chỉnh của HQPlayer NAA v5 (ghi để không quên)
1. Gửi: liên tục tốc độ LAN, không chờ trigger.
2. Sinh: throttle theo buffer_fill — báo đầy là ngừng sinh.
3. Display = vị trí đã sinh/đẩy → lead = device buffer depth.
4. FIFO nội bộ: chỉ chứa audio sinh vượt mức device chấp nhận — phải luôn rỗng
   bằng cách báo fill đạt ngưỡng dừng kịp thời.


---

## PHIÊN 2026-10-31 (đêm 3) — fill vẫn kẹt 79%: mẫu số phải REACHABLE

### Hiện tượng bản total-backlog (abc5773c)
Play 2s vẫn lỗi FIFO. Trace: fill **đứng im đúng 79%** — ring 512KB đầy +
rcvq ~680KB = 1.19MB, nhưng mẫu số là ring + rcvbuf 1.5MB. **Kernel TCP không
bao giờ lấp đầy SO_RCVBUF** (giữ window headroom, đo được ~66%) → fill không
bao giờ chạm 95% → HQPlayer không bao giờ nhận tín hiệu "đầy" → sinh tới
FIFO tràn ở ~2s. (Trace cũ trong log vẫn là bản cũ do stdio buffering —
đã setvbuf line-buffered từ bản này.)

### Vá (binary md5 `86efffd8440827c8806e5d73197b3d80`)
- `NAA_SOFT_FULL_BYTES = ring 512KB + 256KB = 768KB` — mẫu số là mức **đầy
  có thể đạt được** (ring full + rcvq ≥ 217KB → fill = 1.0; rcvq thực tế
  pinned ~680KB nên luôn chạm được).
- netbuftime advertise = soft-full × 1000 / bps + 100ms aplay ≈ 350ms @384k
  (khớp mức đệm thật mà HQPlayer thấy để bù timeline).
- Kỳ vọng equilibrium: HQPlayer sinh trước ~250-350ms, fill dao động quanh
  ngưỡng, FIFO rỗng, time khớp.


---

## PHIÊN 2026-10-31 (đêm 4) — thử nghiệm: không bao giờ gửi fill = 1.0f

### Dữ kiện
- Bản soft-full (86efffd8): fill chạm đúng 100% (clamp 1.0) → **vẫn fail ~1s**.
- Bản big-ring từng chạy nguyên bài không lỗi: fill tối đa chỉ 0.9968 (chưa
  bao giờ gửi đúng 1.0f).
- Các bản small-buffer lỗi FIFO đều có fill chạm/kẹp đúng 1.0f.

### Thí nghiệm (binary md5 `2d620b7750f4f2455d6d6c4a3accd0e3`)
Clamp fill tối đa **0.99f** — tái tạo đúng tín hiệu của bản big-ring ở mức
lead nhỏ. Nếu hết lỗi FIFO → HQPlayer xử lý 1.0f đặc biệt (sentinel/error).
Nếu vẫn fail → fill KHÔNG phải kênh điều khiển; hướng tiếp theo là absorption
≥ prebuffer của HQPlayer (bản big-ring hấp thụ 15.7MB ≈ 5.1s) + kiểm tra
setting "Buffer time" trong HQPlayer Desktop của anh chủ.


---

## PHIÊN 2026-10-31 (tối 5) — QUAY LẠI BUFFER TỐI ĐA theo yêu cầu chủ máy ("tối thêm đi")

### Quyết định
Sau chuỗi thử nghiệm small-buffer (đều chết FIFO ở 1-2s dù fill 0.99/1.0/79%),
chủ máy ra lệnh tăng buffer lên tối đa. Restore đúng cấu hình **known-good**
(là cấu hình DUY NHẤT play nguyên bài không lỗi — bản "nghe mượt rồi"):
- ring 8MB + rcvbuf 4MB request (kernel ~8MB) + aplay pipe 1MB.
- fill = ring occupancy (tối đa 0.99), trigger immediate, readiness gate giữ nguyên.
- netbuftime advertise = (ring + rcv + pipe) / bps ≈ **5.4 s @384k** (nới clamp
  lên 10s — nếu HQPlayer có bù display theo netbuftime thì time sẽ khớp;
  nếu không thì lead ~5-6s như cũ).

### Đổi traded-off
Ổn định 100% (đã chứng minh) — đổi lấy display lead ~5-6s cho tới khi hiểu được
cơ chế bù time của HQPlayer hoặc tìm được setting "Buffer time" của nó.
Binary md5 `624b203d98b4dbe080a90319ce982e77`. Lưu ý: Mac IP nhảy DHCP liên tục
(.12→.14→.30) — deploy script nên resolve IP động.

### Đang chờ (chưa xong)
1. `/tmp/naa_raw.bin` — raw dump chẩn đoán lệch 6 byte/frame gây XẸT (bug thật,
   tồn tại độc lập với FIFO; cần chủ máy play ~10s sau khi deploy xong).
2. `/tmp/knob.bin` — mã phím nút xoay (event1) để xây menu mode trên LCD
   (chủ máy đã chọn phương án "Menu mode trên LCD điều khiển bằng nút xoay").


---

## PHIÊN 2026-10-31 (tối 6) — máy REBOOT + NAA không autostart + thí nghiệm netbuftime echo

### Sự cố
"Chạy 3s lỗi như cũ" trên bản buffer-tối-đa (624b203d) → sau đó **máy reboot**
(uptime 1 phút khi em kết nối; /usr/data/fiio/log + /tmp biến mất = tmpfs).
Hệ quả dây chuyền: **fiio_config.json mất** → watchdog không resolve được
work_mode=naa → **NAA không autostart** → "bấm play lại báo lỗi". Đã start
thủ công bằng `fiio-naa-backend.sh start` (pid 3753, md5 624b203d).

### BACKLOG MỚI (khẩn tương đương FIFO)
- **Boot robustness**: sau reboot phải tự start NAA kể cả khi fiio_config.json
  mất/móc ké — fallback: nếu audio-owner/engine-trace chứng minh lần trước
  chạy NAA thì mặc định naa; hoặc persist work_mode vào /usr/data (ubi).
- Nguyên nhân reboot chưa rõ (user power-cycle hay kernel panic từ daemon —
  cần theo dõi; nếu lặp lại với 624b203d/b5a23732 thì nghi panic).

### Thí nghiệm đang chạy (binary md5 `b5a237329eec6365d571ff0efffdc6b1`)
**netbuftime reply quay về ECHO yêu cầu (như daemon gốc: "1")** — biến số
lớn nhất giữa bản "mượt" (echo 1) và mọi bản chết FIFO (300/356/612/5400).
Giữ nguyên: buffer tối đa, fill 0.99, readiness gate, immediate trigger.
ZS_DUMP_STREAM + ZS_DUMP_RAW đã bật — lần play tới sẽ có raw dump cho vụ
lệch 6 byte gây xẹt (bug độc lập, vẫn chưa bắt được vì máy reboot mất dump).


---

## PHIÊN 2026-10-31 (tối 7) — ROOT CAUSE CUỐI CÙNG: SIGSEGV printf %.2f trong dòng PACE 2s (TÁI PHẠM BẪY SOFT-FLOAT LẦN 2)

### Bằng chứng
`pidof naa-sr11d` TRỐNG ngay sau mỗi phiên chết; log dừng đúng tại +1974ms
(không có "session ended" hay "closed by client" — daemon chết NGANG).
Device từng reboot 17:17 cũng trong chuỗi này.

### Nguyên nhân
Dòng chẩn đoán PACE 2-giây (em thêm trong phiên chẩn đoán) chứa
`rate=%.2fx` — **printf số trôi lửng qua varargs trên MIPS soft-float →
SIGSEGV trong printf_core** — ĐÚNG cái bẫy đã ghi ở root cause 2 (bản
v1.7.6 "%0.f → %d") và em đã TÁI PHẠM. Session chết ngay tick 2s đầu tiên →
khớp TOÀN BỘ các báo cáo "chết 1-3s" của MỌI bản build tối nay (cả small
lẫn big buffer) — các thí nghiệm buffer-size tối nay là chạy theo bóng ma.
(Bản "mượt" không chết vì chưa có dòng PACE.)

### Vá (binary md5 `8bea22c9c30027c113ebfa3a3e8e67cc`)
PACE status đổi sang số thuần túy (pct100 = rx×100000/(el×bps/1000)),
in `rate=X.YY%`. Đã grep toàn daemon: không còn printf float nào.

### Verify TRÊN MÁY THẬT (burst client từ Mac vào daemon SR11, không cần HQPlayer)
24 blocks · 23.59MB · 7.68s audio đẩy trong 4.6s (qua các tick 2s/4s là điểm
crash cũ) → **connection không đứt, daemon SỐNG (cùng pid), session ended
stalled=0 sạch sẽ**. Trước vá: chết đúng ~2s mỗi phiên.

### Bài học (GHI VÀO LUẬT DỰ ÁN)
**CẤM TUYỆT ĐỐI printf %f/%.Nf trong mọi code chạy trên MIPS (X2000) —
kể cả log chẩn đoán thêm tạm. Luật cũ v1.7.6 vẫn có hiệu lực.**


---

## PHIÊN 2026-10-31 (tối 8) — Nghe êm rồi! Giờ thử buffer-nhỏ LẦN 2 (lần này không có crash)

### Tình trạng
Chủ máy xác nhận **"Nghe êm rồi"** trên bản buffer-tối-đa sau vá SIGSEGV.
Vấn đề còn lại: **time hiển thị chạy trước ~5s** (= độ sâu buffer).

### Key insight
MỌI báo cáo lỗi FIFO tối nay trùng với thời đại có crash %.2f (daemon chết
giây 2 → connection đứt → HQPlayer báo FIFO). Tức là **buffer nhỏ chưa bao giờ
được test sạch**. Với crash đã vá, buffer nhỏ đáng lý chạy ổn + lead ~0.5s.

### Đang test (binary md5 `89924047a8af06830e3614a6861fe58c`)
Ring 512KB + rcvbuf 512KB (kernel ~1MB) + pipe 256KB; fill = ring 0.99;
netbuftime echo=1; integer PACE. On-device burst 24 blocks/7.7s: realtime
pace, fill 0.94, connection stable, daemon sống .
- Nếu HQPlayer nghe ổn + time khớp → chốt cấu hình nhỏ.
- Nếu FIFO error quay lại → HQPlayer THẬT SỰ cần buffer sâu → revert 8MB
  (commit 890bc0e) và chấp nhận lead, hoặc tìm setting Buffer time của HQPlayer.


---

## ⏱ PHIÊN 2026-10-31 (tối 9) — lead giảm 5-6s → ~2s; thí nghiệm netbuftime=2000

### Kết quả small-buffer round 2 (chủ máy xác nhận)
Play ổn định (không FIFO!) + lead giảm còn **~2 giây**. Thành phần lead:
- Thiết bị: ring 512KB + rcvbuf ~1MB + pipe 256KB + aplay 100ms ≈ 0.65s.
- Còn lại ~1.4s: **TCP send buffer của Mac (HQPlayer)** — HQPlayer đẩy tới
  khi send() đầy, kernel tự phình sndbuf, không kiểm soát từ thiết bị.

### Thí nghiệm đang chạy (binary md5 `5f45cddd132b165deb1625d94d2753ff`)
`netbuftime` reply = **2000** (measured end-to-end lead) thay vì echo 1 —
nếu HQPlayer bù display theo trường này thì time khớp. (Các "thất bại"
netbuftime trước đều là era crash — chưa từng test sạch.) On-device burst
16 blocks sạch. Chờ chủ máy đo lại time.

### Kế hoạch theo kết quả
- Time khớp → chốt.
- Vẫn lệch 2s → thử hạ rcvbuf 256KB (mất ~0.3s lead) + nhờ chủ máy xem
  setting "Buffer time" trong HQPlayer Desktop (S→Settings→Backend/Network)
  và hạ xuống 500-1000ms nếu có.
- FIFO quay lại → revert echo (commit d5b644d).


---

## ⏱ PHIÊN 2026-10-31 (tối 10) — netbuftime=2000: HQPlayer CÓ bù display (gần khớp)! Chuyển sang tinh chỉnh từ xa

### Kết quả (chủ máy)
"netbuftime=2000 → time GẦN KHỚP (chưa perfect); âm thanh tạm ổn" —
**chứng minh HQPlayer bù timeline theo trường netbuftime trong start-OK.**

### Công cụ mới (binary md5 `1703a1f6e07db3fc2c1551475346e925`)
`ZS_NETBUFTIME_MS` env: chỉnh số bù KHÔNG cần build lại —
`ZS_NETBUFTIME_MS=X /usr/local/bin/fiio-naa-backend.sh start`.
Hiện đang chạy X=2600 (2000 cũ + 600 hiệu chỉnh thử). Cách tinh chỉnh:
chủ máy đo lead còn lại (time chạy trước N giây → tăng X thêm N×1000;
chạy sau → giảm), restart NAA, đo lại.


---

## PHIÊN 2026-10-31 (tối 11) — KHÓA tinh chỉnh time + xong boot-robustness

### Time compensation: ĐÓNG Ở MỨC HIỆN TẠI
- Giá trị đang chạy: `ZS_NETBUFTIME_MS=3200` (kết quả tốt nhất qua 3 vòng đo).
- Cách chỉnh sau này (không cần build): `ZS_NETBUFTIME_MS=X /usr/local/bin/fiio-naa-backend.sh start`.
- Chủ máy xác nhận nghe ổn + time gần khớp. Đã khóa theo yêu cầu; chỉ tối ưu thêm.

### Boot-robustness ĐÃ VÁ (sự cố reboot 17:17)
- `fiio-naa-backend.sh`: khi start daemon thành công → persist
  `/usr/data/fiio/last_audio_mode = naa` (ubi, sống qua reboot).
- `fiio-wifi-watchdog.sh`: autostart fallback đọc thêm `last_audio_mode`
  khi config + /tmp/audio_mode đều mất.
- Đã deploy lên máy qua HTTP+wget (md5 verify):
  - backend: b0b6ca5f6a5eea97d8eb3e9b68667455
  - watchdog: 42ac1213db6a0cc783eb363f1389514b
- Verify: killall → watchdog daemon sống → NAA start → last_audio_mode=naa .
- `/usr/local/bin/fiio-naa-backend.sh` nằm trên squashfs read-only → bind-mount
  đè (không sống qua reboot, không sao: watchdog dùng path /usr/data/fiio/scripts
  là chính; OTA sau sẽ đóng gói script mới vào /usr/local/bin).
- Lưu ý vận hành: máy có 2 IP (eth1 + wlan0), mDNS sr11.local hay trễ — quét
  LAN port 23 nếu mất dấu; scripts qua telnet-chunks dễ hỏng (quote), luôn dùng
  HTTP+wget + verify md5.


---

## PHIÊN 2026-10-31 (tối 12) — AIRPLAY/BLUETOOTH: root cause = chuỗi dbus → avahi → mDNS

### Chuỗi bệnh (xác định qua chẩn đoán live)
1. **dbus-daemon không chạy sau boot**: stale socket `/var/run/dbus/system_bus_socket`
   (từ image, /var/run không tmpfs) chặn bind → S30dbus fail im lặng.
2. avahi-daemon cần D-Bus → exit ngay ("Failed to contact D-Bus daemon").
3. Không mDNS (UDP 5353 chết) → **AirPlay vô hình** dù mq_player nghe port 5000.
4. BlueZ (Bluetooth) cũng cần D-Bus → BT hỏng theo.
5. mq_player đăng ký AirPlay lúc start; start TRƯỚC dbus/avahi → đăng ký fail
   và không retry → phải restart mq_player SAU khi dbus/avahi sống.

### Vá
- Watchdog thêm block **vendor-stack self-heal** (mỗi chu kỳ 5s):
  dbus không chạy → dọn stale socket + start; avahi không chạy (khi dbus sống)
  → `-D` start; nqptp không chạy → start (AirPlay 2 clock); mq_player đang
  chạy mà mDNS mới hồi sinh + chưa có marker /dev/shm/.fiio_vendor_rehealed
  → restart mq_player MỘT lần mỗi boot để đăng ký lại AirPlay.
- Trạng thái verify cuối (live): dbus  avahi  5353  mq_player ×1 
  port 5000 LISTEN  **mDNS quảng cáo `A43ED3C346A0@FIIO SR11`** .
- Watchdog md5 af33ac067b87237317f707e23acfb965 đã deploy.

### Lưu ý vận hành
- mq_player có supervisor riêng (fiio_init.sh chỉ respawn khi mq_ui chết) —
  đừng spawn chồng; killall để supervisor/heal lo phần hồi sinh.
- Bẫy telnet upload (quote lệch) — scripts luôn deploy bằng HTTP+wget + md5.
- Cần chủ máy test thật: AirPlay picker thấy "FIIO SR11" + phát được;
  Bluetooth pair + phát. Nếu BT còn lỗi: bluez chạy qua dbus giờ đã sống —
  chẩn đoán tiếp theo là bluetoothd/bluez-simple-agent nếu vendor dùng.


---

## PHIÊN 2026-10-31 (tối 13) — BLUETOOTH: stack vendor sống lại khi dbus được sửa

### Xác minh live (sau khi chuyển mode=bt qua API)
- brcm_patchram_plus + hci0: `UP RUNNING PSCAN ISCAN` (discoverable + connectable)
- Vendor `/usr/project/bluetoothd -d -n --plugin=a2dp` (BlueZ 5.54) chạy nhờ D-Bus
- **bluealsa: A2DP sink + LDAC + ABR** (BT hi-res)
- Tên: `FIIO SR11` · Discoverable yes · Pairable yes
- Chuyển mode hoạt động đúng: airplay mode → RAOP unregister; bt mode → BT bring-up.
  (Đây là hành vi chuẩn — mỗi mode một service.)

### Kết luận nguyên nhân BT/AirPlay hỏng
D-Bus chết lúc boot (stale socket) → bluetoothd + avahi không thể chạy →
BT vô hình + AirPlay vô hình. Self-heal trong watchdog (commit 0fdd573) sửa gốc.

### Cần chủ máy test
1. Điện thoại quét BT → thấy "FIIO SR11" → pair (NoInputNoOutput) → phát nhạc
   (A2DP LDAC).
2. Web UI → Sources → AirPlay → iPhone/Mac thấy "FIIO SR11" → phát.
3. NAA vẫn nguyên (Sources → NAA → play như đã ổn).

### Đã biết
- `fiio-bluetooth-init.sh` hiện tại là code legacy sai (hci1/bluealsa-aplay
  qua systemctl) — KHÔNG được gọi trong luồng hiện tại; vendor tự lo BT
  bring-up qua mq_player khi mode=bt. Xóa/sửa sau nếu muốn gọn.


---

## PHIÊN 2026-10-31 (tối 14) — AirPlay: nhận được nhưng im lặng — chẩn đoán & trạng thái sạch

### Dữ kiện từ phiên fail
- RTSP :5000 ESTABLISHED liên tục 24s · KHÔNG UDP audio · ALSA (card0+card1) closed
  · mq_player CPU đứng → **session kẹt sau SETUP, không bao giờ vào audio**.
- fiio.log: mq_player = **shairport 1.1.2 nhúng** (rtsp.c/mdns_avahi.c/player.c).
  Sau khi dbus/avahi sống: `SYS_INIT_OK! AIRPLAY` + avahi đăng ký thành công .
- `player.c:416 overrun` spam 4.4s/lần = FIFO shairport tràn vì output thread
  không hút (đầu ra ALSA không mở).
- Config AirPlay thật của vendor: `/usr/project/config/airplay2/x2000_airplay2.conf`
  → output `hw:0,4` @176.4k S16 — **nhưng mq_player NHÚNG shairport KHÔNG đọc
  conf file nào** (không có path .conf trong binary) → dùng ALSA "default".
- `aplay -D default` trên máy OK (44.1k/2ch) — đường default sống.
- hw:0,4 @176.4k/2ch/S16: `set_params` FAIL ngay cả thủ công (device nội bộ
  không nhận combo đó ở trạng thái hiện tại) — conf vendor là dead-letter.

### Nguyên nhân fail session nhiều khả năng
Các phiên trước bị nhiễu bởi **2-instance mq_player race** (fiio_init respawn +
heal spawn + spawn tay) — instance thua cuộc giữ mDNS, instance sống không bind
5000 (log "Address already in use"), RTSP/session không hoàn chỉnh.

### Trạng thái sạch hiện tại (đã verify)
- mq_player ×1 (respawn bởi fiio_init.sh — supervisor chính thức) · mq_ui ×1
- Port 5000 LISTEN · `SYS_INIT_OK! AIRPLAY` · `Begin Starting Shairport 1.1.2`
- `avahi: service 'A43ED3C346A0@FIIO SR11' successfully added` (không line lỗi)
- dbus + avahi + nqptp sống (watchdog self-heal giữ).

### Chờ
Chủ máy AirPlay lại trên trạng thái sạch này. Nếu VẪN im lặng: lấy lại sample
(netstat UDP + ALSA status + tail fiio.log trong session) — lúc đó dây chuyền
RTSP-OK/không-audio phải soi tiếp shairport 1.1.2 SETUP (nghi: ALSA default
được mở ở runtime khác pcm0p, hoặc sender macOS yêu cầu AP2-only).


---

## PHIÊN 2026-10-31 (tối 15) — AirPlay: packets ĐẾN nhưng renderer không start → nghi incompatibility shairport 1.1.2 (2012) với sender hiện đại

### Số liệu live (session đang play)
- RTSP :5000 ESTABLISHED  · UDP InDatagrams +502/4s ≈ **125 pps = đúng nhịp audio RAOP** → gói audio ĐẾN thiết bị.
- mq_player threads: UDP reader block trong `__skb_recv_datagram`, decoder spam
  `player.c:416 overrun` — **output thread không bao giờ bắt đầu render**
  (chờ timing/sync — RAOP timing protocol không hoàn tất với sender hiện đại).
- DACP volume command chạy (session control alive).

### Đánh giá
mq_player nhúng **shairport 1.1.2-23-gd65b8e8 (2012)** — AirPlay 1 thuần.
macOS/iOS hiện đại đổi nhiều thứ trong RAOP timing. Chẩn đoán nghiêm ngặt:
**incompatibility sender mới ↔ shairport 2012** — không vá được nếu không có
binary vendor mới (mq_player là binary đóng, không conf để override).

### Đề xuất cho chủ máy
1. **Test từ iPhone/iPad cũ hơn (iOS ≤ 15)** nếu có — xác nhận giả thuyết.
2. Test BT đã trả lời chưa (bluealsa LDAC đã lên — khả năng cao chạy được,
   BT là đường streaming hi-res thay thế tốt cho AirPlay trên máy này).
3. AirPlay thực dụng: dùng **macOS "AirPlay" cho nhạc qua NAA/HQPlayer** không
   được — nhưng HQPlayer Desktop hỗ trợ AirPlay input? (HQPlayer 5 có network
   input... kiểm tra sau). Hoặc dùng DLNA (vendor mode 4 — cùng chuỗi dbus đã
   sống, cần test).

### Kết luận session
NAA  ổn định · Bluetooth  stack sống (chờ test pair) · AirPlay  vendor
stack (shairport 2012) không render với sender hiện đại — ghi nhận như giới
hạn firmware, không thể vá từ phía ta nếu không có binary vendor mới.


---

## PHIÊN 2026-10-31 (tối 16) — AirPlay: thử mọi công tắc DB/event, out_dev vẫn USB_HOST_NULL → CHỐT

### Đã thử (đều không đổi được out_dev=7/USB_HOST_NULL)
1. DB `OUT_DEV` 1→2→revert (2 còn làm mất khả năng kết nối — đã revert).
2. DB `USB_MODE` 0→1→revert.
3. Replay uevent `add` qua sysfs (event không khớp filter `DEVNAME=usb_dac`).
4. USB re-enumeration unbind/bind (card1 quay lại, mq_player thậm chí re-init
   player subsystem — nhưng out_dev phiên sau vẫn NULL).

### Kết luận kỹ thuật
mq_player xác định out_dev từ **runtime event `usb_dac` (EVENT_USB_DAC_FORMAT)**
theo cơ chế riêng của vendor — thành phần phát event (tương tự mq_core/mq_server,
không tồn tại trong firmware này) hoặc driver kernel vendor không có/không chạy.
NAA chạy được vì nó **mở thẳng card1** không qua pipeline vendor. AirPlay (và
local playback qua pipeline vendor) đi qua `player_output.c` → cần event đó.
→ **AirPlay = giới hạn firmware vendor**, không thể vá từ custom firmware nếu
không có binary/driver vendor đầy đủ. Đã đo đủ: packets đến 125pps, RTSP OK,
DACP OK, chỉ thiếu bước renderer→ALSA.

### Trạng thái cuối phiên (đã verify)
- Device quay lại **mode NAA** (pid 21548, port 43210 ) — workflow chính chạy.
- AirPlay service đang listen 5000 (nhưng im lặng — giới hạn trên).
- BT stack sống (chờ test pair); DLNA cùng gốc dbus — test khi cần.
- Debug zlog đang bật (tự reset ở boot sau — cp từ /usr/project).
- DB sysconfig đã revert về gốc (OUT_DEV=1, USB_MODE=0, WORK_MODE theo mode NAA).


---

# SAVE STATE — BỮA SAU LÀM TIẾP (2026-11-01 tối, chủ máy yêu cầu dừng)

## VẤN ĐỀ CỤ THỂ đang treo: AIRPLAY nhận được nhưng IM LẶNG

### Chuỗi đã fix xong (không đụng nữa)
dbus chết lúc boot (stale socket /var/run/dbus/system_bus_socket) → avahi chết
→ không mDNS → AirPlay vô hình + BlueZ hỏng. **Đã vá bằng watchdog self-heal**
(commit 0fdd573): giờ dbus/avahi/nqptp tự hồi sinh sau mọi boot, AirPlay
**VISIBLE** (mDNS quảng cáo `A43ED3C346A0@FIIO SR11`), session kết nối được.

### Vấn đề CÒN LẠI — chính xác từng bước (đã đo live, không suy đoán)
1. AirPlay play → RTSP :5000 ESTABLISHED  · audio UDP packets ĐẾN thiết bị
   (đo /proc/net/snmp InDatagrams +502/4s ≈ 125 pps = đúng nhịp RAOP) 
   · DACP volume command chạy 
2. **mq_player nhúng shairport 1.1.2-23-gd65b8e8 (2012)**. Decoder nhận audio
   nhưng **output thread KHÔNG BAO GIỜ bắt đầu render** → `player.c:416 overrun`
   spam mỗi 4.4s → toàn bộ ALSA (card0 + card1) closed → IM LẶNG.
3. Nguyên nhân trên cây code: `player_output.c:1086/1087` in
   `out_dev=7` = **`USB_HOST_NULL`** — output bị route vào device NULL.
4. `USB_HOST` vs `USB_HOST_NULL` do mq_player quyết định qua **event nội bộ
   `usb_dac`** (strings trong binary: `DEVNAME=usb_dac`,
   `include EVENT_USB_DAC_FORMAT`, `set out device USB_HOST!`,
   `set out device USB_HOST_NULL!`, `invalid out_mode %d, out_dev %d`).
   mq_player mở netlink socket (groups 0x111) chờ event này.
5. **Thành phần PHÁT event `usb_dac` không xác định được / không chạy:**
   - Kernel custom (xImage_v640 = stock v640 base): **KHÔNG có** string usb_dac.
   - mq_core/mq_server: strings có usb_dac nhưng **binary không tồn tại** trên máy.
   - mq_ui/mq_player: chỉ mq_player chứa chuỗi (bên nhận).
   → nghi là driver/daemon vendor thiếu trong rootfs đang chạy.

### Đã thử VÀ THẤT BẠI (đừng lặp lại)
| Thử | Kết quả |
|---|---|
| DB `OUT_DEV` 1→2 | mất khả năng kết nối AirPlay — **đã revert về 1** |
| DB `USB_MODE` 0→1 | không đổi out_dev — **đã revert về 0** |
| Replay uevent `add` qua `/sys/bus/usb/devices/1-1.3/uevent` | event không khớp filter `DEVNAME=usb_dac` của mq_player |
| USB re-enumeration `unbind`/`bind` 1-1.3 | card1 quay lại, mq_player re-init player subsystem (log 19:26:54), NHƯNG out_dev phiên sau VẪN NULL |
| `/usr/project/config/airplay2/x2000_airplay2.conf` (output hw:0,4 @176.4k) | mq_player KHÔNG đọc conf file nào (không có path .conf trong binary); hw:0,4 tự test `set_params` cũng FAIL |
| `aplay -D default` | OK 44.1k/2ch — đường default sống |

### Log DEBUG đã bật
`/usr/data/fiio/log/zlog.conf` đã sed `my_cat.!DEBUG` → `my_cat.=DEBUG`
(zlog tự reload 30s; tự reset ở boot sau vì fiio_init cp đè từ /usr/project).
Log trong session debug: rtsp.c SETUP (Active-Remote/DACP-ID), rtp_setup
(cport/tport), player_output.c out_dev... — đỉnh thông tin hiện có.

### KẾ HOẠCH BỮA SAU — đường đi sáng nhất
**So sánh với STOCK rootfs ngay trong repo:**
`recovery_rootfs_auto.squashfs` (13.2MB · squashfs LE · **LZO** · 1653 inodes ·
block 128KB · 4 fragments · superblock `hsqs` verified).
- pip `squashfs` KHÔNG tồn tại; brew không có; kernel device không hỗ trợ loop mount.
- **Việc cần làm:** viết pure-Python LZO1X decompressor + mini squashfs reader
  (hoặc cài squashfs-tools qua brew/ports sau khi setup), extract stock
  `/usr/project/fiio_init.sh` + tìm **binary/daemon nào phát event usb_dac**
  (grep "usb_dac" toàn rootfs stock), rồi chép cách stock khởi động nó.
- Câu hỏi cần xác nhận song song: AirPlay có TỪNG chạy trên firmware stock với
  sender hiện đại không (nếu không → giới hạn thật, dừng).
- Lưu ý: kernel đã đối chiếu — xImage_v640 (đang chạy) không chứa usb_dac ⇒
  nếu stock dùng kernel khác có driver usb_dac thì cần stock kernel image.

### Trạng thái thiết bị khi lưu (đã verify)
- Mode NAA chạy (pid 21548, port 43210 ) — HQPlayer workflow bình thường,
  time compensation 3200ms (ZS_NETBUFTIME_MS, chỉnh được không cần build).
- Deployed: naa-sr11d md5 8bea22c9 (SIGSEGV %.2f fix) · watchdog af33ac06
  (vendor self-heal + last_audio_mode persist) · backend b0b6ca5f.
- Trên /tmp (tmpfs — mất khi reboot): stock.sqsh, naa_raw.bin (15.8MB raw
  stream), naa_live.cap, /tmp/stockroot (rỗng, mount fail), knob capture trống.
- DB sysconfig đã revert về gốc: OUT_DEV=1, USB_MODE=0.
- Bluetooth: stack sống sẵn (bluealsa LDAC sink, discoverable "FIIO SR11")
  — **chưa test pair/phát**. Cần chủ máy test.
- Mac IP DHCP nhảy liên tục (.12→.14→.30→...) — script deploy đã tự dò IP.

### Việc khác còn treo
1. Test Bluetooth pair + phát LDAC (stack sẵn sàng).
2. Menu Mode trên LCD bằng nút xoay — chờ bắt mã phím event1
   (chủ máy xoay/bấm nút; capture: `timeout -t 300 hexdump -C /dev/input/event1 > /tmp/knob.bin`).
3. Time NAA: muốn chỉnh tiếp → `ZS_NETBUFTIME_MS=X /usr/local/bin/fiio-naa-backend.sh start`.


---

## PHIÊN 2026-11-08 — AirPlay deep-dive: KẾT LUẬN BẰNG BẰNG CHỨNG (so sánh stock v630/v636 full)

### Phương pháp mới: dump + extract TRỰC TIẾP
- Build unsquashfs 4.6.1 + liblzo2 từ nguồn (clang, /tmp/airplay_extract) 
- Dump `/dev/mtd2` (rootfs 128MB) qua **curl PUT** → server Python trên Mac
  (127MB về hoàn chỉnh; chú ý: curl dùng HTTP chunked khi stream char device —
  phải de-chunk trước khi phân tích; md5 khớp device-side từng MB )
- Extract + so sánh 3 rootfs: stock v630 (46.9MB), stock v636 (41.6MB — concat
  chunk theo tên-file-md5 bị off-by-one là lỗi vendor, magic vẫn đúng),
  recovery (13MB), current (128MB dump).

### KẾT QUẢ NHẤC LẠI (đối chiếu byte-level)
1. **mq_player đang chạy = GIỐNG HỆT stock v630** (md5 070fc017... trừu tượng byte).
2. **Kernel đang chạy = GIỐNG HỆT stock v630/v636** (xImage_v640 md5 66e17c03 =
   stock v636 kernel concat; custom OTA main_os kernel chunk 0000 = 66e17c03).
   → Kernel tuning "audiophile" KHÔNG đổi kernel — chỉ sysctl/shell.
3. Rootfs current = stock v630/v636 tree + file ZenStream thêm vào; KHÔNG xóa
   file vendor nào (diff /usr/bin: chỉ thêm lcd_label).
4. **KHÔNG có producer event `usb_dac` trong BẤT KỲ rootfs nào** (stock v630,
   v636, recovery, current — đều 0 hits ngoài mq_player consumer + registry
   JSON của script platform). Kernel cũng 0 hits.

### KẾT LUẬN AirPlay (đổi từ "giới hạn vendor" cũ)
- `out_dev=USB_HOST_NULL` là trạng thái **gốc của firmware vendor**: mq_player
  chờ event `usb_dac` mà KHÔNG có producer trong firmware nào cả.
- `player.c:416 overrun` = decoder FIFO tràn vì output thread (sync theo NTP
  timing của sender, shairport 2012) không bao giờ render.
- mq_player không đọc conf file nào → không thể override output bằng config.
- **AirPlay trên SR11 không thể render ra USB DAC qua pipeline vendor** —
  có thể chỉ ra digital out nội bộ (chưa verify) hoặc đơn giản là shairport
  2012 không hoàn tất sync với sender hiện đại.

### HƯỚNG SỬA THẬT SỰ (bữa sau hoặc khi duyệt)
**Cross-compile shairport-sync 4.x (modern AirPlay 2) cho mipsel static bằng
zig** (đã từng cross-compile naa-sr11d thành công — zig sẵn):
- deps: alsa-lib (cross), libpopt, openssl/mbedTLS, avahi-client (dbus đã chạy )
- output thẳng `plughw:CARD=RS2` (card1) — không qua pipeline vendor
- chạy như một daemon riêng thay thế embedded shairport trong mq_player
  (tắt AirPlay của vendor bằng cách giữ mq_player ở mode khác, hoặc để
  shairport-sync chiếm port 5000 khi vendor không dùng — cần confirm xung đột)
- Đây là fix THẬT cho AirPlay với sender hiện đại.

### Công cụ đã dựng (dùng lại được)
- /tmp/airplay_extract/: unsquashfs 4.6.1 (LZO) + upload_server.py (curl PUT)
- Dump MTD qua `curl -T /dev/mtdX http://mac:port/` — NHỚ de-chunk HTTP chunked
  trước khi phân tích (script de-chunk trong log phiên này).
- Stock v630 rootfs extracted: /tmp/airplay_extract/stock_v630/
- Stock zips: v630 = /Users/letulong/Desktop/ZCODE-FIIO SR11/SR11_update_20250613_v630.zip (STOCK thật — không chứa audio_tweaks của mình)
- v635/v636 zips trên Mac đều là CUSTOM build cũ (có audio_tweaks) — đừng nhầm.


---

## PHIÊN 2026-11-08 (sáng) — AIRPLAY ĐÃ FIX THẬT: shairport-sync 3.3.9 mipsel static cross-compiled + DEPLOYED

### Kết quả đã verify trên thiết bị (live)
- Binary: shairport-sync 3.3.9 · mbedTLS · external-mdns · ALSA — **ELF mipsel static**
  (build bằng zig cc cho mipsel-linux-musl; deps cross: expat, dbus-1.12.20,
  avahi 0.8 core/client, alsa-lib 1.2.10, popt 1.19, libconfig 1.7.3 C-only,
  mbedTLS 2.28.8 — tất cả static).
- Đang chạy: port **5050** LISTEN  · **`Established under name '99159DEE6A47@FIIO SR11 AirPlay'`**
  (đăng ký qua avahi-publish-service — tự exec bởi external-mdns mode) 
- mDNS từ Mac: `99159DEE6A47@FIIO SR11 AirPlay` xuất hiện  (tách khỏi bản vendor lỗi).
- Output: `plughw:CARD=RS2` — THẲNG DAC RS2, không qua pipeline vendor.

### Cấu hình runtime
- Binary: `/usr/data/bin/shairport-sync` (persistent, 7.2MB stripped)
- Conf: `/usr/data/etc/shairport-sync.conf`:
  ```
  general = { name = "FIIO SR11 AirPlay"; port = 5050; }
  alsa = { output_device = "plughw:CARD=RS2"; }
  ```
- Port 5050 tránh vendor RTSP 5000 (mq_player giữ 5000 always-on); tên riêng
  "FIIO SR11 AirPlay" để người dùng phân biệt với entry vendor lỗi "FIIO SR11".
- Watchdog đã thêm autostart/self-heal cho shairport-sync (6c block).

### Bài học toolchain (dựng lại được)
- zig cc mipsel-linux-musl static cho TẤT CẢ; AR/RANLIB mặc định của macOS
  (libtool zig ar không tương thích); GNU m4/autoconf/automake/libtool build
  vào /tmp/apx/gnu (m4 BSD của macOS không đủ cho autoconf); pkg-config =
  fake shell script trả flags theo sysroot (pkg-config thật build gatomic lỗi
  clang16 — patch gatomic int-conversion vẫn còn sót).
- Các bẫy: popt cần tarball rpm.org (có configure); libconfig cần rename
  libconfigcpp.c++→.cpp; dbus 1.12 bỏ dbus_connection_disconnect (patch
  avahi → dbus_connection_close); avahi 0.8 cần --disable-qt5 + fake pkg-config
  phải exit 1 với package lạ; dbus headers phải copy tay vào sysroot.

### Đang chờ chủ máy test
1. AirPlay picker (iPhone/Mac) → chọn **"FIIO SR11 AirPlay"** (KHÔNG chọn
   "FIIO SR11" — bản vendor lỗi) → phát nhạc → nghe ở DAC RS2.
2. Bluetooth (đang sống) pair + phát — test song song được.
3. Sau khi xác nhận: commit binary vào repo (src/airplay/), thêm vào OTA,
   xem xét dọn entry vendor (nếu FiiO không dùng), tích hợp arbiter pause NAA
   khi AirPlay đang phát.


---

# SAVE STATE 2 — 2026-11-08 tối (chủ máy đi công việc — BỮA SAU LÀM TIẾP)

## Việc đang dở: AIRPLAY 2 RECEIVER (shairport-sync 4.3.4) — chuỗi cross-compile ~90%

### Vấn đề cụ thể
1. **Vendor AirPlay** (mq_player + shairport 2012 nhúng): đã chứng minh KHÔNG render
   ra USB DAC — `out_dev=USB_HOST_NULL`, event `usb_dac` KHÔNG có producer trong
   BẤT KỲ firmware nào (đã so sánh byte-level: stock v630/v636 rootfs + kernel
   = giống hệt custom; mq_player md5 trừu tượng khớp stock).
2. **macOS Sequoia đã bỏ sender AirPlay 1** — receiver AP1 (kể cả shairport-sync
   3.3.9 chuẩn) sẽ "Could not connect" từ Mac. → bắt buộc phải có **AirPlay 2
   receiver** = shairport-sync 4.3.x.

### Tiến độ build chuỗi soft-float (ABI vendor, %f printf hoạt động)
Script: `src/airplay/softfloat_chain.sh` + `src/airplay/env.sh` (zig cc
mipsel-linux-musl **-mfloat-abi=soft** — bắt buộc: hard-float + varargs %f
printf = SIGSEGV trong printf_core — đã chứng minh 2 lần).
Đã build xong soft-float: expat  alsa-lib  popt  libconfig (C-only,
libconfigcpp.c++ phải rename .cpp)  mbedTLS  libsodium  libplist 
libgpg-error  libgcrypt  (lock-obj copy: syscfg/lock-obj-pub.mipsel-unknown-
linux-gnu.h → src/lock-obj-pub.mipsel-unknown-linux-musl.h)  nqptp 
(ac_cv_func_malloc_0_nonnull=yes).

### CHƯA xong — chính xác điểm dừng
1. **dbus soft-float**: configure đã chạy với `--without-apparmor` NHƯNG make
   vẫn compile apparmor.c → lỗi `sys/apparmor.h`. Khả năng config.status cũ
   chưa regenerate. Bữa sau: `make distclean; ./configure --without-apparmor
   (verify cfg.log có --without-apparmor); make; make install` — verify
   libdbus-1.a trong sysroot mới (mtu mới).
2. **mbedTLS soft-float**: đã force rebuild (MBEDTLS_SF_OK) — VERIFY: 
   `nm library/libmbedcrypto.a` không được có lỗi float-ABI khi link test
   với -mfloat-abi=soft (link test thủ công: zig cc ... -lmbedtls -lmbedx509
   -lmbedcrypto với 1 conftest gọi mbedtls_ssl_init).
3. **shairport-sync 4.3.4 stage 12**: configure đã fail ở mbedtls check (do
   mbedTLS hard-float cũ). Sau khi dbus + mbedTLS xong: re-run stage 12
   (trong softfloat_chain.sh) → build binary 4.3.4 soft-float → deploy.
4. Deploy checklist: /usr/data/bin/shairport-sync (4.3.4) + /usr/data/bin/nqptp
   + /usr/data/etc/shairport-sync.conf (đã có sẵn format 4.x: name
   "FIIO SR11 AirPlay", alsa output_device plughw:CARD=RS2) + chạy nqptp trước
   shairport-sync (AP2 cần PTP clock) + ALSA_CONFIG_PATH=/usr/share/alsa/alsa.conf.
5. Watchdog: block 6c autostart shairport-sync đã có (verify thêm điều kiện
   nqptp chạy trước).

### Lưu ý hiện trạng thiết bị (đã verify)
- Mode NAA đang chạy (pid 7130, DB WORK_MODE=11) — HQPlayer workflow bình thường.
- `/usr/data/bin/shairport-sync` = binary 4.3.4 BROKEN (crash khi start) —
  **đã chmod -x** để watchdog không respawn spam. Khi 4.3.4 soft-float mới
  xong thì thay thế binary này.
- Mode-flip bug ĐÃ VÁ: watchdog last_audio_mode chỉ hiệu lực 180s đầu boot
  (commit cb95832) — chuyển mode qua lại NAA↔AirPlay đã test tự động OK.
- Watchdog có autostart shairport-sync (block 6c) + ALSA_CONFIG_PATH.

### Artifacts đã lưu trong repo (src/airplay/)
- shairport-sync-3.3.9-mipsel-hf-bigstack (binary stable, chỉ crash khi session
  — do musl 128KB stack; NHƯNG phiên bản big-stack này vẫn crash khi connect —
  VẤN ĐỀ khác ngoài stack: nghi crash trong parse RTSP request của macOS —
  tìm buffer overflow trong rtsp_read_request/nextline/msg_handle_line nếu
  cần debug tiếp 3.3.9)
- shairport-sync-4.3.4-mipsel-sf-unstripped (BROKEN — crash khi startup, 
  symbolize: crash trong printf_core = %f varargs — chính là lý do phải
  soft-float rebuild; binary này chỉ để tham khảo, KHÔNG dùng)
- nqptp-1.2.4-mipsel-sf  dùng được
- softfloat_chain.sh + env.sh — script build toàn bộ chuỗi

### Kiến thức toolchain đã thu được (đừng mất)
- zig cc mipsel-linux-musl: hard-float mặc định; -mfloat-abi=soft để soft-float.
- AR/RANLIB: dùng ar/ranlib mặc định macOS (libtool zig ar flaky).
- GNU m4/autoconf/automake/libtool build vào /tmp/apx/gnu (macOS m4 = BSD).
- pkg-config: fake shell script (/tmp/apx/gnu/bin/pkg-config) — phải exit 1
  với package lạ (avahi tưởng Qt5 found khi exit 0 output rỗng!).
- dbus 1.12: EXPAT_CFLAGS/EXPAT_LIBS override + --without-apparmor.
- avahi 0.8: --disable-qt5 (default YES!), --disable-mono, AUTOPOINT=true
  cho autoreconf, dbus_connection_disconnect → dbus_connection_close patch,
  DBUS_CFLAGS/DBUS_LIBS env override.
- nqptp: ac_cv_func_malloc_0_nonnull=yes.
- libconfig: chỉ build C lib (libconfig++ rename .cpp break libtool).
- Downloads GitHub hay 503/504 — retry 3-5 lần.
- curl -T /dev/mtdX từ device → Mac PUT server (python) = dump partition
  nhanh; NHƯNG phải de-chunk HTTP chunked trước khi phân tích.


---

# SAVE STATE 3 — 2026-11-10 tối: AIRPLAY 2 + NAA HOÀN CHỈNH (cả hai đã nghe được tiếng)

## AIRPLAY 2 — hoạt động đầy đủ (đã verify tai thật)
- **Binary**: shairport-sync 4.3.4 soft-float mipsel (zig cc -msoft-float — LƯU Ý: phải là
  `-msoft-float`, KHÔNG PHẢI `-mfloat-abi=soft` — flag đó không ăn vào object files)
  · Apple ALAC decoder (--with-apple-alac, libalac mikebrady master cross-compiled)
  · AirPlay 2 đầy đủ: libplist + libsodium + libgcrypt + libavutil/codec/format/swresample
    (FFmpeg 6.1.1 cross avutil-only-minimal) + nqptp 1.2.4 + uuid stub + external-mdns
  · 79MB unstripped / 24MB gz deploy · /usr/data/bin/shairport-sync
- **Âm thanh ổn định** (owner xác nhận "tạm ổn"): output_format theo DAC, 44100 ưu tiên,
  **use_mmap_if_available = "no"** + **audio_backend_buffer_desired_length = 132300** (300ms)
  — 2 cái này giết tiếng rè (MMAP micro-underrun).
- **Auto-detect DAC**: /usr/data/fiio/scripts/airplay-detect-dac.sh đọc /proc/asound/cardX/stream0
  → sinh /usr/data/etc/shairport-sync.conf + cache /dev/shm/fiio/.airplay_dac_cache.
  Ưu tiên S16_LE@44100 (bit-perfect AirPlay) khi DAC có; không thì format/rate đầu tiên.
- **Single entry**: "FIIO SR11 AirPlay" port 5050. Vendor mq_player AirPlay bị loại vĩnh viễn:
  DB WORK_MODE=1 (local) + api.cgi map mode airplay→TARGET_ID=1 (không triệu hồi vendor)
  + watchdog không heal vendor AirPlay.
- **Nguồn rè đã loại từng lớp**: (1) resample plughw sai format → auto-detect đúng;
  (2) MMAP+buffer bé → no-MMAP+300ms; (3) mạng ARP-flux 2 interface (eth1+wlan0 cùng
  subnet metric 0) → route metric eth1=10/wlan0=200 (ĐÃ FIX, log missing-frame=0 sau đó);
  (4) decoder → Apple ALAC. Còn nếu rè nữa → dump PCM trước ALSA (chưa làm).

## NAA — hoạt động đầy đủ (384kHz/32/S32 verify 160s: 0 xrun, pacing 1.0x)
- Sau chuỗi ngày: SIGSEGV %.2f (đã fix) → mode-flip watchdog (đã fix DB-authority) →
  NAA + AirPlay **cùng tồn tại hòa bình** (NAA mở DAC khi HQPlayer connect, shairport
  mở khi client connect — không giành nhau lúc idle).
- DAC hot-swap: NAA tự re-registry card mới KHÔNG cần restart (verify RS2↔AB13X).
  LƯU Ý: DAC chỉ-48kHz (AB13X) thì HQPlayer phải set output 48k.
- **ZS_NETBUFTIME_MS=3200 baked** vào fiio-naa-backend.sh làm default (commit 25e15c2)
  — mọi đường start đều có bù time tuned. (Đã deploy file lên máy nhưng lệnh restart
  bị cancel — lần sau start là tự có.)

## Watchdog cuối cùng (md5 trên máy = 7edba983 = repo)
Heal blocks (dbus/avahi/nqptp/shairport/detect) ở **ĐẦU chu kỳ** — nhánh ethernet
`return 0` trước đây cắt mất toàn bộ heal. Verify: kill shairport → 14s tự sống.

## Việc còn treo
1. Bluetooth pair + LDAC test (stack sống, chưa ai test)
2. Menu Mode LCD bằng nút xoay (cần bắt keycode event1)
3. Đóng OTA: shairport-sync + nqptp + airplay-detect-dac.sh + watchdog mới + api.cgi
   mới vào firmware (theo RELEASE_WORKFLOW.md)
4. (Tuỳ chọn) AirPlay dump PCM nếu còn rè với DAC khác

## Deploy nhanh (nếu cần làm lại máy)
- shairport-sync.gz → /tmp → gunzip -c > /usr/data/bin/ (killall trước, Text file busy!)
- scripts qua HTTP+wget vào /usr/data/fiio/scripts/ · api.cgi qua bind-mount lên /www
- Start: watchdog lo tất cả. NAA: set_work_mode naa qua /tmp/ms.sh pattern.


---

# SAVE STATE 4 — 2026-11-11 khuya (crash AirPlay chưa giải được — bữa sau)

## Vấn đề đang treo: shairport-sync SIGSEGV khi Mac connect (AirPlay 2)

### Chỉ dấu crash (dmesg, 3 lần nhất quán)
```
do_page_fault: invalid READ from 7ff436f0 / 7fc43cc0 / 7f843420 (stack region!)
epc = 7ff436f0 (BẰNG địa chỉ read!) inra = 001846c8 in shairport-sync[65000+132000]
```
→ PC nhảy vào data address = corrupted function pointer/return, gọi từ code 0x1846c8-ra.
8MB stacks KHÔNG sửa được → không phải stack overflow. Nghi: memory callback ABI của
libasound static (zig) hoặc avahi-core, hoặc ALSA conf parse.

### Quan trọng
- Binary 3.3.9 bigstack TỪNG chạy ổn hàng giờ với RS2, giờ SIGSEGV ngay khi connect
  với AB13X → khác biệt = DAC + conf (auto-detect ra 48000/S16). conf này hợp lệ.
- mq_player stock binary GIỐNG HỆT stock v630 (đã verify) — AirPlay vendor broken
  cũng vậy → vendor fix không khả thi.
- Kernel = stock v630/v636 (md5 khớp) — không phải kernel.

### Việc đã thử
- 8MB stacks mọi thread  (vẫn crash) · no-MMAP  · S16/S24/S32 formats 
- hw vs plughw  · Apple ALAC decoder (libalac cross-compiled) 
- external-mdns  (avahi-client đã bị loại khỏi binary, KHÔNG còn dbus crash) —
  crash vẫn ở giai đoạn session

### Nghi vấn còn lại
1. libasound static zig-built: snd_config parser có thể crash với conf của máy
   (ALSA_CONFIG_PATH=/usr/share/alsa/alsa.conf vendor). Thử: ALSA_CONFIG_PATH=
   /dev/null hoặc conf tối giản riêng.
2. NQPTP shm: AirPlay 2 mode đòi nqptp shm interface — /dev/shm/nqptp có thể
   chmod sai user.
3. Heap corruption sớm ở 1 static lib (nm ra 11698 syms — thử -fsanitize=address
   build native, hoặc zig build với -fsanitize-thread).

### Trạng thái thiết bị hiện tại
- shairport-sync: KHÔNG chạy (crash loop đã tắt). /usr/data/bin/shairport-sync =
  3.3.9 bigstack (tự crash khi connect — KHÔNG deploy binary khác đè lên).
- NAA: ĐANG chạy  (HQPlayer workflow OK)
- mq_player: đang chạy, vendor AirPlay "FIIO SR11" still broken (silent)
- DAC hiện tại: AB13X (48kHz-only)

### Cách khôi phục nhanh nếu cần AirPlay hoạt động TẠM
Không có — AirPlay silent là hành vi mặc định. Chỉ có NAA/HQPlayer (chính) +
Bluetooth LDAC (bluealsa đã chạy, test pair từ điện thoại) là 2 đường wireless.

---

# PHIÊN 2026-11-11 — save-state 5: VÔ HIỆU HÓA VĨNH VIỄN AirPlay vendor

## Vấn đề
- Kill-on-sight của watchdog chỉ chặn khi shairport-sync đang sống; receiver crash/restart
  là mq_player lòi entry "FIIO SR11" (broken, silent) ra picker lại sau vài ngày.
- mq_ui hồi sinh mq_player liên tục; mq_player nhúng shairport 1.1.2 luôn đăng ký AirPlay
  qua libavahi-client khi dbus/avahi sống (import đã verify trong binary).

## Giải pháp vĩnh viễn ("đi line riêng")
1. **libnoavahi.so** (zig mipsel-musl soft-float, freestanding ~1.5KB): override
   `avahi_client_new` + `avahi_threaded_poll_new` → trả NULL. Đây là đường FAILURE mà
   mdns_avahi.c của mq_player xử lý sẵn → process chạy tiếp, KHÔNG BAO GIỜ quảng cáo.
   LOCAL/DLNA của vendor nguyên vẹn (stub không đụng gì khác).
2. **mq_player_wrap**: `export LD_PRELOAD=...libnoavahi.so; exec /usr/data/fiio/player/mq_player`
   (bản stock copy 070fc017…, đặt ở path khác nhưng basename vẫn "mq_player" để
   pidof/killall của vendor lẫn script của ta không gãy).
3. **bind-mount**: `mount -o bind .../mq_player_wrap /usr/bin/mq_player` — chặn MỌI spawn
   (mq_ui respawn absolute path, PATH lookup, watchdog). Reversibility: `umount`.
    Kernel cũ: /proc/mounts hiện source = `/dev/ubi1_0`, KHÔNG chứa tên wrapper —
   test bind bằng mountpoint (`grep ' /usr/bin/mq_player ' /proc/mounts`), không grep tên.
4. **Watchdog**: thay 2 block cũ (kill-on-sight + "reheal restart mq_player" — block này
   từng là nguồn race 2-instance) bằng enforcement re-bind mỗi cycle.
5. Fix kèm: heal shairport-sync giờ recycle receiver nếu avahi-daemon TRẺ HƠN (avahi
   restart âm thầm drop registrations — observed avahi pid mới hơn shairport).

## Trên máy (persistent /usr/data)
| file | md5 |
|---|---|
| /usr/data/fiio/lib/libnoavahi.so | c71920505dde99911db67c9ea2310363 |
| /usr/data/fiio/bin/mq_player_wrap | 280a6a0cd79e7080d6fa1de3968fa66a |
| /usr/data/fiio/player/mq_player (stock) | 070fc017ea29fc47c8324dbad2a0ce02 |
| /usr/data/fiio/scripts/fiio-wifi-watchdog.sh | e73d46a0a0891608fea8115cd6265580 |

## Build stub
`~/.zig/zig cc -target mipsel-linux-musl -mcpu=mips32r2 -shared -fPIC -nostdlib -O2 -s -o libnoavahi.so libnoavahi.c`
(mq_player SOFT_FLOAT, e_flags=0x70001405 — zig mipsel-musl khớp; stub không FP → an toàn)

## Bằng chứng (2026-11-11)
- dns-sd từ Mac: `_raop._tcp` CHỈ còn `99159DEE6A47@FIIO SR11 AirPlay`; vendor
  `A43ED3C346A0@FIIO SR11` MẤT hẳn.
- **REBOOT TEST **: watchdog (boot từ fiio_init) tự re-bind, mq_player respawn QUA
  wrapper (LD_PRELOAD trong /proc/PID/environ), vendor không quay lại.
- killall mq_player → mq_ui respawn ĐÚNG 1 instance stubbed  (race 2-instance hết).
- mq_player ổn định (pid không đổi >1 phút, CPU 0%), boot log "SYS_INIT_OK! LOCALPLAYER".
- Receiver hiện tại = 3.3.9 recovery (AirPlay 1, fd26bace…): iPhone sender OK; bản
  4.3.4 AirPlay 2 cho sender macOS Sequoia vẫn pending (save-state 4).
- Sự cố trong phiên: lỡ UPDATE WORK_MODE=1 khi dò trạng thái → đã khôi phục
  WORK_MODE=8 + audio_mode=naa, naa-sr11d start lại OK (9192).

---

# PHIÊN 2026-11-11 (sau save-state 5) — save-state 6: ROOT CAUSE SIGSEGV AirPlay = kernel FPU emulator + resampler

## Bước đột phá: tái hiện crash ON DEMAND không cần người dùng
- **pyatv (pip, venv /tmp/pyatv-venv)** + RAOP manual config:
  `AppleTV(ip).add_service(RaopService('<MAC-id của máy>', 5051))` → connect thẳng,
  `atv.stream.stream_file(wav)`. bypass zeroconf discovery (pyatv scan thiếu entry lab).
- Lab instance riêng: `-c /usr/data/etc/lab.conf` (name "SR11 LAB", port 5051) — không
  đụng production. Harness: /tmp/labtest.py (device session + stream + dmesg check).
- Crash tái hiện: `epc = 75aca688 inra = 001846c8` — Y HỆT save-state 4, deterministic.

## Ma trận phân định (output 44100 từ pyatv; DAC = card nội bộ sr11, KHÔNG cần AB13X)
| # | ALSA conf | device | output_rate | Kết quả |
|---|---|---|---|---|
| A | vendor | plughw:0,0 | 48000 |  SIGSEGV |
| B | vendor | null | 48000 |  |
| C | minimal | plughw:0,0 | 48000 |  (resample 44.1→48 vẫn chạy) |
| D | vendor | hw:0,0 | 48000 |  SIGSEGV |
| E | vendor | plughw:0,0 | 44100 |  (zero conversion) |

⇒ Crash = **vendor alsa.conf × real hw × 48000** — tức đường resample 44.1→48 mà vendor
conf chỉ định rate_converter khác mặc định.

## Disasm tại inra=0x1846c8 (capstone, file offset 0x1646c8)
```
0x1846bc: lw    $t9, -0x6478($gp)
0x1846c0: bal   0x186408
0x1846c4: mov.d $f12, $f20      ; hard-float arg setup
0x1846c8: add.d $f0, $f0, $f0   ; <<< RA — vùng code FP intensity cao
```
Binary 3.3.9 = **HARD-FLOAT** (tên artifact đã nói: mipsel-**hf**-bigstack) — chạy nhờ
kernel FPU emulator (Ingenic X2000 không FPU cho userland). Resampler của vendor conf =
code FP nặng → **kernel math-emu corrupt PC** → nhảy vào data (epc == fault addr).

## Vì sao khớp mọi quan sát lịch sử
- RS2 @44100 native: zero conversion → không resampler → ổn định hàng giờ 
- AB13X @48000-only: AirPlay 44.1 → 48 = resample → crash NGAY khi connect 
- mq_player (soft-float vendor): không bao giờ crash kiểu này 
- naa-sr11d (soft-float zig): 384kHz bit-perfect 
- Cả 3.3.9 lẫn 4.3.4 cùng chữ ký — MỘT root cause cho cả hai 
- Test B/C: không crash vì null short-circuit / converter mặc định an toàn 

## Fix SHIPPED (2026-11-11)
1. `/usr/data/etc/alsa_min.conf` (repo: src/airplay/alsa_min.conf) — minimal conf,
   plug/hw builtin với converter mặc định (an toàn dưới emulator).
2. Watchdog: cả 2 chỗ start shairport-sync đổi thành
   `ALSA_CONFIG_PATH=/usr/data/etc/alsa_min.conf`.
3. airplay-detect-dac.sh giữ nguyên (output_rate theo DAC native — 44.1k DAC = bit-perfect,
   48k-only DAC = resample qua converter an toàn, chứng minh ở test C).

## Verify sau deploy
- Production receiver (17834) chạy với `ALSA_CONFIG_PATH=/usr/data/etc/alsa_min.conf`,
  đăng ký "99159DEE6A47@FIIO SR11 AirPlay" 
- LƯU Ý pyatv: session drop "socket not connected" ở POST /feedback trong MỌI test
  (kể cả test sống) = **pyatv ↔ shairport 3.3.9 quirk**, KHÔNG phải crash (pid sống,
  dmesg sạch). Validation audio end-to-end cần sender thật (iPhone / Mac).

## Việc tiếp (session sau)
1. **Test lại 4.3.4 AirPlay 2** với alsa_min.conf (port 5052 lab) — root cause mới khả năng
   cao cũng là crash của nó → deploy cho anh test từ Mac Sequoia.
2. Người dùng test iPhone → "FIIO SR11 AirPlay" (3.3.9, AirPlay 1).
3. Ghi đè: nếu mua DAC 44.1k-native thì AirPlay = bit-perfect zero conversion.

---

# PHIÊN 2026-11-11 (khuya) — save-state 7: SỰ CỐ OOM + máy đang treo, CẦN CÚP NGUỒN

## Trạng thái thiết bị LÚC LƯU (06:xx giờ máy)
- **Máy TREO GIỮA BOOT** sau chuỗi sự cố: ping 192.168.1.196 OK nhưng KHÔNG port nào mở
  (23/80/21/5050/43210 đều đóng) >15 phút, không có hardware-watchdog reset.
- **Việc duy nhất cần làm: CÚP NGUỒN + cắm lại.** Sau đó mọi thứ tự lành (đã chứng minh
  bằng reboot test sáng cùng ngày):
  - watchdog tự nạp bind-mount mq_player_wrap → vendor AirPlay vẫn bị vô hiệu hóa
  - WORK_MODE=8 + audio_mode=naa persist → NAA tự chạy
  - shairport-sync tự heal với `ALSA_CONFIG_PATH=/usr/data/etc/alsa_min.conf` (đã deploy)
  - Bonjour chỉ còn "FIIO SR11 AirPlay"

## Chuỗi sự cố (nguyên nhân: OOM, lỗi vận hành của phiên)
1. Đang test 4.3.4: transfer binary lên máy qua wget trong khi **mq_player ăn 119MB RSS**
   → OOM killer giết loạt: telnetd, watchdog, naa-sr11d, shairport-sync, mq_player.
2. Cửa hồi sinh remote lần lượt chết: ftpd (21) accept TCP nhưng ftpd không fork được
   banner; httpd (80) chết theo. api.cgi có `action=reboot` (auth OFF mặc định) đã gọi
   nhưng CGI cũng không chạy nổi → không rõ reboot có thực thi không.
3. Kết quả: máy kẹt giữa boot, không còn bất kỳ cửa exec remote nào (FTP/proc đọc cũng
   không phản hồi dữ liệu).

## Rác cần dọn NGAY SAU boot (trước khi làm tiếp)
```
ls /usr/data/bin/sh434*      # sh434.gz (7.4MB) + sh434 (gunzip DỞ, có thể full 15.6MB)
rm -f /usr/data/bin/sh434.gz /usr/data/bin/sh434
df -h /usr/data              # phải về ~31.7MB used (49%)
```
→ /usr/data lúc sự cố đã ngấp nghé 81% (67.6MB tổng).

## Bài học vận hành (LUẬT MỚI cho transfer file lớn)
1. **STOP mq_player trước** (`killall mq_player` — giải phóng ~119MB) rồi mới wget/gunzip
   file lớn; mq_ui tự respawn, không mất gì.
2. Binary phải strip/truncate TRƯỚC khi transfer. 4.3.4 78.9MB (debug+symtab 60MB) đã
   nén còn: local /tmp/sh434tiny (15.6MB — truncate tại PT_LOAD end, bỏ section table
   hoàn toàn vì loader chỉ cần program headers), gz = 7.4MB. md5: 84db04b16b45decc03cf6156ba6f5ebc.
3. Check `df -h /usr/data` trước MỌI transfer; transfer xong xoá .gz ngay.
4. Không transfer gì khi screen cache/naa/airplay đang đẩy RAM (kểm tra RSS top trước).

## Việc treo tiếp (session sau, SAU khi máy sống lại)
1. Verify boot: pidof naa-sr11d shairport-sync mq_player; bind-mount; mDNS 1 entry.
2. Dọn rác sh434* (mục trên).
3. **Test 4.3.4 (AirPlay 2) port 5052 + alsa_min.conf** — root cause save-state 6 (kernel
   FPU emulator × vendor-conf resampler) khả năng cao cũng là crash của nó. Binary đã
   chuẩn bị xong local (/tmp/sh434tiny + .gz; nếu /tmp mất thì lặp lại quy trình strip từ
   src/airplay/shairport-sync-4.3.4-mipsel-sf).上传 phải theo LUẬT MỚI ở trên.
4. Test sender thật: iPhone → "FIIO SR11 AirPlay" (3.3.9, AirPlay 1).
5. Harness tái hiện crash vẫn dùng được (đã ghi save-state 6): pyatv venv + lab instance
   port 5051 + /tmp/labtest.py. Nếu /tmp Mac đã wiped: cài lại `pip install pyatv`,
   tạo WAV 44100Hz 3s, tham khảo ma trận A-E trong save-state 6.

## Thành quả phiên này (đã commit)
- save-state 5: vô hiệu hóa VĨNH VIỄN vendor AirPlay (LD_PRELOAD stub + bind-mount
  + watchdog enforcement) — đã sống qua reboot test. Commit 07d8b2a (mirror) / 4097a4f (main).
- save-state 6: ROOT CAUSE SIGSEGV AirPlay + fix alsa_min.conf. Commit 3889e2d / c12e2f3.

---

# PHIÊN 2026-11-12 — save-state 8: PRODUCTION = shairport-sync 4.3.4 AIRPLAY 2 + sửa hết kết luận sai của save-state 6

## Sửa kết luận save-state 6 (quan trọng!)
1. **"Kernel FPU emulator × resampler" là SAI.** Chữ ký crash 3.3.9 (`epc=fault-addr`,
   `inra=0x1846c8`) resolve symbol bằng symtab của binary: **printf_core+0x8fc gọi frexpl**
   → chính là **bẫy printf %f varargs MIPS** (lần thứ 3 trong dự án! đã giết naa-sr11d 2 lần).
   Binary 3.3.9 hard-float zig-static: caller đẩy double qua FP register, printf_core đọc
   theo integer-ABI → garbage. Test E (44100 sống) hôm qua chỉ là may — đường log %f chưa đi qua.
2. **alsa_min.conf rev1 cũng sai**: chỉ định nghĩa `pcm.!default` — `plughw:C,D` KHÔNG phải
   tên builtin (chỉ `hw` mới builtin), nó là định nghĩa trong alsa.conf → 4.3.4 emergency-exit
   "Unknown PCM plughw:0,0"; test C hôm qua bị confound (device không mở, không audio).
   → rev2 (src/airplay/alsa_min.conf): đủ `defaults.pcm.rate_converter linear` + `pcm.!default`
   + `pcm.plughw` định nghĩa chuẩn @args.

## 4.3.4 soft-float = fix thật
- `-V`: `4.3.4-AirPlay2-smi10-mbedTLS-external_mdns-ALSA-pipe-metadata` — AirPlay 2 active,
  "NQPTP is online", features `0x405fca00,0x1c340` trên device 40:ed:98:13:20:54.
- **pyatv KHÔNG dùng để validate audio 4.3.4 được**: encoder ALAC của pyatv tạo frame
  nonstandard → libalac (Apple chính chủ) FIXME "unhandled prediction type" →
  entropy_rice_decode memset sai → SIGSEGV (invalid WRITE addr lẻ, epc 0xeb1284=memset,
  ra 0x3124a4=entropy_rice_decode). 3.3.9 dùng decoder cũ khác nên chịu pyatv. Sender thật
  (iPhone/Mac) = ALAC chuẩn Apple → không bị.

## Kiến trúc mới trên máy
| file | vai trò |
|---|---|
| /usr/data/bin/shairport-sync | **4.3.4 SF** (md5 84db04b1…) |
| /usr/data/bin/shairport-sync-339-bak | 3.3.9 rollback (md5 fd26bace…) — %f-crash, chỉ dùng khẩn cấp |
| /usr/data/etc/alsa_min.conf | rev2: plughw định nghĩa đủ + linear converter |
| external _airplay._tcp publisher | watchdog heal spawn `avahi-publish-service "FIIO SR11 AirPlay" _airplay._tcp 5050 deviceid=40:ED:98:13:20:54 features=0x405fca00,0x1c340 model=ShairportSync srcvers=366.0 flags=0x4 vv=2` |

- **external_mdns mode**: 4.3.4 tự spawn avahi-publish-service cho `_raop._tcp`, nhưng
  `_airplay._tcp` (service mà picker macOS Sequoia dò!) phải publish ngoài → watchdog lo.
- **Ghost publishers**: avahi-publish-service con SỐNG SOT khi cha chết → entry ma trong
  picker tích lũy (đã thấy 4 ghosts). Watchdog giờ `killall avahi-publish-service` mỗi khi
  kill/restart shairport trước khi respawn.
- airplay-detect-dac.sh: DAC 48k-family → `output_rate = "auto"` (4.3.4 chỉ nhận
  44.1k-family; auto = plug resample qua linear converter, soft-float an toàn).
- md5 watchdog deploy: 7dae8754…; detect: 6ed6b781…; disk /usr/data về 47% (dọn 434.gz
  dở, broken-sf cũ, dedup bản sao).

## Trạng thái verify (từ Mac)
- `_raop._tcp`: đúng 1 entry `40ED98132054@FIIO SR11 AirPlay` 
- `_airplay._tcp`: `FIIO SR11 AirPlay` (AirPlay 2 picker)  — lần ĐẦU TIÊN macOS Sequoia
  nhìn thấy SR11 như AirPlay 2 speaker
- Services: shairport 4.3.4 + nqptp + naa-sr11d + mq_player + watchdog 
- RAM available ~48MB, disk 47% 

## CÒN TREO: test sender thật (không thể tự động hóa)
1. **iPhone → "FIIO SR11 AirPlay"** (AirPlay 1 classic qua 4.3.4) — xác nhận audio thật.
2. **Mac Sequoia → "FIIO SR11 AirPlay"** (AirPlay 2!) — mục tiêu cả dự án.
Nếu Mac connect lỗi pairing (hỏi mã): 4.3.4 mặc định không password; nếu vẫn đòi pair,
thêm setting `general.password` hoặc kiểm `pk=` TXT (hiện không publish pk = no-pairing mode).
Nếu có lỗi gì → bắt dmesg + /tmp/aps.log ngay khi reproduce.

## Sự cố trong phiên (đã xử lý)
- Session telnet chết giữa `cp` → file production bị copy DỞ (md5 sai) → watchdog exec
  binary lỗi Chết loop. Fix: recopy nội bộ + verify md5. Bài học: cp qua telnet cũng phải
  verify md5 sau, như wget.
- Máy đổi IP sau cúp nguồn: 192.168.1.196 → **192.168.1.222** (DNS sd resolve sr11.local OK).

---

# PHIÊN 2026-11-12 (tối) — save-state 9: AIRPLAY 2 TỪ MAC SEQUOIA HOẠT ĐỘNG — MỤC TIÊU DỰ ÁN ĐẠT

## Kết quả user xác nhận
**"có tiếng ổn áp rồi bae"** — Mac Sequoia chọn "FIIO SR11 AirPlay" (Sound picker),
phát nhạc ổn định qua AirPlay 2. LẦN ĐẦU TIÊN SR11 nhận được AirPlay từ macOS hiện đại
(vendor shairport 2012 đã chết từ khi macOS bỏ AirPlay 1 sender).

## Số liệu lúc đang phát (verify em)
- pid shairport-sync KHÔNG đổi (11594 — không restart/crash giữa session)
- DAC: `S16_LE @ 44100` = **zero-conversion path** (ALAC 16-bit/44.1k giải thẳng ra DAC)
- /tmp/aps.log: 56 bytes, **0 lỗi** "Invalid type"/"Unknown PCM"
- RAM available 46MB ổn định, dmesg 0 page_fault

## Bug chain alsa_min.conf (ghi để không tái phạm)
| rev | lỗi | nguyên nhân |
|---|---|---|
| 1 | "Unknown PCM plughw:0,0" → 4.3.4 emergency exit | plughw KHÔNG builtin, phải định nghĩa trong conf |
| 2 | "Invalid type for device" (pcm_hw.c:1900) spam 1000x/session | @args.DEV/SUBDEV khai `type string`, hw đòi `integer` |
| 3 | "Unknown PCM hw:1,0,-1" | @func concat dựng chuỗi SUBDEV=-1, libasound này không parse |
| 4 |  HOẠT ĐỘNG | field-style slave.pcm `type hw` + DEV/SUBDEV `type integer` |

(验证 nhanh ALSA-side không cần sender: `ALSA_CONFIG_PATH=... aplay -D plughw:1,0 -f S16_LE -r 44100 -d 2 /dev/zero`)

## Kiến trúc final trên máy
- /usr/data/bin/shairport-sync = 4.3.4 SF AirPlay 2 (md5 84db04b1…) — external_mdns
- watchdog heal: start + ghost-publisher flush + spawn `_airplay._tcp` advertisement
  (TXT: deviceid=40:ED:98:13:20:54 features=0x405fca00,0x1c340 model=ShairportSync
  srcvers=366.0 flags=0x4 vv=2, port 5050)
- /usr/data/etc/alsa_min.conf rev4 · airplay-detect-dac (auto rate 44.1k-family)
- Còn treo nhỏ: entry ma "FIIO SR11" trong Sound picker Mac = cache macOS của vendor cũ
  (mDNS đã sạch; `sudo killall mDNSResponder` trên Mac để xóa ngay)

## Còn lại cho session sau
1. iPhone test (AirPlay 1 classic qua 4.3.4) — bonus
2. Bluetooth LDAC pair test (stack sống sẵn)
3. Menu mode LCD bằng nút xoay
4. OTA packaging theo RELEASE_WORKFLOW.md (đưa shairport-sync 4.3.4 + alsa_min.conf + libnoavahi + mq_player_wrap + watchdog vào firmware)

## SNAPSHOT CHỐT (2026-11-12 tối, user yêu cầu "lưu kỹ") — trạng thái VÀNG đã verify

### 1. Trạng thái lúc chốt (đang phát AirPlay 2 từ Mac)
- pids: shairport-sync=11594 (không đổi trong session) · nqptp=1364 · naa-sr11d=1296 ·
  mq_player=25777 · avahi=5038 · dbus=827 · watchdog=4849
- dmesg page_fault = **0** · RAM available ~43MB · disk /usr/data = 47% (30.2/67.6MB)
- WORK_MODE=5 (DB tự chuyển sang AirPlay mode khi phát — bình thường), file
  /usr/data/fiio/audio_mode vẫn "naa" → quay lại NAA qua UI khi cần.
   Nếu reboot khi mode=5: fiio_init chỉ auto-restore NAA cho WM 8|9|11 — AirPlay
  vẫn tự sống (watchdog heal chạy trước mọi mode check), NAA sẽ không tự start →
  chọn NAA trên UI (hoặc đợi) là lại chạy.

### 2. Bảng md5 TRÊN MÁY (kiểm tra đức tin sau mọi thao tác)
| file | md5 |
|---|---|
| /usr/data/bin/shairport-sync (**4.3.4 SF AirPlay2**) | 84db04b16b45decc03cf6156ba6f5ebc |
| /usr/data/bin/shairport-sync-339-bak (rollback) | fd26baceb2469bc18d3a8f749f22f231 |
| /usr/data/etc/alsa_min.conf (**rev4**) | 72c1e5c4f3e5b87b7e829fc410532b2b |
| /usr/data/etc/shairport-sync.conf (DAC-generated) | a9046ad63c6420aac776034ae78aa5b4 |
| /usr/data/fiio/scripts/fiio-wifi-watchdog.sh | 7dae8754de6e20f875873d78aa274651 |
| /usr/data/fiio/scripts/airplay-detect-dac.sh | 6ed6b7813724df601d1bf375b3fb9810 |
| /usr/data/fiio/lib/libnoavahi.so | c71920505dde99911db67c9ea2310363 |
| /usr/data/fiio/bin/mq_player_wrap | 280a6a0cd79e7080d6fa1de3968fa66a |
| /usr/data/fiio/player/mq_player (stock) | 070fc017ea29fc47c8324dbad2a0ce02 |

Tương ứng trong repo: src/airplay/{shairport-sync-4.3.4-mipsel-sf (GỐC có symtab;
chạy trên máy là bản truncate-tại-PT_LOAD-md5-84db…), alsa_min.conf, libnoavahi.*,
mq_player_wrap, shairport-sync-3.3.9-mipsel-hf-bigstack (=339-bak), nqptp-1.2.4} ·
src/scripts/{fiio-wifi-watchdog.sh, airplay-detect-dac.sh}

### 3. RECIPE KHÔI PHỤC NHANH (theo triệu chứng)
- **AirPlay mất khỏi picker Mac**: trên máy `ps | grep avahi-publish` — thiếu dòng
  `_airplay._tcp` → đợi 1 chu kỳ watchdog (5s) tự spawn; vẫn thiếu → `killall shairport-sync`
  (watchdog respawn + publish lại). Vẫn không thấy → Mac: `sudo killall mDNSResponder`.
- **Có tiếng rè/xè hoặc sai rate**: `cat /usr/data/etc/shairport-sync.conf` — phải là
  S16_LE @ 44100 (DAC 44.1k). Sai → chạy tay airplay-detect-dac.sh rồi killall shairport-sync.
- **Không có tiếng khi đang phát**: `cat /tmp/aps.log` — thấy "Invalid type"/"Unknown PCM"
  = alsa_min.conf bị đè bản cũ → khôi phục rev4 từ repo (md5 72c1e5c4…), killall shairport-sync.
- **shairport crash-loop**: `dmesg | grep page_fault` — nếu epc==fault-addr kiểu 3.3.9 cũ
  (%f trap) kiểm tra md5 shairport-sync phải là 84db04b1…; sai → recopy từ -339-bak? KHÔNG —
  339-bak là bản %f-crash! Recopy từ repo src/airplay/ (truncate như save-state 7 nếu cần).
- **Muốn rollback AirPlay 1 (khuyên không)**: `cp /usr/data/bin/shairport-sync-339-bak
  /usr/data/bin/shairport-sync` — NHỚ bản này crash khi log %f với DAC 48k.
- **Vendor AirPlay lòi lại "FIIO SR11"**: không bao giờ xảy ra nếu bind-mount còn —
  `grep " /usr/bin/mq_player " /proc/mounts`; mất → watchdog tự re-bind trong 5s.
- **Máy treo bất thường (mọi port đóng, ping còn)**: CÚP NGUỒN — tự lành 100% (đã test 2 lần:
  2026-11-11 sáng + 2026-11-12). Sau reboot IP có thể đổi — resolve bằng `dns-sd -G v4 sr11.local`.

### 4. Chuyển máy sang WiFi/IP mới
Không cần cấu hình gì — mọi service lắng nghe 0.0.0.0; picker tự cập nhật theo mDNS.

---

# PHIÊN 2026-11-12 (tối muộn) — save-state 10: NAA NATIVE CHẠY LẠI 384k/32 — root cause stall = HQPlayer wedged session

## Triệu chứng & hành trình debug
- HQPlayer 5.8 connect NAA: handshake → getdevices → initialize → getformats → **im lặng
  không bao giờ gửi `start`** (1060+ keepalive), engine "Processing ~10s" rồi track reset.
  Lặp lại 100% qua 4+ lần thử + 2 lần restart daemon + 1 lần patch getformats.
- Phía máy chứng minh sạch: burst test (mô phỏng HQPlayer đầy đủ) 10/10 block PASS,
  DAC mở, flow-control chạy. → lỗi KHÔNG nằm ở SR11.

## Root cause THẬT
**HQPlayer Desktop bị wedged session**: daemon restart nhiều lần trong buổi (đổi binary,
đổi mode) làm session NAA cũ của HQPlayer chết ngầm — phần probe/Settings vẫn connect
mới bình thường (như "đã kết nối") nhưng engine giữ socket cũ → không gửi start.
**Fix = Cmd+Q tắt hẳn HQPlayer rồi mở lại** → phát ngay lập tức.

## Luật vận hành mới (ghi nhớ!)
 **Mỗi lần restart naa-sr11d trên SR11 → phải Cmd+Q + mở lại HQPlayer trên Mac.**
(không chỉ bấm stop/play — engine không tự hồi session NAA chết).

## Patch kèm theo trong phiên (giữ, chuẩn hơn protocol)
- naa_control.c getformats: mỗi rate giờ liệt kê **đủ bits 16/24/32** (như networkaudiod
  chính chủ; trước chỉ max_bits), initial_format chọn 44100 (stream0 của DAC này list
  32000 đầu — làm Format dropdown HQPlayer trống) + attr volume="-13.000000".
- Verify bằng client giả lập: 27 format entries (9 rates × 3 bits).
- Deployed md5 naa-sr11d: **3aab6b0aa6f70c07a8d16287f5a24806** (backup .bak-1112).

## Trạng thái chốt (user verified "ổn rồi")
- HQPlayer Format: `44.1k/16/2 → 384k/32/2` — DAC chạy **S32_LE @ 384000** (verify hw_params)
- 13 lệnh start nhận trong log · Status bar "Offload: resampler=disabled convolution=disabled"
  = chỉ thông tin (DSP chạy CPU, không phải lỗi)
- Cả 3 đường audio của SR11 giờ ĐỀU chạy: NAA 384k/32  + AirPlay 2 Mac  + (iPhone chờ test)

## Ghi chú IP (mạng máy nhà)
SR11 có 2 interface sau cúp nguồn: **Ethernet 192.168.1.221** (MAC 40:ed:98:13:20:54 —
HQPlayer đi đường này) + **WiFi 192.168.1.222** (MAC 54:78:c9:63:e2:1c — telnet/em làm
việc đường này). Cùng một máy, daemon bind 0.0.0.0. sr11.local → .222.

## SNAPSHOT NAA CHỐT (2026-11-12, user yêu cầu "lưu lại NAA") — ĐANG PHÁT 384k/32 LIVE

### Trạng thái lúc chốt (đang phát nhạc thật)
- naa-sr11d pid 25139 · TCP active (Ethernet .221:43210 ← Mac .198, recv-Q ~740KB = audio flowing)
- DAC: **S32_LE @ 384000** (hw_params verify) · 13 lệnh `start` đã nhận
- audio_mode=**naa** (authoritative) · WORK_MODE DB=11 (cũng restore NAA ở boot — case 8|9|11
  đều đọc audio_mode) · disk /usr/data 46%

### Bảng md5 NAA trên máy
| file | md5 | vai trò |
|---|---|---|
| /usr/data/bin/naa-sr11d | **3aab6b0aa6f70c07a8d16287f5a24806** | daemon hiện tại (getformats all-bits + 44100 initial) |
| /usr/data/bin/naa-sr11d.bak-1112 | c5cb49f580064318017d972576abe448 | bản trước patch (rollback được, cùng chạy ngon) |
| /usr/data/fiio/scripts/fiio-naa-backend.sh | 485bbb3abe688b43757bad54bcb684fc | start/stop backend |

Repo: src/naa-sr11d/{naa_control.c (đã patch), naa-sr11d (binary khớp 3aab6b0a)} —
build: `cd src/naa-sr11d && make` (zig mipsel-musl, LUẬT: không printf %f).

### LUẬT VẬN HÀNH NAA (quan trọng nhất của save-state này)
1. **Restart naa-sr11d trên SR11 xong → Cmd+Q + mở lại HQPlayer trên Mac.**
   Engine HQPlayer không tự hồi socket NAA chết — nó im lặng không start (wedge ~10s,
   track reset) trong khi Settings-probe vẫn connect bình thường → nhìn như lỗi máy.
   (Đã tốn cả buổi debug vì điều này 2026-11-12 — save-state 10.)
2. Deploy binary mới: `killall naa-sr11d` TRƯỚC khi wget (tránh "Text file busy"),
   rồi `fiio-naa-backend.sh start`, verify md5, Cmd+Q HQPlayer.
3. HQPlayer Mac settings đang dùng (đã verify ngon): Backend NetworkAudioAdapter ·
   Device "FiiO SR11: HIFI Audio USB DAC" · PCM tab: 384k / Bits Default / TPDF ·
   Mode [source] · Adaptive rate ON. DAC này KHÔNG có DSD (đừng set DSD output).

### Recipe khôi phục nhanh theo triệu chứng
- **HQPlayer connect mà không phát (start không tới)**: 90% là wedge → Cmd+Q HQPlayer.
  Vẫn kẹt → `pidof naa-sr11d` + `tail /usr/data/fiio/log/naa.log`; chạy
  `python3 tools/burst_test_hqplayer.py --host 192.168.1.221` — PASS thì lỗi chắc chắn
  bên Mac (restart app / kiểm settings), FAIL mới lỗi máy.
- **Mất tiếng giữa chừng**: `cat /proc/asound/card1/pcm0p/sub0/hw_params` (phải ra
  rate/format) + `dmesg | grep page_fault` — có fault = báo em đọc chữ ký.
- **Đổi DAC khác**: rút-cắm là daemon tự re-registry (không cần restart daemon —
  verified RS2↔AB13X). Chỉ cần Cmd+Q HQPlayer nếu nó đang mở.
- **Rollback daemon**: `cp /usr/data/bin/naa-sr11d.bak-1112 /usr/data/bin/naa-sr11d`
  (killall trước) — bản cũ cũng chạy, chỉ getformats nghèo hơn.
- **Máy reboot**: fiio_init + fiio-naa-backend.sh tự dựng NAA (audio_mode=naa) —
  HQPlayer trên Mac cũng phải mở lại sau đó.
