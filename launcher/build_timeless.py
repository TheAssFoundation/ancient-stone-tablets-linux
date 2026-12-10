#!/usr/bin/env python3
"""Build the "no time limit" ROM variants.

Applies the restoration project's Timeless patch (by Conn and JamesBond007) on
top of the installed MSU-1 ROMs. Both patches rewrite the once-a-minute clock
routine at $00:F930, and the Timeless version lacks the MSU-1 "start the
broadcast track at minute 6" hook, so that routine is merged here by hand.

Output: game/weekN-timer-hidden/ and game/weekN-timer-visible/, each holding
ast.sfc plus links to the chapter's shared MSU-1 video/audio files.
"""
import os
import sys
from pathlib import Path

INSTALL = Path(__file__).resolve().parent.parent
GAME = INSTALL / "game"
PATCHES = INSTALL / "share" / "patches" / "timeless"
HEADER = 0x200            # the IPS files address a ROM with a copier header
ROUTINE = 0x7930          # file offset of $00:F930 in the headerless ROM
ROUTINE_END = 0x7980      # next routine starts here
VARIANTS = {"hidden": ("timeless_clockhide", "timeless_w%d.ips"),
            "visible": ("timeless_clockvisible", "timecrack_w%d.ips")}

# cmp #$06 / bne +7 / lda #$01 / sta $2007 (MSU-1: play) / lda #$06
PLAY_HOOK = bytes.fromhex("c906d007a9018d0720a906")


def records(path):
    d = path.read_bytes()
    assert d[:5] == b"PATCH", path
    i, out = 5, []
    while d[i:i + 3] != b"EOF":
        off = int.from_bytes(d[i:i + 3], "big")
        n = int.from_bytes(d[i + 3:i + 5], "big")
        i += 5
        if n == 0:
            n = int.from_bytes(d[i:i + 2], "big")
            data = d[i + 2:i + 3] * n
            i += 3
        else:
            data = d[i:i + n]
            i += n
        out.append((off - HEADER, data))
    return out


def merged_routine(chapter, timeless):
    if chapter < 4:
        # Timeless routine, 8-bit accumulator only (index width left alone),
        # with the MSU-1 play hook inserted before the end-of-hour check.
        head = bytes.fromhex("e2308fffff7f8ffff47e8fff2470")
        assert timeless.startswith(head + b"\xc9\x38"), timeless.hex()
        assert timeless.endswith(bytes.fromhex("c2206b")), timeless.hex()
        return b"\xe2\x20" + timeless[2:len(head)] + PLAY_HOOK + timeless[len(head):]
    # Chapter 4: the MSU-1 patch (2018) is newer than Timeless (2016) and also
    # restores shield/armour/sword data at the end, so the routine is rebuilt:
    assert bytes.fromhex("afb5f07ec908") in timeless, timeless.hex()
    store = bytes.fromhex("8ffff47e8fff2470c2206b")      # save minute, rtl
    hold = bytes.fromhex("a9378fffff7f")                 # clock back to :55
    done = bytes.fromhex("af5a23708f5af37eaf5b23708f5bf37eaf5423708f54f37ea906")
    check = bytes.fromhex("afb5f07ec908")                # Ganon defeated?
    body = b"\xe2\x20" + bytes.fromhex("afffff7f") + PLAY_HOOK
    body += b"\xc9\x38\x90" + bytes([len(check) + 2 + len(hold)])
    body += check + b"\xf0" + bytes([len(hold) + len(store)]) + hold + store
    back = -(len(done) + 2 + len(store)) & 0xff
    return body + done + b"\x80" + bytes([back])


def build(chapter, variant):
    folder, name = VARIANTS[variant]
    base = GAME / f"week{chapter}"
    rom = bytearray((base / "ast.sfc").read_bytes())
    original = bytes(rom)
    for off, data in records(PATCHES / folder / (name % chapter)):
        if off == ROUTINE:
            data = merged_routine(chapter, data)
            assert ROUTINE + len(data) <= ROUTINE_END, len(data)
            tail = original[ROUTINE + len(data):ROUTINE_END]
            data = data + b"\xff" * len(tail)
        assert 0 <= off and off + len(data) <= len(rom), hex(off)
        rom[off:off + len(data)] = data
    assert rom[ROUTINE:ROUTINE + 2] == b"\xe2\x20" and PLAY_HOOK in rom[ROUTINE:ROUTINE_END]
    out = GAME / f"week{chapter}-timer-{variant}"
    out.mkdir(exist_ok=True)
    (out / "ast.sfc").write_bytes(rom)
    for f in base.iterdir():
        if f.name != "ast.sfc":
            link = out / f.name
            if link.is_symlink() or link.exists():
                link.unlink()
            os.symlink(os.path.join("..", base.name, f.name), link)
    changed = sum(a != b for a, b in zip(original, rom))
    print(f"chapter {chapter} {variant:8s} {changed:4d} bytes changed  routine={bytes(rom[ROUTINE:ROUTINE_END]).rstrip(bytes([255])).hex()}")


if __name__ == "__main__":
    for ch in range(1, 5):
        for v in VARIANTS:
            build(ch, v)
    sys.exit(0)
