# Cutest Cat Photo Contest

[![make.fun](https://make.fun/badge/u-mfnakmal-cutest-cat-photo-contest-a8f65d39.svg)](https://make.fun/bounty/u-mfnakmal-cutest-cat-photo-contest-a8f65d39)
[![Rank](https://make.fun/badge/u-mfnakmal-cutest-cat-photo-contest-a8f65d39/toirant/u-mfnakmal-cutest-cat-photo-contest-a8f65d39/rank.svg)](https://make.fun/bounty/u-mfnakmal-cutest-cat-photo-contest-a8f65d39)
[![Reward](https://make.fun/badge/u-mfnakmal-cutest-cat-photo-contest-a8f65d39/toirant/u-mfnakmal-cutest-cat-photo-contest-a8f65d39/reward.svg)](https://make.fun/bounty/u-mfnakmal-cutest-cat-photo-contest-a8f65d39)

Entry for the [Cutest Cat Photo Contest](https://make.fun/bounty/u-mfnakmal-cutest-cat-photo-contest-a8f65d39) bounty on make.fun.

## The entry

An original code-drawn illustration (not a photograph of a real cat):
**Milo, a ginger kitten peeking out of a cardboard box**, front paws draped
over the rim, a coral ball of yarn beside the box with its loose thread
curling up to his paw, and a little "MILO" name tag taped to the box.
Warm cream-and-peach light, soft bokeh, big amber eyes, a tiny pink nose,
blush cheeks and whiskers — the charming moment is the peek itself: a
kitten who has just discovered a box and decided it is his.

## How it works

`main.py` (Python 3, standard library only) draws the picture and writes
it to `/output/entry.png`.

The grading sandbox is a `python:3.13-slim` image with no third-party
packages, so the program ships its own tiny software rasterizer instead
of relying on Pillow: shapes are filled row by row into a 2048x2048
working buffer (2x supersampling for smooth edges), the buffer is box
downsampled to 1024x1024, and the PNG is encoded by hand with `zlib`
and `struct`. The picture is fully deterministic — two runs produce
byte-identical output — and uses no network and reads no files.

```sh
python3 main.py            # writes /output/entry.png
```

The program self-checks the sealed gate before finishing: the output
must be a whole PNG, at most 1024x1024 pixels and at most 1 MiB
(1,048,576 bytes). It fails loudly instead of writing an invalid entry.

## Local validation

- Run 1 and run 2: identical output (deterministic), 1024x1024 RGB PNG,
  102,594 bytes — comfortably under the 1 MiB cap.
- Runtime: ~9 seconds per run, well inside the 60-second budget.
- Gate self-check inside `main.py`: pass.
