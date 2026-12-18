![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg)

# T1: a ternary-weight classifier that trains itself on the chip

T1 is a digital ASIC design for [Tiny Tapeout](https://tinytapeout.com) (SkyWater SKY130, 8 tiles). It is a single-layer
neural classifier, 32 inputs by 4 neurons, whose weights are trits (-1, 0, +1). Besides inference it runs training
steps on the chip, with two different update rules, so that one piece of silicon can answer a question that is still
open in the literature: how much hidden state does a ternary weight need in order to learn?

Status: design, verification and local physical implementation are done. The design has not been submitted to a
shuttle yet, and nothing here has been measured on silicon.

```mermaid
flowchart LR
    HOST([Host MCU]) -- "SPI mode 0: SCK, CS_N, MOSI, MISO" --> SPI["SPI slave<br/>3-byte frames"]
    SPI -- "address, data, write" --> REGS["Registers<br/>CTRL, STATUS, LABEL,<br/>T, M, k, WLIM"]
    SPI --> X["Input memory X<br/>32 x 8 bits"]
    SPI --> W["Weight memory W<br/>128 cells x 5 bits<br/>(trit = 2 bits of a cell)"]
    REGS --> FSM["Sequencer<br/>2 cycles per weight<br/>260 cycles inference<br/>516 cycles training step"]
    FSM --> X
    FSM --> W
    X --> ADD["Shared adder<br/>add, subtract or skip<br/>by the weight trit"]
    W --> ADD
    ADD --> Y["Sums Y, 4 x 16 bits<br/>plus biases B"]
    Y --> ARG["Argmax"]
    ARG -- "RESULT, DONE, BUSY, ERR" --> PINS([Output pins])
    Y --> UPD["Update rule<br/>mode A: latent counter +-1<br/>mode B: trit +-1 with prob. 2^-k"]
    REGS --> UPD
    LFSR["16-bit LFSR"] --> UPD
    UPD -- "new cell value" --> W
```

The same blocks in the placed design, one rectangle per standard cell, coloured by the register it implements:

![Placed standard cells coloured by function](physical/results/floorplan.png)

## Why ternary

Ternary weights are where ternary arithmetic demonstrably pays off: networks such as BitNet b1.58 keep their accuracy
with weights in {-1, 0, +1}, and a trit multiply is just add, subtract or skip. Training is the hard part. Published
ternary networks are trained with full-precision shadow weights and only the result is ternary. T1 implements both ends
of that trade-off in hardware:

| | Mode A | Mode B |
| --- | --- | --- |
| State per weight | 5-bit latent counter, trit taken by threshold | the trit only |
| Update | counter moves by 1, saturates at configurable limits | trit moves by 1 with probability 2^-k (LFSR) |
| Accuracy in the model (4 classes, strong noise) | about 93.5% | about 70-72% |

A reference with unsaturated integer weights reaches 96.0% on the same data. The experiments (`experiments/RESULTS.md`) also show that
accuracy follows the number of states per weight, not the radix they are counted in.

## Architecture

- `src/t1_core.v`: weight, input and bias memory, the inference and training state machine, one shared adder.
  Each weight takes two clock cycles (read into a register, then compute), so a forward pass is exactly 260 cycles and
  a training step 516 cycles.
- `src/t1_spi.v`: SPI slave (mode 0), three-byte frames, register read and write.
- `src/tt_um_i1sme_t1.v`: Tiny Tapeout top level with a reset synchroniser.

The register map and the pinout are in [docs/info.md](docs/info.md) and [info.yaml](info.yaml).

## Verification

The bit-exact Python model (`model/t1_chip.py`) supplies the expected results for simulation and host tests.

| Method | What was done |
| --- | --- |
| Model vs RTL simulation ([report](sim/COVERAGE.md)) | The main scenario passes in Icarus and Verilator on the current RTL. Its 210 653 script records include waits and resets as well as SPI transfers, with 1365 starts. Verilator also passes 200 000 chained random training steps and covers all RTL lines and branches in the main scenario. |
| Formal proofs ([report](formal/README.md)) | SymbiYosys and Z3 prove 10 core properties (C1–C10) and 4 SPI properties (S1–S4) by induction. The core checks cover start, mode, duration and DONE, overflow, argmax and Y timing, ERR, bus access, weight and bias limits, bias update timing, LFSR advance and reset. SPI checks cover write timing, address, data and MISO. |
| Mutation testing | Simulation catches 16/20. The other 4 are equivalent for the observations in the scenario. Formal checks give counterexamples from reset for 21/21 mutants, 5 directly and 16 by bounded model checking. |
| Gate-level simulation | The main scenario (210 653 records, 1365 starts) and the long random scenario (200 000 training steps) passed on the post-layout netlist of the GitHub build with the SKY130 cell models. |
| FPGA host | 17 tests without a board cover transport and diagnostics. Another 3 cocotb tests run the host and agent against RTL. |
| CI tests (`test/`) | cocotb tests drive the chip over SPI and compare with the model, on RTL and on the gate-level netlist built by the Tiny Tapeout flow. |

Formal verification found a real bug that simulation had missed: the SPI bit counter did not stop after 24 bits, so a
frame longer than 56 clocks caused a second, unrequested write.

## Physical implementation

Hardened with LibreLane using the Tiny Tapeout settings for a 4x2 tile block (683 by 226 micrometres). The GitHub
workflow builds the GDS and runs the Tiny Tapeout precheck and a gate-level test on every push; the numbers below are
from a local run of the same configuration.

| Check | Result |
| --- | --- |
| Routing, Magic DRC, Netgen LVS, antenna | clean |
| Setup timing, 32 ns target (25 MHz with 20% margin) | met in all 9 corners, worst slack +17.6 ns at slow silicon, 100 C, 1.60 V |
| Hold timing | met in all 9 corners, worst slack +0.055 ns locally, +0.098 ns in the GitHub build of `24b8a6f` |
| Signal transition time | no pin slower than 1.5 ns in any corner (worst 1.36 ns); 449 pins remain above the 0.75 ns soft target in the slowest corner |
| Cell area | 67 976 square micrometres, 46% of the core area |
| Flip-flops | 1147 |

The picture above is drawn by `physical/render_layout.py` from the placed DEF and the netlist. The usual all-layer render
(`physical/results/layout.png`) is one flat colour because the top-metal power straps cover the cells.

Getting there took two RTL changes, both described in `physical/PHYSICAL.md`: the first version did not route at all
(two separate 128:1 read multiplexers on the weight memory), and the single-cycle weight update left no timing slack
for repairing slow signal edges.

## Repository layout

| Path | Contents |
| --- | --- |
| `src/` | Verilog and the LibreLane configuration used by Tiny Tapeout |
| `model/` | Python reference model and its unit tests |
| `test/` | cocotb tests run by the Tiny Tapeout GitHub actions |
| `sim/` | full regression: scenario generators, testbench, mutation testing, coverage report |
| `formal/` | SymbiYosys scripts, proof report, mutation testing of the properties |
| `experiments/` | training experiments on the model |
| `physical/` | local hardening script, results and the physical design report |

## Running it

Run each command from the repository root with the tools on `PATH`. The Python tests use pytest and
the scenario generator and host tests need NumPy. For cocotb use Icarus and `test/requirements.txt`.
For the proofs use `yowasp-yosys` and `z3-solver`. The `yowasp-sby` command calls `yosys` and
`yosys-smtbmc` by those names. With only YoWASP installed, put two executable shell wrappers on
`PATH` that run `exec yowasp-yosys "$@"` and `exec yowasp-yosys-smtbmc "$@"`, respectively.

```sh
# model and FPGA host tests, no board needed
python3 -m pytest -q model fpga/host/test_t1host.py

# CI tests on RTL
(cd test && make)

# generate the main scenario, then replay it on RTL with either simulator
(cd sim && python3 gen_script.py)
(cd sim && iverilog -g2012 -o tb.vvp tb_t1.v ../src/*.v && vvp tb.vvp)
(cd sim && verilator --cc --exe --build --timing --coverage -Wno-fatal \
    --top tb_t1 tb_t1.v ../src/*.v cov_main.cpp -o sim && ./obj_dir/sim)

# formal proofs and SPI reachability
(cd formal && yowasp-sby -f t1_core.sby)
(cd formal && yowasp-sby -f t1_spi.sby prove)
(cd formal && yowasp-sby -f t1_spi.sby cover)
```

The Verilator 5 build on macOS can fail in a path containing Cyrillic letters. In that case build
from a copy of the repository under an ASCII-only path.

## FPGA

[`fpga/`](fpga/README.md) has the build for the Tiny Tapeout FPGA breakout (iCE40UP5K: 2772 of 5280 logic cells, 20.70 MHz locally),
a PC program that drives T1 over SPI and compares every value with the model, and a test of that program against the RTL.
It has not been run on a board yet.

Comments in the Verilog, Python and shell sources are in English followed by the Russian original. The reports in
`sim/`, `formal/`, `experiments/` and `physical/` are in English, with the Russian originals next to them as `*.ru.md`.
The messages printed by the scripts and the testbench are in Russian.

## License

Apache-2.0, see [LICENSE](LICENSE).
