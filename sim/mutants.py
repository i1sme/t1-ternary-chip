"""Check of the tests themselves: one bug is injected into the RTL, and the scenario must catch it. / Проверка самих тестов: в RTL вносится одна ошибка, сценарий обязан её поймать."""
import subprocess, shutil, os, sys
# before running: python3 gen_script.py (script.hex and script_len.vh are needed)
# перед запуском: python3 gen_script.py (нужны script.hex и script_len.vh)
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # repository root / корень репозитория
MUTS = [
    ("(y_j <  m4)", "(y_j <= m4)"),
    ("(y_j > -m4)", "(y_j >= -m4)"),
    ("-lim_hi - 6'sd1;", "-lim_hi;"),
    ("(b_neg ? 2'b00 : 2'b01)", "2'b01"),
    ("lfsr_adv16[3] ^ lfsr_adv16[5]", "lfsr_adv16[3] ^ lfsr_adv16[4]"),
    ("(b_j == 8'sd127)  ? b_j", "1'b0 ? b_j"),
    ("latent < lim_hi", "latent <= lim_hi"),
    ("(!mode_b || fire)", "1'b1"),
    ("if (train) upd <= 1'b1;", "if (train && !mode_b) upd <= 1'b1;"),
    ("upd && ph && (i == 5'd31) && (e_pos || e_neg)", "upd && ph && (i == 5'd30) && (e_pos || e_neg)"),
    ("wire x_pos = !x_i[7] && (x_i != 8'sd0);", "wire x_pos = !x_i[7];"),
    ("~(8'hFF << kexp)", "~(8'hFE << kexp)"),
    # stage 8: shared read multiplexer and reset as a write of zero
    # этап 8: общий мультиплексор чтения и сброс через запись нуля
    ("bus_rdata = busy ? 8'h00 : {3'b000, cell_w};", "bus_rdata = {3'b000, cell_w};"),
    ("bus_rdata = busy ? 8'h00 : x_i_mux;", "bus_rdata = x_i_mux;"),
    ("wire [4:0] w_din = rst_n ? w_data    : 5'd0;", "wire [4:0] w_din = w_data;"),
    ("wire [7:0] x_din = rst_n ? bus_wdata : 8'd0;", "wire [7:0] x_din = bus_wdata;"),
    ("x_raddr = busy ? i : bus_addr[4:0];", "x_raddr = upd ? i : bus_addr[4:0];"),
    # two cycles per weight
    # два такта на вес
    ("always @(posedge clk) if (busy && !ph) begin cell_q <= cell_w; x_q <= x_i_mux; end", "always @(posedge clk) if (busy) begin cell_q <= cell_w; x_q <= x_i_mux; end"),
    ("wire       upd_w_we   = upd && ph &&", "wire       upd_w_we   = upd &&"),
    ("end else if (upd && ph) begin\n            lfsr", "end else if (upd) begin\n            lfsr"),
]
core = open(f"{SRC}/src/t1_core.v").read()
for n, (a, b) in enumerate(MUTS, 1):
    assert core.count(a) == 1, a
    d = f"/tmp/mut/m{n}"; shutil.rmtree(d, ignore_errors=True); os.makedirs(d + "/rtl")
    for f in ("tb_t1.v", "cov_main.cpp", "script.hex", "script_len.vh"): shutil.copy(f"{SRC}/sim/{f}", d)
    for f in ("t1_spi.v", "tt_um_i1sme_t1.v"): shutil.copy(f"{SRC}/src/{f}", d + "/rtl")
    open(d + "/rtl/t1_core.v", "w").write(core.replace(a, b))
    r = subprocess.run("verilator --cc --exe --build --timing --coverage -Wno-fatal --top tb_t1 tb_t1.v rtl/t1_core.v rtl/t1_spi.v rtl/tt_um_i1sme_t1.v cov_main.cpp -o sim",
                       shell=True, cwd=d, capture_output=True, text=True)
    if not os.path.exists(d + "/obj_dir/sim"):
        print(f"мутант {n}: НЕ СОБРАЛСЯ\n{r.stdout[-600:]}{r.stderr[-600:]}", flush=True); continue
    out = subprocess.run("./obj_dir/sim", cwd=d, capture_output=True, text=True).stdout
    verdict = [l for l in out.splitlines() if "ВСЕ ПРОВЕРКИ" in l or "ОШИБОК" in l]
    print(f"мутант {n} [{a} -> {b}]: {verdict[-1] if verdict else 'нет итога'}", flush=True)
