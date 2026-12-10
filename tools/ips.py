#!/usr/bin/env python3
"""Minimal IPS patcher used by install.sh.

usage: ips.py SOURCE PATCH.ips OUTPUT [--strip-header]
--strip-header drops a 512-byte copier header after patching (the restoration
ROMs ship with one; the MSU-1 patches address the headered file).
"""
import hashlib
import sys


def apply(rom: bytes, ips: bytes) -> bytes:
    if ips[:5] != b"PATCH":
        raise SystemExit("not an IPS patch")
    out = bytearray(rom)
    i = 5
    while ips[i:i + 3] != b"EOF":
        off = int.from_bytes(ips[i:i + 3], "big")
        size = int.from_bytes(ips[i + 3:i + 5], "big")
        i += 5
        if size == 0:  # RLE record
            size = int.from_bytes(ips[i:i + 2], "big")
            data = ips[i + 2:i + 3] * size
            i += 3
        else:
            data = ips[i:i + size]
            i += size
        if off + size > len(out):
            out.extend(b"\0" * (off + size - len(out)))
        out[off:off + size] = data
    return bytes(out)


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 3:
        raise SystemExit(__doc__)
    src, patch, dst = args
    rom = open(src, "rb").read()
    out = apply(rom, open(patch, "rb").read())
    if "--strip-header" in sys.argv:
        if len(out) % 0x8000 != 0x200:
            raise SystemExit(f"{src}: expected a 512-byte copier header")
        out = out[0x200:]
    with open(dst, "wb") as f:
        f.write(out)
    print(f"{dst} sha1={hashlib.sha1(out).hexdigest()}")


if __name__ == "__main__":
    main()
