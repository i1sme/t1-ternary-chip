# Formal proofs, stage 6 (14 Dec 2026, updated 17 Dec 2026 with stronger properties)

Русская версия: [README.ru.md](README.ru.md).

Formal verification differs from simulation: the solver considers not selected tests but all possible
inputs and all states at once. The properties are written inside `src/t1_core.v` and `src/t1_spi.v` in
`ifdef FORMAL` blocks (they do not go into the chip). The proof is by induction: the properties hold after reset and
are preserved on every cycle, so they always hold.

Tools: SymbiYosys (from the yowasp-yosys package), Yosys 0.72, the Z3 5.5.0 solver.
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
| C1 | An idle CTRL write with bit 0 or 1 set asserts BUSY on the next cycle with the requested operation and mode. Inference takes 260 cycles and training 516. The compute phase uses the current cell and input. DONE pulses once at the end |
| C2 | The adder never overflows: the sums always stay within -4224...+4223 |
| C3 | The result is the index of the largest sum, with the lowest index winning ties. Each Y can change only on its own sum-store cycle |
| C4 | Code 10 in mode B always raises ERR; in mode A ERR is never raised |
| C5 | During an operation a bus write changes nothing, and a repeated start is ignored |
| C6 | Outside an operation only a bus write changes state |
| C7 | Each update changes the latent weight and bias by at most 1 without wraparound. Weights respect WLIM and mode B writes legal codes. Each bias may change only on its last weight, at most once per step. The LFSR advances by `lfsr_adv16` per weight, including unchanged weights. Only reset and idle writes to the addressed seed byte may otherwise change it |
| C8 | A STATUS read during an operation shows BUSY |
| C9 | Reading W and X memory: the addressed cell outside an operation, 0x00 during one (added at stage 8) |
| C10 | One reset cycle clears W, X, B, Y, RESULT, BUSY, DONE and ERR and restores the state machine and all configuration registers, including SCRATCH, LABEL, MARGIN and KEXP |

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

On 17 Dec 2026 all 21 mutants produced counterexamples from reset. Prove returned 5 FAIL and 16 UNKNOWN.
Directed BMC found counterexamples for all 16 inconclusive results at depths up to 522 cycles.
Zero mutants were counted on induction failure alone. The sum-store timing check now catches the early Y write (no. 9).
New mutants exercise SCRATCH reset, operation start and type, a repeated bias change, a skipped LFSR advance
and a write to the wrong seed address.

The budget is 120 seconds per mutant. Only FAIL with a trace counts as caught. PASS, unresolved UNKNOWN,
errors and timeouts give a nonzero exit code. A bounded PASS leaves the proof UNKNOWN.

## What formal verification does not cover

- Correctness of the arithmetic itself (the sum equals sum(t*x) + b, the training step follows the rule, the LFSR polynomial and period).
  This is checked by simulation against the model: 210 653 script records and 200 000 random training steps.
- No separate cover run was performed on the original core. BMC counterexamples apply to the mutants.
- Metastability of the SPI inputs and timing: that is the physical level, `physical/PHYSICAL.md`.
- The top level `tt_um_i1sme_t1` (reset synchroniser, pin wiring) was not verified formally, only by simulation.
