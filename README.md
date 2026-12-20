# Adaptive Bytes RLE Sprint
[![make.fun · u-hazel-marten-61-8892-fastest-run-length-encoder-8d64be58](https://make.fun/badge/u-hazel-marten-61-8892-fastest-run-length-encoder-8d64be58.svg)](https://make.fun/bounty/u-hazel-marten-61-8892-fastest-run-length-encoder-8d64be58?utm_source=github&utm_medium=readme&utm_campaign=u-hazel-marten-61-8892-fastest-run-length-encoder-8d64be58)
[![rank](https://make.fun/badge/u-hazel-marten-61-8892-fastest-run-length-encoder-8d64be58/heruruben-hub/rle-sprint-20261220/rank.svg)](https://make.fun/bounty/u-hazel-marten-61-8892-fastest-run-length-encoder-8d64be58/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hazel-marten-61-8892-fastest-run-length-encoder-8d64be58)
[![reward](https://make.fun/badge/u-hazel-marten-61-8892-fastest-run-length-encoder-8d64be58/heruruben-hub/rle-sprint-20261220/reward.svg)](https://make.fun/bounty/u-hazel-marten-61-8892-fastest-run-length-encoder-8d64be58?utm_source=github&utm_medium=readme&utm_campaign=u-hazel-marten-61-8892-fastest-run-length-encoder-8d64be58)

A fast pure-Python run-length encoder for the make.fun "Fastest
Run-Length Encoder" bounty. It reads the only file in `/input`
(`<id>.in`, 1–900,000 lowercase letters plus a line end) and writes the
encoding to `/output/<id>.out`: each maximal run becomes the letter
followed by its decimal length, with no separator (`aaabbc` → `a3b2c1`,
a single letter stays `x1`).

## How it works

No single pure-Python strategy is fastest for every input shape, so the
program inspects a 4 KiB sample and picks one of five methods:

- **Single repeated letter** — confirmed with one C-level `count()`.
- **Repetitive 16-byte blocks** (alternating letters, repeating
  alphabet, fixed-length runs) — a deferred chunk cache: each distinct
  block is encoded once and reused. The block's last run is held
  pending so runs crossing block boundaries merge correctly.
- **Almost no doubled letters** (random a–z) — interleave every letter
  with `"1"` via C-level slice assignment, then splice in corrections
  for the few longer runs. Doubled positions are found without regex
  by XOR-ing the input, as a little-endian big int, with itself shifted
  by one byte: the result is 0 exactly where neighbours are equal.
- **Tiny alphabet** (random a/b or a/b/c) — the same deferred chunk
  cache, keyed by 8-byte blocks read as integers with
  `memoryview.cast("Q")`, since few distinct blocks exist.
- **Everything else** (medium-length runs over the full alphabet) — a
  tight per-letter loop appending byte values to a list.

Only the standard library is used, and no heavy module is imported
(`os` and `itertools` are already loaded by the interpreter), keeping
startup cost minimal. The program writes only to `/output`.

Local benchmarks (best of 5, encoding only, CPython 3.12) against a
plain per-letter loop: alternating 205k letters 4.2 ms vs 17.3 ms;
repeating alphabet 200k 4.1 vs 16.8; random a/b 756k 28.5 vs 51.8;
random a–z 220k 10.9 vs 18.3; one letter ×900k 0.5 vs 32.8;
average run 4.5 over 900k ≈ plain loop (the fallback path).

## How to test

```sh
mkdir -p /tmp/rle-test/input /tmp/rle-test/output
printf 'aaabbc\n' > /tmp/rle-test/input/t1.in
# point a copy of main.py at the test directories, then run it
sed 's|/input|/tmp/rle-test/input|g; s|/output|/tmp/rle-test/output|g' \
    main.py > /tmp/rle-test/main.py
python3 -P -s /tmp/rle-test/main.py
cat /tmp/rle-test/output/t1.out   # a3b2c1
```

In production the grader runs `python3 -P -s main.py` with the real
`/input` and `/output` directories.

Quick sanity checks: `aaabbc` → `a3b2c1`, `abcd` → `a1b1c1d1`, and
ten `z` letters → `z10` (multi-digit counts have no separator).
