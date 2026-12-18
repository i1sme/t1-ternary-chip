# Physical design of T1, stage 8 (15 Dec 2026)

Русская версия: [PHYSICAL.ru.md](PHYSICAL.ru.md). The first table summarises the saved local run.
The sections that follow trace the changes leading to the final settings.

The top module was renamed from `tt_um_t1` to `tt_um_i1sme_t1` without changing the logic.
The saved Magic report (`results/drc.magic.rpt`) already uses the new name.

Physical design is the path from Verilog to the drawing of the chip layers (a GDS file). It is done by LibreLane,
the same tool set Tiny Tapeout uses to build projects: synthesis (Yosys), cell placement and wire
routing (OpenROAD), layout rule check (Magic DRC), layout versus schematic (Netgen LVS),
timing analysis (OpenSTA).

The run is local: Docker image `hpretl/iic-osic-tools` (LibreLane 3.1.0.dev8, PDK sky130A), settings from the
Tiny Tapeout `ttsky` template (4x2 tile block, 682.64 by 225.76 um, routing up to met4). The 40% variant passed the GitHub build
and Tiny Tapeout precheck on 15 Dec, and again on 18 Dec for commit `24b8a6f` (see the section on that build).

Run from the repository root. Choose a new build directory each time. The script stops if it already exists.

    bash physical/harden.sh /tmp/t1_harden_01   # about 25 minutes, output in /tmp/t1_harden_01/runs/run/final

## Saved local run (40% margin after placement)

| Check | Result |
| --- | --- |
| Routing | 0 violations, wire length 286 mm |
| Layout rules (Magic DRC) | 0 errors |
| Layout versus schematic (LVS) | match, 0 differences |
| Antennas | 0 violations, 25 diodes reported by `antenna_diodes_count` |
| Setup time, 32 ns target (25 MHz with 20% margin) | met in all 9 corners, worst slack +17.6 ns |
| Hold time | met in all 9 corners, worst slack +0.055 ns |
| Gate-level simulation | main scenario and long random scenario passed on the netlist of the GitHub build of `5d07c6d` (see below) |
| Cell area | 67 976 um2, 46% of the core area |
| Signal edges | 449 pins above 0.75 ns in the worst corner, no capacitance violations |
| Flip-flops | 1147 |
| Power estimate (`power__total`) | 4.08 mW |

A corner is a combination of conditions for which delays are computed: fast, typical or slow silicon,
temperature, voltage, and three variants of wire parasitics. The worst one for setup time is
slow silicon, 100 C, 1.60 V. The worst hold slack occurs on fast silicon at -40 C and 1.95 V
with minimum wire parasitics. Both extremes are in `results/timing_summary.rpt`.

The result files are in `results/`: `floorplan.png` (cells coloured by function, drawn by `render_layout.py`), `layout.png` (all layers at once; a flat colour, because the top power straps cover the cells), `timing_summary.rpt`, `metrics.csv`, the DRC report.
The GDS itself and the gate-level netlist are not stored in the repository (13 MB); `harden.sh` or the GitHub build regenerates them.

## GitHub build of commit `24b8a6f` (18 Dec 2026)

Tiny Tapeout workflow `gds` (ttsky27a, LibreLane 3.0.17), run 50230221984. The GDS build, the Tiny Tapeout precheck and the
cocotb test on the gate-level netlist (5 of 5) passed. The numbers are from `runs/wokwi/final/metrics.json` and the
post-route timing report in the `GDS_logs` artifact.

| Check | Result |
| --- | --- |
| Routing | 0 violations, wire length 267 mm |
| Layout rules (Magic DRC) | 0 errors |
| Layout versus schematic (LVS) | match, 0 differences |
| Antennas | 0 violations, 13 diodes |
| Setup time, 32 ns target | met in all 9 corners, worst slack +15.3 ns (slow silicon, 100 C, 1.60 V, maximum wire parasitics) |
| Hold time | met in all 9 corners, worst slack +0.098 ns (fast silicon, -40 C, 1.95 V, minimum wire parasitics) |
| Signal edges | 475 pins above 0.75 ns in the worst corner, worst 1.28 ns, none above 1.5 ns; 0 in the nominal typical corner; no capacitance violations |
| Cell area | 73 359 um2, 49% of the core area |
| Flip-flops | 1147 |
| Power estimate (`power__total`) | 3.03 mW |

