"""Check of the tests themselves: one bug is injected into the RTL, and the scenario must catch it. / Проверка самих тестов: в RTL вносится одна ошибка, сценарий обязан её поймать."""
import subprocess, shutil, os, tempfile
from concurrent.futures import ThreadPoolExecutor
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
# Equivalent under this testbench's timing (see COVERAGE.md).
EQUIVALENT = {
    10: "bias timing does not affect the result",
    15: "SPI clears W write data during multi-cycle reset",
    16: "SPI clears X write data during multi-cycle reset",
    18: "second read uses the same address",
}


def run(n=None):
    label = "Базовый прогон" if n is None else f"мутант {n}"
    rtl = core
    if n is not None:
        a, b = MUTS[n - 1]
        assert core.count(a) == 1, a
        rtl = core.replace(a, b)
    with tempfile.TemporaryDirectory(dir="/tmp") as d:
        os.mkdir(d + "/rtl")
        for f in ("tb_t1.v", "cov_main.cpp", "script.hex", "script_len.vh"):
            shutil.copy(f"{SRC}/sim/{f}", d)
        for f in ("t1_spi.v", "tt_um_i1sme_t1.v"):
            shutil.copy(f"{SRC}/src/{f}", d + "/rtl")
        with open(d + "/rtl/t1_core.v", "w") as f:
            f.write(rtl)
        r = subprocess.run(["verilator", "--cc", "--exe", "--build", "--timing", "--coverage",
                            "-Wno-fatal", "--top", "tb_t1", "tb_t1.v", "rtl/t1_core.v", "rtl/t1_spi.v",
                            "rtl/tt_um_i1sme_t1.v", "cov_main.cpp", "-o", "sim"],
                           cwd=d, capture_output=True, text=True)
        if r.returncode:
            print(f"{label}: НЕ СОБРАЛСЯ\n{r.stdout[-600:]}{r.stderr[-600:]}", flush=True)
            return "ERROR"
        r = subprocess.run("./obj_dir/sim", cwd=d, capture_output=True, text=True)
        summary = next((line for line in r.stdout.splitlines() if line.startswith("ОШИБОК:")), "")
        passed = r.returncode == 0 and "ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ" in r.stdout
        detail = summary or EQUIVALENT.get(n, "")
        if n is None:
            verdict = "PASS" if passed else "ERROR"
        elif r.returncode and "BUSY timeout: operation " in r.stdout + r.stderr:
            verdict = "CAUGHT"
            detail = "BUSY timeout ($fatal)"
        elif r.returncode == 1 and summary:
            verdict = "CAUGHT"
        elif passed:
            verdict = "EQUIVALENT" if n in EQUIVALENT else "MISSED"
        else:
            verdict = "ERROR"
        if verdict in ("ERROR", "MISSED"):
            detail = f"rc={r.returncode} " + (r.stdout + r.stderr)[-400:]
        print(f"{label}: {verdict} {detail}".rstrip(), flush=True)
        return verdict


if __name__ == "__main__":
    if run() != "PASS":
        raise SystemExit(1)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run, range(1, len(MUTS) + 1)))
    print(f"Поймано {results.count('CAUGHT')}/{len(MUTS)}, эквивалентных {results.count('EQUIVALENT')}, "
          f"пропущено {results.count('MISSED')}, ошибок {results.count('ERROR')}")
    raise SystemExit(int("ERROR" in results or "MISSED" in results))
