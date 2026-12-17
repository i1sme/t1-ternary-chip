# RTL versus model, stages 5, 6 and 8 (updated 17 Dec 2026)

Русская версия: [COVERAGE.ru.md](COVERAGE.ru.md).

RTL: `src/t1_core.v` with training (modes A and B, LFSR, WLIM limits). Reference: `model/t1_chip.py`.
At stage 8 the memory in the RTL was reworked (shared read multiplexer, reset as a write of zero), and each weight is processed in two cycles
(forward pass 260 cycles, training step 516), so everything below was re-run on 17 Dec 2026 on this RTL.
The check of the final gate-level netlist is described in `physical/PHYSICAL.md`.

## What was run

| Run | Size | Icarus Verilog 13.0 | Verilator 5.054 |
| --- | --- | --- | --- |
| Main scenario `gen_script.py` | 210 653 script records, 1365 starts (forward pass and training) | passes, exit 0, about 28 min | passes, exit 0 |
| Long random `gen_long.py` | 1 708 785 script records, 100 000 training steps in mode A and 100 000 in mode B | not run (estimate: several hours) | passes, exit 0 |

The counts include waits and resets as well as SPI transfers. One record is one line of the scenario file.

In both simulators the full scenario with a deliberately wrong expected ID (`0x00` instead of `0xA1`)
reported one error and exited with code 1. Verilator wrote `coverage.dat` on success.

Main scenario: reset, all registers and the whole memory with direct and inverted patterns, non-existent addresses,
truncated SPI frames, frames with extra SCK cycles, directed checks of the forward pass and the training step (margin boundary at exactly 4*M,
saturation at every WLIM limit, weights beyond the limits, bias saturation, every k, code 10, zero LFSR,
memory reads during training, a STATUS check before the final result is ready (BUSY = 1, reserved bits zero, mask 0xE3) and a full comparison after completion),
300 random forward passes, 300 random training steps, three chains of 160 steps on the real dataset.

The long scenario covers criterion 3 of the specification (at least 100 000 random steps in each mode).
It passed in Verilator only. Every 64 steps and at the end of each mode, `rd_state()` checks W and
addresses `0x02` through `0x16` (including B, Y and the LFSR). It skips the X input memory.

## Coverage (Verilator, main scenario)

Verilator 5.054 recorded 38/38 line points, 112/112 branches, 499/501 expression points and 1667/1730 toggles
in the three RTL files, excluding the testbench. The two uncovered expression points belong to `_unused`.
The reserved outputs, padding bits of `thr_s`, `lim_hi` and `m4`, and the top bit of `k_mask` are constant. The testbench holds `ena` high.

## Mutation testing of the tests (`mutants.py`)

One bug is injected into `t1_core.v`, and the main scenario must catch it. Run of 17 Dec 2026 on the stage 8 RTL with two cycles per weight.
The SPI bug found formally at stage 6 (the bit counter did not stop) is also caught by the new scenario check.