Input synchronisers (`rst_s`, `spi.sck_s`, `spi.cs_s`, `spi.mosi_s`): between the first and the second stage there are
only hold buffers, no logic. The stages are 8 to 140 um apart. At 25 MHz the first stage has at least 23 ns to settle:
the worst setup slack is +15.3 ns at the 32 ns target, and the real period is 8 ns longer.

## What had to change in the RTL

The first run did not route: the wires took 97.5% of the available tracks, and detailed routing stopped at
80 thousand violations. The causes were in the way the memory was described, not in the settings.

1. The weight and input memories were read in two places: by the state machine (`w[idx]`) and by the bus (`w[bus_addr]`). Synthesis built
   two separate 128:1 multiplexers, and the output of every cell went to both. Now there is one multiplexer:
   during an operation the address comes from the state machine, otherwise from the bus.
2. Every memory bit had two gates around its flip-flop (reset and hold). Now reset is done
   as a write of zero to all cells at once, and synthesis picks a flip-flop with a built-in write enable.
3. The write address and the read address of the weight memory are now one signal with a shared decoder.

| | Before | After |
| --- | --- | --- |
| Area after LibreLane synthesis | 63 711 um2 | 50 891 um2 |
| Wire length (global routing estimate) | 885 mm | 396 mm |
| Track usage | 97.5%, overflow | 56% on the busiest layer, no overflow |

One consequence is visible from outside: a bus read of W and X memory during an operation now returns 0x00.
Before, this was not defined by the specification and was not checked. Now it is written in the specification,
checked by the scenario (section 10.9 in `sim/gen_script.py`) and formally proved (property C9).

After the change the RTL matched the model on the earlier main scenario (210 476 records) and on
200 000 random training steps. Formal proofs and mutation tests were repeated as well.

## What was changed in the LibreLane settings

The Tiny Tapeout template optimises timing for typical conditions only. With it the run passed DRC and LVS, but in the worst
corner a path was 7 ns short: chains of slow delay buffers had been inserted into long wires. Added to `config.json`:

- `RSZ_CORNERS`, `CTS_CORNERS`: optimise for the slow corner (setup) and the fast one (hold);
- `EXTRA_EXCLUDED_CELLS`: do not use the `clkdlybuf4s*` delay buffers to drive signals;
- `RUN_POST_GRT_RESIZER_TIMING`: one more optimisation pass after global routing;
- `DESIGN_REPAIR_*`, `GRT_DESIGN_REPAIR_*`: a larger margin for edges and capacitance, wire length limit of 250 um;
- `EXTRA_EXCLUDED_CELLS`: the weakest buffers `buf_1` and `clkbuf_1` are also forbidden;
- `RUN_POST_GRT_DESIGN_REPAIR`: an edge repair pass after global routing.

## Gate-level simulation

The final netlist `tt_um_i1sme_t1.nl.v` (gates and flip-flops after routing, with all buffers) was run with the same testbench
and the same scenario as the RTL at the time, on the cell models from the PDK.
To repeat with today's scenario, run `python3 gen_script.py` in `sim/` first. The default netlist
name is `gate_level_netlist.v`. Pass the actual name if it differs.

    # inside the iic-osic-tools image, in sim/ with tb_t1.v, script.hex, script_len.vh and tt_um_i1sme_t1.nl.v
    bash run_gl.sh tt_um_i1sme_t1.nl.v   # Verilator 5.054, about 8 minutes

For the long scenario run `python3 gen_long.py` and add `-DLONG` to the `verilator` command in `run_gl.sh`.

