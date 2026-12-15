<!---
This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections. You can also include images in this folder and reference them in the markdown.
-->

## How it works

T1 is a small neural classifier with ternary weights that can also train itself on the chip.

It is a single layer of 4 neurons with 32 signed 8-bit inputs each. Every weight is a trit: -1, 0 or +1. A forward
pass computes four sums `y[j] = b[j] + sum(t[j][i] * x[i])` with one adder (a trit needs no multiplier: add, subtract
or skip) and reports the index of the largest sum on the `RESULT` pins.

A training step runs a forward pass and then walks over all 128 weights once. Each neuron gets an error of +1, -1 or 0
from a margin rule (the neuron of the correct class should be above `4*M`, the others below `-4*M`), and each weight
moves by one step in the direction `error * sign(input)`. Two update rules are implemented:

- Mode A keeps a 5-bit latent counter per weight. The trit is the counter compared with a threshold `T`, and the
  counter saturates at limits set in `WLIM`.
- Mode B keeps only the trit and updates it with probability `2^-k`, using a 16-bit LFSR. It tests whether learning
  works with no hidden state at all.

Each weight takes two clock cycles: one to read the cell into a register, one to compute. A forward pass takes exactly
260 cycles and a training step 516 cycles (10.4 and 20.6 microseconds at 25 MHz).

The chip is a register file behind an SPI slave (mode 0, up to 2 MHz, three bytes per frame: `0x80` write or `0x00`
read, address, data).

| Address | Register |
| --- | --- |
| `0x00` | ID, reads `0xA1` |
| `0x01` | CTRL: bit 0 start inference, bit 1 start training step, bit 2 mode B |
| `0x02` | STATUS: bit 0 BUSY, bit 2 ERR, bits 4:3 result |
| `0x03` | LABEL, correct class for the training step |
| `0x04` | T, threshold for mode A (reset 4) |
| `0x05` | M, margin |
| `0x06` | k, update probability exponent for mode B |
| `0x07` | SCRATCH |
| `0x08`-`0x0F` | Y, the four 16-bit sums, low byte first |
| `0x10`-`0x13` | B, biases |
| `0x14`, `0x15` | LFSR state |
| `0x16` | WLIM, latent weight limits for mode A (reset `0x0F`) |
| `0x20`-`0x3F` | X, inputs |
| `0x80`-`0xFF` | W, weight cells, neuron by neuron |

A trit is stored as two bits in two's complement (`00` = 0, `01` = +1, `11` = -1). The code `10` is illegal: it counts
as zero and raises `ERR`. While an operation runs, writes are ignored and reads of W and X return `0x00`.

## How to test

Use any SPI master (the RP2040 on the demo board works) with the clock set to 25 MHz.

1. Reset the chip and read address `0x00`. It must return `0xA1`.
2. Write a pattern to `0x07` and read it back.
3. Write weights to `0x80`-`0xFF`, inputs to `0x20`-`0x3F`, then write `0x05` to CTRL (inference, mode B).
4. Wait for `BUSY` to fall or for the `DONE` pulse. The class is on `RESULT[1:0]` and in STATUS, the sums are in Y.
5. To train: write the inputs and LABEL, then write `0x02` (mode A) or `0x06` (mode B) to CTRL. Repeat per sample.

`test/test.py` does all of this over SPI and compares every value with the Python model in `model/`.

## External hardware

None. An SPI master, for example the microcontroller on the Tiny Tapeout demo board.
