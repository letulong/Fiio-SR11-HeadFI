#!/usr/bin/env python3
# =============================================================================
# FiiO SR11 ZenStream — mq_ui LCD Label Patcher ("NAA" display)
# =============================================================================
# Proof (binary recon of stock mq_ui, MIPS32r2 LE):
#   * 0x1AB470: 7-char display token array, indexed by WORK_MODE
#               (" LOCAL ", " DLNA  ", " ROON  ", "AIRPLAY", "  MIX  ", "  BT   ")
#   * mq_ui@0x41b968: a1 = 0x5BB470 + work_mode*8 -> render_text(2, &tokens[wm])
#   * render_text@0x41bdf0: sprintf(buf, fmt, tok) -> lcd_draw(buf, 7)
#   * lcd_draw@0x41a8dc: per-char font via jump table at 0x4846B0 (ASCII 0x2D..0x69)
#   * 'N' -> case@0x419e58, 'A' -> case@0x41a2c8 (REAL segment-bit cases,
#     same class as 'M'/'X' used by the stock "  MIX  " label)
#   => The source line is a 7-char ALPHANUMERIC field rendered char-by-char.
#      Replacing "  MIX  " with "  NAA  " (same 8 bytes incl NUL) makes WORK_MODE 11
#      display "  NAA  " on the physical LCD. No ELF structure change.
#
# Usage:
#   python3 tools/lcd_naa_patch.py <mq_ui_stock.bin> <mq_ui_patched_out.bin>
#          [--also-lms]   (additionally patch "  BT   " -> "  LMS  ")
#
# The patch is idempotent-safe: it refuses to patch an already-patched binary.
# =============================================================================
import sys
import hashlib

OFF_MIX = 0x1AB490          # "  MIX  \0" in stock V640 mq_ui
OFF_BT = 0x1AB498           # "  BT   \0"

def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    also_lms = "--also-lms" in sys.argv
    if len(args) != 2:
        print(__doc__)
        sys.exit(2)
    src, dst = args

    data = open(src, "rb").read()
    orig_len = len(data)

    def rep(off, old, new, what):
        nonlocal data
        cur = data[off:off + len(old)]
        if cur == new:
            print(f"  [skip] 0x{off:x} already patched ({what})")
            return
        if cur != old:
            raise SystemExit(f"[ERROR] 0x{off:x}: expected {old!r}, found {cur!r} — "
                             f"binary does not match stock V640 layout, refusing to patch")
        assert len(new) == len(old)
        data = data[:off] + new + data[off + len(old):]
        print(f"  [ok]   0x{off:x}: {old!r} -> {new!r} ({what})")

    rep(OFF_MIX, b"  MIX  \x00", b"  NAA  \x00", "WORK_MODE 11 label")
    if also_lms:
        rep(OFF_BT, b"  BT   \x00", b"  LMS  \x00", "BT label (optional LMS)")

    assert len(data) == orig_len, "length changed — refusing"
    open(dst, "wb").write(data)
    print(f"  md5 stock  : {hashlib.md5(open(src,'rb').read()).hexdigest()}")
    print(f"  md5 patched: {hashlib.md5(data).hexdigest()}")
    print(f"  written: {dst}")

if __name__ == "__main__":
    main()