The earlier scenario (210 476 records, 1364 starts) passed on the local netlist. On 18 Dec 2026 the netlist of the GitHub
build of `5d07c6d` (`runs/wokwi/final/nl/tt_um_i1sme_t1.nl.v` in the `GDS_logs` artifact) was run with the cell models of
the same PDK version as in that build (sky130 `8afc834`, fetched with `ciel` without Docker), Verilator 5.054:

| Scenario | Result | Run time |
| --- | --- | --- |
| Main, `script.hex`: 210 653 records, 1365 starts | all checks passed | 3 min |
| Long random, `long.hex` (`-DLONG`): 1 708 785 operations, 200 000 training steps | all checks passed | 27 min |

As a control, the same build with a wrong expected chip ID in `script.hex` stops with an error and exit code 1.

This is a check of the logic without delays: it shows that synthesis and routing did not change the behaviour.
Timing is checked by the static analysis above.

## What remains open

- Hold slack is small: +0.055 ns locally, +0.098 ns in the GitHub build of `24b8a6f`. If the RTL or the settings
  change, check it again in the `GDS_logs` artifact of the commit to be submitted.
- 449 pins exceed the 0.75 ns soft target in the worst corner and 5 in the nominal typical corner (GitHub build: 475 and 0).
- There is no gate-level simulation with delays (SDF).
- The local Tiny Tapeout template disables KLayout DRC.
- Power is an OpenSTA estimate without recorded signal activity.

## Slow signal edges (earlier one-cycle runs)

An edge (slew) is the time a signal takes to go from 0 to 1 or back. The LibreLane target is 0.75 ns. The delay tables
in the cell library end at 1.5 ns: if an edge is slower, the delay is an extrapolation of the table and less accurate.
A slow edge appears when a weak gate drives a long wire or many inputs.

The counts below are for the worst corner (slow silicon, 100 C, 1.60 V, largest wire parasitics), per cell pin.

| Run | Above 0.75 ns | Above 1.5 ns | Worst edge | Capacitance violations | Setup slack |
| --- | --- | --- | --- | --- | --- |
| Original (result of 15 Dec, morning) | 2980 | 87 | 3.02 ns | 18 | +2.93 ns |
| 1. `buf_1`, `clkbuf_1` forbidden, repair after global routing | 604 | 30 | 2.93 ns | 7 | +0.91 ns |
| 2. Same without the last timing optimisation pass | 653 | 67 | | 13 | +1.15 ns |
| 3. Run 1 with a 60% repair margin | 408 | 7 | 1.63 ns | 0 | -3.80 ns, not met |
| 4. Run 1 with weak multi-input gates forbidden | 457 | 34 | 2.21 ns | 10 | -3.66 ns, not met |

In typical conditions run 1 has 47 pins above 0.75 ns, 2 above 1.5 ns, worst 1.70 ns.

Cause of the original violations: three quarters came from `buf_1` buffers that the optimiser itself inserted into long wires.
After they were forbidden, 8 weak gates remained (`nor4_1`, `a2111oi_0`, `a222oi_1`), each driving one distant buffer:
the wire length was estimated during repair and came out longer after routing.

Settings alone cannot remove the rest: every buffer that sharpens an edge adds delay, and there is little timing slack.
The longest paths (about 30 ns out of 32 in the worst corner): reading a cell through the 128:1 multiplexer, comparing, writing
the new weight back to all cells (22 ns to the write bus and 7 more ns to distribute it), and read plus accumulate in the forward pass.
The complete solution is to split these paths with registers in the RTL, see the next section.

## Two cycles per weight (accepted 15 Dec 2026)

This variant is now the main one and lives in `src/`. Each weight is processed in two cycles: in the first
the cell and the input are read into registers, in the second comes the addition (forward pass) or the comparison and write (training).
A forward pass takes 260 cycles instead of 132 (10.4 us), a training step 516 instead of 260 (20.6 us).
For comparison: one SPI frame at 2 MHz lasts 12 us, loading 32 inputs about 400 us.