| No. | Bug | Outcome |
| --- | --- | --- |
| 1 | `(y_j < m4) -> (y_j <= m4)` | caught (551 errors) |
| 2 | `(y_j > -m4) -> (y_j >= -m4)` | caught (459 errors) |
| 3 | `-lim_hi - 6'sd1; -> -lim_hi;` | caught (3028 errors) |
| 4 | `(b_neg ? 2'b00 : 2'b01) -> 2'b01` | caught (1455 errors) |
| 5 | `lfsr_adv16[3] ^ lfsr_adv16[5] -> lfsr_adv16[3] ^ lfsr_adv16[4]` | caught (4842 errors) |
| 6 | `(b_j == 8'sd127) ? b_j -> 1'b0 ? b_j` | caught (42 errors) |
| 7 | `latent < lim_hi -> latent <= lim_hi` | caught (7498 errors) |
| 8 | `(!mode_b \|\| fire) -> 1'b1` | caught (10061 errors) |
| 9 | `if (train) upd <= 1'b1; -> if (train && !mode_b) upd <= 1'b1;` | caught (6656 errors) |
| 10 | `upd && ph && (i == 5'd31) && (e_pos \|\| e_neg) -> upd && ph && (i == 5'd30) && (e_pos \|\| e_neg)` | not caught (all checks passed) |
| 11 | `wire x_pos = !x_i[7] && (x_i != 8'sd0); -> wire x_pos = !x_i[7];` | caught (7505 errors) |
| 12 | `~(8'hFF << kexp) -> ~(8'hFE << kexp)` | caught (3183 errors) |
| 13 | `bus_rdata = busy ? 8'h00 : {3'b000, cell_w}; -> bus_rdata = {3'b000, cell_w};` | caught (5 errors) |
| 14 | `bus_rdata = busy ? 8'h00 : x_i_mux; -> bus_rdata = x_i_mux;` | caught (3 errors) |
| 15 | `wire [4:0] w_din = rst_n ? w_data : 5'd0; -> wire [4:0] w_din = w_data;` | not caught (all checks passed) |
| 16 | `wire [7:0] x_din = rst_n ? bus_wdata : 8'd0; -> wire [7:0] x_din = bus_wdata;` | not caught (all checks passed) |
| 17 | `x_raddr = busy ? i : bus_addr[4:0]; -> x_raddr = upd ? i : bus_addr[4:0];` | caught (15310 errors) |
| 18 | `always @(posedge clk) if (busy && !ph) begin cell_q <= cell_w; x_q <= x_i_mux; end -> always @(posedge clk) if (busy) begin cell_q <= cell_w; x_q <= x_i_mux; end` | not caught (all checks passed) |
| 19 | `wire upd_w_we = upd && ph && -> wire upd_w_we = upd &&` | caught (8088 errors) |
| 20 | `end else if (upd && ph) begin lfsr -> end else if (upd) begin lfsr` | caught (4784 errors) |

16 of 20 caught. Build errors, unexpected exits and misses outside the four exceptions below give a nonzero exit code.

- Bug 10 updates the bias on weight 30 instead of 31. The error depends on the stored sum, so the final
  state is the same. A read of B while BUSY between those updates could distinguish the two versions.
- Bugs 15 and 16 (on reset, W and X memory get what is on the data bus instead of zero) are not visible from outside
  as long as reset lasts two cycles or more: the SPI slave clears the data bus itself on the first reset cycle.
  The testbench holds reset for 5 cycles. The difference would show only with a reset of exactly one cycle.
  Formal property C10 (state after any reset, even a one-cycle one) catches both.
- Bug 18 (the read registers update on every cycle of the operation, not only in the read phase) does not change the behaviour:
  the address does not change between the read phase and the compute phase, so the repeated read gives the same value. Equivalent mutant.

## Known gaps

- The main scenario checks reads during training (section 10.9). A 24-bit write takes 12 us at 2 MHz,
  longer than inference (10.4 us) but shorter than training (20.6 us) at 25 MHz. The cocotb test
  `test_operation_timing_and_busy_rules` in `test/test.py` checks that a write to SCRATCH during training
  is ignored. Formal properties C5, C8 and C9 cover writes, STATUS and memory reads respectively.
- A reset in the middle of an operation and a one-cycle reset are not checked by the scenario. Closed formally: property C10.
- Gate-level simulation runs without delays (it checks the logic of the netlist after routing). Timing is checked by static analysis, `physical/PHYSICAL.md`.

## How to reproduce

Run from `sim/`.

    python3 gen_script.py
    iverilog -g2012 -o tb.vvp tb_t1.v ../src/*.v && vvp tb.vvp
    verilator --cc --exe --build --timing --coverage -Wno-fatal --top tb_t1 tb_t1.v ../src/*.v cov_main.cpp -o sim
    ./obj_dir/sim && verilator_coverage --annotate ann --annotate-all coverage.dat
    # long run: python3 gen_long.py, then the same Verilator build with -DLONG
    # long.hex (12 MB) is not stored in the folder, it is rebuilt in a minute

The testbench prints its messages in Russian: `ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ` means "all checks passed", `ОШИБОК: N` means "N errors".
