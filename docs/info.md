<!---
This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections. You can also include images in this folder and reference them in the markdown.
-->

## How it works

T1 is a small neural classifier with ternary weights that can also train itself on the chip.

It is a single layer of 4 neurons with 32 signed 8-bit inputs each. Every weight is a trit: -1, 0 or +1. A forward
pass computes four sums `y[j] = b[j] + sum(t[j][i] * x[i])` with one adder (a trit needs no multiplier: add, subtract
or skip) and reports the index of the largest sum on the `RESULT` pins. The lowest index wins a tie.

A training step runs a forward pass and then walks over all 128 weights once. `RESULT` and Y describe the pass
before the update. The labelled neuron gets an error of +1 if `y < 4*M`. Each other neuron gets -1 if
`y > -4*M`. Otherwise the error is zero, including at equality. The bias moves by the error with saturation,
and the direction of a weight update is `error * sign(input)`.

- Mode A keeps a 5-bit latent counter per weight. The trit is the counter compared with a threshold `T`, and the
  counter saturates at limits set in `WLIM`.
- Mode B keeps only the trit and updates it with probability `2^-k`, using a 16-bit LFSR. It tests whether learning
  works with no hidden state at all.

Each weight takes two clock cycles: one to read the cell into a register, one to compute. A forward pass takes exactly
260 cycles and a training step 516 cycles (10.4 and 20.6 microseconds at 25 MHz).

The chip is a register file behind an SPI slave. Send three bytes per frame, MSB first, in mode 0.
Send the command (`0x80` write or `0x00` read), address and data. For a read, send a dummy data byte and
sample MISO during that byte.

| Address | Register |
| --- | --- |
| `0x00` | ID, reads `0xA1` |
| `0x01` | CTRL: bit 0 start inference, bit 1 start training step, bit 2 mode B. Training takes priority if bits 0 and 1 are both set |
| `0x02` | STATUS: bit 0 BUSY, bit 2 ERR, bits 4:3 result |
| `0x03` | LABEL (2 bits), correct class for the training step |
| `0x04` | T (4 bits), threshold for mode A (reset 4) |
| `0x05` | M, margin (reset 0) |
| `0x06` | k (3 bits), update probability exponent for mode B |
| `0x07` | SCRATCH |
| `0x08`-`0x0F` | Y, the four 16-bit sums, low byte first |
| `0x10`-`0x13` | B, biases |
| `0x14`, `0x15` | LFSR state, low byte first (reset `0xACE1`) |
| `0x16` | WLIM, latent weight limits for mode A (reset `0x0F`) |
| `0x20`-`0x3F` | X, inputs |
| `0x80`-`0xFF` | W, weight cells, neuron by neuron |

In mode A each cell is a signed 5-bit number `w`. The trit is +1 if `w >= T`, otherwise -1 if `w <= -T`,
otherwise 0. With `T = 0`, a zero weight gives +1. The upper limit is `H = WLIM[3:0]`. The lower limit
is `-H` if `WLIM[4]` is set (symmetric), or `-H-1` if clear. A weight already outside the limits stays
there unless an update moves it one step inward.

In mode B only the two low bits matter (`00` = 0, `01` = +1, `11` = -1). Only in this mode does `10` count
as zero and raise `ERR`. An update is allowed when the low k bits of the LFSR are zero. A zero seed stays
zero, so this test always passes.

While `BUSY` is high, bus writes are ignored and reads of W and X return `0x00`.

## How to test

Run the chip clock (`clk`) at 25 MHz and the SPI master clock (SCK) at up to 2 MHz.
On the FPGA with a 10 MHz `clk`, keep SCK at or below 1 MHz. Allow about three `clk` cycles from the falling
edge of SCK to the new MISO bit. This puts the theoretical SCK limit near `clk/6` at 50% duty cycle.
Keep CS_N low for the whole frame and high for at least 4 `clk` cycles between frames.

1. With `clk` running, CS_N high and SCK low, hold `rst_n` low for at least 10 `clk` cycles.
   Release it and wait 5 more cycles, then read address `0x00`. It must return `0xA1`.
2. Write a pattern to `0x07` and read it back.
3. Write weights to `0x80`-`0xFF`, inputs to `0x20`-`0x3F`, then write `0x05` to CTRL (inference, mode B).
4. Wait for `BUSY` to fall or for the one-cycle `DONE` pulse. The class is on `RESULT[1:0]` and in STATUS, the sums are in Y.
5. After reset M, weights and biases are zero. With the default threshold all sums equal the margin,
   so no learning takes place. To train from scratch, reset as in step 1 and write `M >= 1` to `0x05`.
   For each sample, write the inputs and LABEL, write `0x02` (mode A) or `0x06` (mode B) to CTRL and
   wait for `BUSY` to fall.

`test/test.py` exercises the registers, inference and training over SPI and compares the results with the Python model in `model/`.

## External hardware

All you need is an SPI master. The Tiny Tapeout demo board has an RP2350B on the ETR version and an RP2040
on older boards. Use software SPI on the ETR board for this pin assignment.