| | One cycle per weight (before 15 Dec 2026) | Two cycles per weight (earlier 60% run) |
| --- | --- | --- |
| Pins with an edge above 1.5 ns, worst corner | 30 | 0 |
| Pins with an edge above 0.75 ns, worst corner | 604 | 240 |
| Worst edge, worst corner | 2.93 ns | 1.40 ns |
| Worst edge, typical conditions | 1.70 ns | 0.85 ns |
| Capacitance violations | 7 | 0 |
| Setup slack at the 32 ns target | +0.91 ns | +2.39 ns (with the same settings as on the left: +11.3 ns) |
| Hold slack | +0.12 ns | +0.12 ns |
| Routing, DRC, LVS, antennas | clean | clean |
| Cell area | 70 640 um2 (47%) | 79 573 um2 (53%) |
| Flip-flops | 1133 | 1147 |

That run used 60% repair margins for edges and capacitance.
With the one-cycle RTL such margins broke setup time; here there is room for them. The area grew because of buffers.

The earlier main scenario (210 476 records) passed on RTL and gates. The long random run
(200 000 training steps) matched the model on RTL. Properties C1–C10 were adapted to two cycles per weight
and proved. The expanded main scenario now passes in Icarus and Verilator. See `sim/COVERAGE.md` and
`formal/README.md` for the current mutation results.

## GitHub build and final settings (15 Dec 2026)

The local runs used LibreLane 3.1.0.dev8, while the Tiny Tapeout build on GitHub (ttsky27a) uses LibreLane 3.0.17
with an older OpenROAD. The previous settings did not build there: the `OpenROAD.RepairDesignPostGPL` step stalled
on one net for nine minutes and failed. There were two causes, both found with trial builds on branches:

1. Without `buf_1` and `clkbuf_1` the old OpenROAD takes the delay cell `dlygate4sd3_1` as its weakest buffer.
   The `dlygate4sd*` and `dlymetal6s*` families are now excluded. Locally the same change raised setup slack from +2.39 to +11.3 ns.
2. A 60% edge margin in the post-placement step (`DESIGN_REPAIR_MAX_SLEW_PCT`) makes the old OpenROAD loop.
   With a 40% margin the build passes; without a margin too, but the edges are worse. Wire length and the capacitance margin are not involved.
   After global routing the margin stays at 60%.

| Margin after placement | 60% (before) | 40% (now) | default 20% |
| --- | --- | --- | --- |
| GitHub build (LibreLane 3.0.17) | fails | passes | passes |
| Worst edge, worst corner | 1.40 ns | 1.36 ns | 1.54 ns |
| Pins with an edge above 1.5 ns | 0 | 0 | 8 |
| Pins with an edge above 0.75 ns, worst corner | 240 | 449 | 653 |
| Worst edge, typical conditions | 0.85 ns | 0.81 ns | |
| Capacitance violations | 0 | 0 | 2 |
| Setup slack at 32 ns | +2.39 ns | +17.6 ns | +14.4 ns |
| Hold slack | +0.12 ns | +0.055 ns | +0.059 ns |
| Cell area | 79 573 um2 (53%) | 67 976 um2 (46%) | 67 267 um2 (45%) |

The physical metrics are from local runs (LibreLane 3.1.0.dev8). The files in `results/` are from the 40% variant.
On GitHub the 40% variant passed the GDS build (no setup, hold or capacitance violations; a warning about edges
above 0.75 ns in the slow corners only), the Tiny Tapeout precheck and the cocotb test on the gate-level netlist. The exact numbers of the
GitHub build may differ from the local ones because of the different OpenROAD version; they are in the `GDS_logs` artifact of the `gds` run
(`runs/wokwi/final/metrics.csv`). Hold slack became smaller locally (0.055 ns); in the GitHub build of `24b8a6f` it is +0.098 ns.
The `viewer` job needs GitHub Pages enabled (Source: GitHub Actions).
