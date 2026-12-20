"""Fastest run-length encoder.

Reads the only file in /input (<id>.in: 1-900000 lowercase letters plus a
line end) and writes the run-length encoding to /output/<id>.out, where
each maximal run becomes the letter followed by its decimal length with
no separator (aaabbc -> a3b2c1).

The encoder picks its method from a 4 KiB sample of the input, because
the fastest pure-Python strategy depends on the shape of the data:

* one repeated letter        -> a single C-level count() confirms it;
* highly repetitive 16-byte blocks (alternating letters, repeating
  alphabet, fixed-length runs, ...) -> deferred chunk cache: each
  distinct block is encoded once and reused, holding back its last run
  so runs crossing block boundaries merge correctly;
* almost no doubled letters (random a-z) -> interleave every letter
  with "1" using C-level slice assignment, then splice in corrections
  for the few longer runs, whose positions come from a big-int XOR of
  the input against itself shifted by one byte;
* tiny alphabet (random a/b or a/b/c) -> the same deferred chunk cache
  keyed by 8-byte blocks read as integers via memoryview.cast;
* everything else (medium-length runs over the full alphabet) -> a
  tight per-letter loop appending to a list of byte values.

Only the standard library is used, and no heavy module is imported:
os and itertools are already loaded by the interpreter.
"""

import itertools
import os

# Decimal encodings of small counts, built once at startup.
CNT = [str(i).encode() for i in range(256)]
# Doubled-letter patterns for estimating run density from the sample.
DOUBLE = [bytes((c, c)) for c in range(97, 123)]
# Translation table: byte 0 -> 1, anything else -> 0.
INV = bytes([1] + [0] * 255)
# Strategy selection inspects this many leading bytes (4 KiB sample).
SAMPLE_SIZE = 4096


def plain(s):
    """Per-letter loop; best for medium runs over the full alphabet."""
    out = []
    ap = out.append
    cntb = CNT
    prev = s[0]
    cnt = 1
    for c in s[1:]:
        if c == prev:
            cnt += 1
        else:
            ap(prev)
            if cnt < 10:
                ap(48 + cnt)
            else:
                out.extend(cntb[cnt] if cnt < 256 else str(cnt).encode())
            prev = c
            cnt = 1
    ap(prev)
    if cnt < 10:
        ap(48 + cnt)
    else:
        out.extend(cntb[cnt] if cnt < 256 else str(cnt).encode())
    return bytes(out)


def _chunk_entry(ch):
    """Encode one block for the deferred cache.

    Returns (without_last, middle, first_char, first_len, last_char,
    last_len): the block's encoding without its final run, and without
    both its first and final runs.  The caller keeps the final run
    pending so it can merge with the next block's first run.
    """
    enc = bytearray()
    cntb = CNT
    p = ch[0]
    cnt = 1
    first_len = None
    for c in ch[1:]:
        if c == p:
            cnt += 1
        else:
            if first_len is None:
                first_len = cnt
            enc.append(p)
            enc += cntb[cnt]
            p = c
            cnt = 1
    if first_len is None:
        first_len = cnt
    enc.append(p)
    enc += cntb[cnt]
    enc = bytes(enc)
    without_last = enc[: -(1 + len(cntb[cnt]))]
    middle = without_last[1 + len(cntb[first_len]) :]
    return (without_last, middle, ch[0], first_len, ch[-1], cnt)


def chunk16(s):
    """Deferred 16-byte chunk cache for repetitive inputs."""
    cache = {}
    get = cache.get
    out = bytearray()
    oap = out.append
    oext = out.extend
    cntb = CNT
    pend_c = -1
    pend_cnt = 0
    for i in range(0, len(s), 16):
        ch = s[i : i + 16]
        ent = get(ch)
        if ent is None:
            ent = _chunk_entry(ch)
            cache[ch] = ent
        without_last, middle, fc, fl, lc, ll = ent
        if fc == pend_c:
            pend_cnt += fl
            if fl == len(ch):
                continue
            oap(pend_c)
            oext(cntb[pend_cnt] if pend_cnt < 256 else str(pend_cnt).encode())
            oext(middle)
        else:
            if pend_cnt:
                oap(pend_c)
                oext(cntb[pend_cnt] if pend_cnt < 256 else str(pend_cnt).encode())
            oext(without_last)
        pend_c = lc
        pend_cnt = ll
    oap(pend_c)
    oext(cntb[pend_cnt] if pend_cnt < 256 else str(pend_cnt).encode())
    return bytes(out)


