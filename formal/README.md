# Formal proofs, stage 6 (14 Dec 2026, updated 15 Dec 2026 after the memory rework and the move to two cycles per weight at stage 8)

Русская версия: [README.ru.md](README.ru.md).

Formal verification differs from simulation: the solver considers not selected tests but all possible
inputs and all states at once. The properties are written inside `src/t1_core.v` and `src/t1_spi.v` in
`ifdef FORMAL` blocks (they do not go into the chip). The proof is by induction: the properties hold after reset and
are preserved on every cycle, so they always hold.

Tools: SymbiYosys (from the yowasp-yosys package), Yosys 0.33, the Z3 5.5.0 solver.
Z3 4.8.12 from apt cannot handle the core (16 GB of memory is not enough), a new one is needed: `pip install z3-solver`.

    cd formal
    yowasp-sby -f t1_core.sby          # core, about 20 seconds
    yowasp-sby -f t1_spi.sby prove     # SPI slave, seconds
    yowasp-sby -f t1_spi.sby cover     # reachability: a complete write frame and read frame
    python3 mutants.py                 # mutation testing of the properties themselves

## What is proved

Core (`t1_core`), bus inputs completely free:

| No. | Property |
| --- | --- |
| C1 | The state machine never hangs: an operation lasts exactly 260 cycles (forward pass) or 516 (training); in the compute phase the read registers hold the current cell and the current input; one DONE pulse at the end |
| C2 | The adder never overflows: the sums always stay within -4224...+4223 |
| C3 | The result is the index of the largest sum, the lower index on a tie |
| C4 | Code 10 in mode B always raises ERR; in mode A ERR is never raised |
| C5 | During an operation a bus write changes nothing, and a repeated start is ignored |
| C6 | Outside an operation only a bus write changes state |
| C7 | In training the latent weight and the bias change by at most 1 and do not wrap around; the weight does not leave the WLIM limits; mode B produces only legal trit codes |
| C8 | A STATUS read during an operation shows BUSY |
| C9 | Reading W and X memory: the addressed cell outside an operation, 0x00 during one (added at stage 8) |
| C10 | After a reset cycle, whenever it comes, the W, X, B, Y memory is zero, no operation is running, the configuration registers hold their initial values (added at stage 8) |

SPI slave (`t1_spi`), pins SCK, CS_N, MOSI completely free:

| No. | Property |
| --- | --- |
| S1 | A write happens if and only if the 24th bit of a write frame has been received. A truncated frame, a read frame and extra SCK cycles cause no write |
| S2 | The write address and data equal the second and third bytes of the frame |
| S3 | The read address is set after the second byte |
| S4 | MISO: zero during the first two bytes, then the response byte, most significant bit first |

## The bug that was found

The bit counter in `t1_spi.v` did not stop after the 24th bit. A frame longer than 56 SCK cycles caused a second,
unrequested write. The simulation of stages 3 and 5 did not see it, because it sent only 24-bit frames.
Fixed: after the 24th bit the cycles are ignored until CS_N rises. A check was added to the scenario (operation 05).

## Mutation testing of the properties (`mutants.py`)

One bug is injected into the RTL, and the proof must fail. Run of 15 Dec 2026: it failed in 14 cases out of 15.
The mutant that was not caught: the sum y is written on every cycle of the pass, not only on the last one. The result of the operation
is the same; the only difference is what a read of Y shows during the operation.

This run found a gap in the properties themselves: the bug "reset does not clear the weights" was not caught at first, because
no property described the state after reset. Property C10 was added, and now it is caught.

## What formal verification does not cover

- Correctness of the arithmetic itself (the sum equals sum(t*x) + b, the training step follows the rule, the LFSR sequence).
  This is checked by simulation against the model: 210 476 operations and 200 000 random training steps.
- Reachability in the core was not checked formally (it needs 266 steps, the solver does not finish in time). Simulation shows it.
- Metastability of the SPI inputs and timing: that is the physical level, `physical/PHYSICAL.md`.
- The top level `tt_um_i1sme_t1` (reset synchroniser, pin wiring) was not verified formally, only by simulation.
