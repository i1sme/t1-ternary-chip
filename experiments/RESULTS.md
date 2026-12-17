# Stage 4: comparison of training methods (14 Dec 2026)

Русская версия: [RESULTS.ru.md](RESULTS.ru.md).

Task: four digits on a picture of 8 by 4 pixels (`dataset.py`), 2000 samples for training, 4000 for testing, 5 passes over the set.
Two distortion levels: strong (12% flipped pixels, noise 45) and weak (5%, noise 30).

## Quick exploration (`explore.py`, NumPy, 8 runs per setting in the current script)

| Method | Bits per weight | Strong distortion | Weak distortion |
| --- | --- | --- | --- |
| Integer weights without saturation | 64 | 96.0% | 99.7% |
| Mode A | 8 | 95.0% | 99.9% |
| Mode A | 6 | 94.7% | 99.9% |
| Mode A | 5 | 93.9% | 99.8% |
| Mode A | 4 | 90.2% | 99.8% |
| Mode A | 3 | 83.6% | 99.1% |
| Mode A | 2 | 67.5% | 92.2% |
| Mode B | 2 (one trit) | 69.5% | 95.6% |
| Mode B, step proportional to the input | 2 (one trit) | 75.7% | 96.4% |

The table gives the best settings tried for each row. The `full` reference adds the step to an `int64` weight
without clipping it. Biases still saturate. The current `explore.py` uses seeds 0 through 7 and averages the
last two passes. Its main loop runs only `full`, 5-bit A and B. Other widths and the input-dependent
probability (`B2`) require separate calls to `run()`.

For reference: ready-made ideal ternary weights (the sign of the reference drawing) give 97.0% under strong distortion.
So ternary weights are enough for the task; the losses appear in training.

## Confirmation on the exact chip model (`run_reference.py`, real LFSR, 4 runs)

| Method | Settings | Strong distortion | Weak distortion |
| --- | --- | --- | --- |
| Mode A, 5 bits | T=7, M=128 | 93.4% (91.7-94.6) | 99.5% (98.5-99.9) |
| Mode B | k=6, M=16 | 72.4% (69.8-76.2) | 94.6% (91.3-98.0) |
| Mode B, step proportional to the input | k=6, M=16 | 73.8% (69.7-79.0) | 94.0% (89.3-97.0) |

The last row is a historical result. The current `run_reference.py` has only A and B in `CONFIGS`
and cannot reproduce the variant with step probability proportional to the input magnitude.

At `T=0` and zero latent weight, `explore.py` and `trit_counter.py` subtract two true comparisons and
get 0. The chip and its exact model give +1. This difference does not affect the documented sweeps.
Both NumPy scripts try only positive thresholds, the exact model uses `T=7` in A, and B ignores T.

## Conclusions

1. Mode A with 5 bits loses 2-3 percentage points against ordinary weights under strong distortion and nothing under weak.
2. Mode B works, but under strong distortion it loses about 20 points and varies a lot between runs.
   The reason: a trit has no memory, so it does not average noisy samples but wanders between values.
3. The "step proportional to the input" variant showed no gain on the exact model. It does not go into the chip.
4. An 8-bit margin M turned out too small: the best values are around 512. In the model the comparison is with 4 x M.
5. Accuracy grows smoothly with the number of latent weight bits: 2, 3, 4, 5 bits give 68, 84, 90, 94%.

Limitations: one task, one layer, 4 runs on the exact model and 8 per setting in the current exploration, settings were tuned on the test set.
The numbers show the order of magnitude, not exact values.

## Addendum: latent weight as a counter of trits (`trit_counter.py`, 14 Dec 2026, 8 runs)

A counter of n trits: limits +-(3^n-1)/2, working weight = the top trit (threshold 1, 2, 5, 14).

| Latent weight | States | Strong distortion | Weak distortion |
| --- | --- | --- | --- |
| 1 trit, no randomness | 3 | 59.8% | 77.0% |
| 2 trits (+-4, T=2) | 9 | 83.9% | 98.9% |
| 3 trits (+-13, T=5) | 27 | 92.7% | 99.8% |
| 4 trits (+-40, T=14) | 81 | 94.7% | 99.9% |

Binary limits in the same run: 2/3/4/5 bits -> 67.8 / 83.5 / 90.3 / 93.5%.
Conclusion: accuracy is determined by the number of states, not by the radix.
The top-trit threshold is within 1.5 points of a tuned one.