def chunk_int8(s):
    """Deferred chunk cache keyed by 8-byte blocks as integers.

    Best when the alphabet is tiny, so few distinct blocks exist but
    they are not repetitive enough at 16 bytes.
    """
    n = len(s)
    main = n // 8 * 8
    cache = {}
    get = cache.get
    out = bytearray()
    oap = out.append
    oext = out.extend
    cntb = CNT
    pend_c = -1
    pend_cnt = 0
    for key in memoryview(s[:main]).cast("Q"):
        ent = get(key)
        if ent is None:
            ent = _chunk_entry(key.to_bytes(8, "little"))
            cache[key] = ent
        without_last, middle, fc, fl, lc, ll = ent
        if fc == pend_c:
            pend_cnt += fl
            if fl == 8:
                continue
            oap(pend_c)
            oext(cntb[pend_cnt] if pend_cnt < 256 else str(pend_cnt).encode())
            oext(middle)
        else:
            if pend_cnt:
                oap(pend_c)
                oext(cntb[pend_cnt] if pend_cnt < 256 else str(pend_cnt).encode())
            oext(without_last)
        pend_c = lc
        pend_cnt = ll
    for c in s[main:]:
        if c == pend_c:
            pend_cnt += 1
        else:
            if pend_cnt:
                oap(pend_c)
                oext(cntb[pend_cnt] if pend_cnt < 256 else str(pend_cnt).encode())
            pend_c = c
            pend_cnt = 1
    oap(pend_c)
    oext(cntb[pend_cnt] if pend_cnt < 256 else str(pend_cnt).encode())
    return bytes(out)


def interleave(s):
    """Interleave letter+"1" for all letters, then fix longer runs.

    Best when almost every run has length 1.  Doubled positions are
    found without regex: XOR-ing the input (as a little-endian big
    int) with itself shifted by one byte gives 0 exactly where two
    neighbouring letters are equal.
    """
    n = len(s)
    x = int.from_bytes(s, "little")
    diff = (x ^ (x >> 8)).to_bytes(n, "little")
    mask = diff[:-1].translate(INV)
    pos = list(itertools.compress(range(n - 1), mask))
    out = bytearray(2 * n)
    out[::2] = s
    out[1::2] = b"1" * n
    if not pos:
        return bytes(out)
    parts = []
    ap = parts.append
    last = 0
    i = 0
    npos = len(pos)
    while i < npos:
        a = pos[i]
        b = a + 2
        while i + 1 < npos and pos[i + 1] == pos[i] + 1:
            i += 1
            b += 1
        ap(out[last : 2 * a])
        ap(s[a : a + 1])
        ap(str(b - a).encode())
        last = 2 * b
        i += 1
    ap(out[last:])
    return b"".join(parts)


def encode(s):
    n = len(s)
    if n < 20000:
        return plain(s)
    sample = s[:SAMPLE_SIZE]
    distinct = set(sample)
    if len(distinct) == 1 and s.count(sample[:1]) == n:
        return sample[:1] + str(n).encode()
    chunks = [sample[i : i + 16] for i in range(0, SAMPLE_SIZE, 16)]
    if len(set(chunks)) < 51:
        return chunk16(s)
    doubles = sum(sample.count(DOUBLE[c - 97]) for c in distinct)
    if doubles < 410:
        return interleave(s)
    if len(distinct) <= 3:
        return chunk_int8(s)
    return plain(s)


def main():
    name = os.listdir("/input")[0]
    with open("/input/" + name, "rb") as f:
        data = f.read()
    s = data.rstrip(b"\r\n")
    result = encode(s) if s else b""
    stem = name.rsplit(".", 1)[0] if "." in name else name
    with open("/output/" + stem + ".out", "wb") as f:
        f.write(result)
        f.write(b"\n")


main()
