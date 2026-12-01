"""Tag WAV files named 'Artist - Title.wav' with artist and title.

Writes the RIFF LIST/INFO block (IART, INAM). Existing ID3 tags are left as they are.

Preview by default; pass --write to save the tags.
"""
import argparse
import os
import struct
import sys
from pathlib import Path


def read_chunks(f):
    """Return [(id, data_offset, size, list_type)] for each top-level chunk."""
    riff, _, wave = struct.unpack("<4sI4s", f.read(12))
    if riff != b"RIFF" or wave != b"WAVE":
        raise ValueError("not a RIFF/WAVE file")
    end = f.seek(0, os.SEEK_END)
    pos, chunks = 12, []
    while pos + 8 <= end:
        f.seek(pos)
        cid, size = struct.unpack("<4sI", f.read(8))
        if pos + 8 + size > end:
            raise ValueError("truncated chunk")
        chunks.append((cid, pos + 8, size, f.read(4) if cid == b"LIST" else b""))
        pos += 8 + size + (size & 1)
    return chunks


def parse_info(body):
    items, i = {}, 0
    while i + 8 <= len(body):
        key, size = struct.unpack_from("<4sI", body, i)
        items[key] = body[i + 8 : i + 8 + size].rstrip(b"\0")
        i += 8 + size + (size & 1)
    return items


def read_info(path):
    with path.open("rb") as f:
        for _, offset, size, kind in read_chunks(f):
            if kind == b"INFO":
                f.seek(offset + 4)
                return parse_info(f.read(size - 4))
    return {}


def pack(cid, data):
    return struct.pack("<4sI", cid, len(data)) + data + b"\0" * (len(data) & 1)


def write_info(path, new):
    """Rewrite via a temp file; every chunk except LIST/INFO is copied unchanged."""
    info = pack(b"LIST", b"INFO" + b"".join(
        pack(k, v + b"\0") for k, v in {**read_info(path), **new}.items()))
    tmp = path.with_name(path.name + ".tmp")
    try:
        with path.open("rb") as src, tmp.open("wb") as dst:
            dst.write(b"RIFF\0\0\0\0WAVE")
            written = False
            for cid, offset, size, kind in read_chunks(src):
                if kind == b"INFO" or (cid == b"data" and not written):
                    if not written:
                        dst.write(info)
                        written = True
                    if kind == b"INFO":
                        continue
                src.seek(offset)
                dst.write(struct.pack("<4sI", cid, size))
                left = size
                while left:
                    block = src.read(min(left, 1 << 20))
                    dst.write(block)
                    left -= len(block)
                dst.write(b"\0" * (size & 1))
            if not written:
                dst.write(info)
            total = dst.tell()
            dst.seek(4)
            dst.write(struct.pack("<I", total - 8))
        if any(read_info(tmp).get(k) != v for k, v in new.items()):
            raise ValueError("tags did not read back correctly")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--write", action="store_true", help="save tags (default: preview only)")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    files = sorted(args.folder.glob("*.wav"))
    if not files:
        print(f"No WAV files found in {args.folder}")
        return 1

    failed = 0
    for path in files:
        artist, sep, title = (part.strip() for part in path.stem.partition(" - "))
        if not (artist and sep and title):
            print(f"SKIP  {path.name}: not 'Artist - Title'")
            failed += 1
            continue
        try:
            old = read_info(path)
            print(f"{path.name}\n    artist: {artist}\n    title:  {title}")
            existing = {k.decode(): old[k].decode("utf-8", "replace") for k in (b"IART", b"INAM") if k in old}
            if existing:
                print(f"    existing: {existing}")
            if args.write:
                write_info(path, {b"IART": artist.encode("utf-8"), b"INAM": title.encode("utf-8")})
        except Exception as exc:
            print(f"FAIL  {path.name}: {exc}")
            failed += 1

    mode = "Tagged" if args.write else "Previewed (nothing written)"
    print(f"\n{mode}: {len(files) - failed} of {len(files)}; skipped/failed: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
