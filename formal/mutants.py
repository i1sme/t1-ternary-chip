"""Check of the properties themselves: one bug is injected into the RTL, and the formal proof must fail.
Run from the formal folder: python3 mutants.py   (needs yowasp-sby, yosys, z3 in PATH)

Проверка самих свойств: в RTL вносится одна ошибка, формальное доказательство обязано сломаться.
Запуск из папки formal: python3 mutants.py   (нужны yowasp-sby, yosys, z3 в PATH)
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
RTL = HERE.parent / "src"
TIMEOUT = 120
MUTS = [
    ("t1_core", "wire mem_we = bus_we && !busy;", "wire mem_we = bus_we;", "запись во время операции"),
    ("t1_core", "acc > best_y", "acc >= best_y", "при равенстве побеждает больший номер"),
    ("t1_core", "if (mode_b && b_bad) err <= 1'b1;", "if (mode_b && b_bad && i != 5'd7) err <= 1'b1;", "код 10 пропущен на одном входе"),
    ("t1_core", "(b_j == 8'sd127)  ? b_j", "1'b0 ? b_j", "смещение переполняется"),
    ("t1_core", "latent < lim_hi", "latent <= lim_hi", "скрытый вес выходит за границу"),
    ("t1_core", "(b_neg ? 2'b00 : 2'b01)", "(b_neg ? 2'b10 : 2'b01)", "обучение пишет недопустимый код"),
    ("t1_core", "if (i == 5'd31) last <= 1'b1;", "if (i == 5'd30) last <= 1'b1;", "нейрон читает 31 вход"),
    ("t1_core", "if (idx == 7'd127) begin", "if (idx == 7'd126) begin", "обход весов на такт короче"),
    ("t1_core", "else if (busy && !upd && last && j == g) y[g] <= acc;", "else if (busy && !upd && j == g) y[g] <= acc;", "сумма пишется раньше времени"),
    ("t1_core", "wire start  = mem_we && (bus_addr == 8'h01)", "wire start  = bus_we && (bus_addr == 8'h01)", "повторный запуск во время операции"),
    ("t1_core", "bus_rdata = busy ? 8'h00 : x_i_mux;", "bus_rdata = x_i_mux;", "чтение X во время операции отдаёт чужую ячейку"),
    ("t1_core", "wire [4:0] w_din = rst_n ? w_data    : 5'd0;", "wire [4:0] w_din = w_data;", "сброс не обнуляет веса"),
    ("t1_spi",  "if (sck_rise && bitcnt != 5'd24) begin", "if (sck_rise) begin", "лишние такты SCK считаются"),
    ("t1_spi",  "if (bitcnt == 5'd16) shift_out <= bus_rdata;", "if (bitcnt == 5'd17) shift_out <= bus_rdata;", "ответ чтения сдвинут на бит"),
    ("t1_spi",  "bus_we    <= is_write;", "bus_we    <= 1'b1;", "чтение вызывает запись"),
    ("t1_core", "scratch <= 8'h00;", "scratch <= 8'h01;", "сброс оставляет ненулевой scratch"),
    ("t1_core", "(bus_wdata[0] || bus_wdata[1])", "bus_wdata[1]", "игнорируется запуск прямого прохода"),
    ("t1_core", "train <= bus_wdata[1];", "train <= bus_wdata[0];", "перепутаны типы операции"),
    ("t1_core", "upd && ph && (i == 5'd31)", "upd && ph && (i >= 5'd30)", "две записи смещения"),
    ("t1_core", "lfsr <= lfsr_adv16(lfsr);", "lfsr <= lfsr;", "нет продвижения LFSR"),
    ("t1_core", "if (bus_addr == 8'h14) lfsr", "if (bus_addr == 8'h17) lfsr", "посторонняя запись меняет LFSR"),
]

# Directed bus writes after reset for deep BMC. Only inputs are constrained,
# never DUT state or assertions. Depth includes reset, setup and the failing edge.
STIMULI = {
    1: (8, [0x0101, 0x0701]),                    # write during BUSY
    2: (140, [0x0101]),                          # all sums equal
    3: (26, [0x8702, 0x0105]),                   # illegal trit at i=7
    4: (335, [0x107F, 0x05FF, 0x0102]),         # positive error at maximum bias
    5: (275, [0x800F, 0x2001, 0x05FF, 0x0102]), # positive update at WLIM
    6: (275, [0x8003, 0x2001, 0x05FF, 0x0106]), # -1 trit, positive update
    7: (70, [0x0101]),
    8: (522, [0x0102]),
    9: (10, [0x1001, 0x0101]),                   # nonzero initial accumulator
    10: (8, [0x0101, 0x0102]),
    11: (8, [0x2001, 0x0101, 0x2000]),
    19: (335, [0x05FF, 0x0102]),
    20: (270, [0x0102]),
}


def bmc_config(n, mod, src):
    depth, writes = STIMULI.get(n, (12, []))
    top = mod
    if mod == "t1_spi":
        # A read with nonzero reply data and extra clocks after bit 24.
        depth = 64
        stimulus = """
    t1_spi dut(.clk(clk), .rst_n(t >= 4), .cs_n(t < 6), .sck(t[0]),
               .mosi(1'b0), .bus_rdata(8'hA5));"""
    elif writes:
        cases = "\n".join(f"        {i}: frame = 16'h{v:04x};" for i, v in enumerate(writes, 1))
        stimulus = f"""
    reg [15:0] frame;
    always @(*) case (t)
{cases}
        default: frame = 0;
    endcase
    t1_core dut(.clk(clk), .rst_n(t != 0), .bus_we(t != 0 && t <= {len(writes)}),
                .bus_addr(frame[15:8]), .bus_wdata(frame[7:0]));"""
    else:
        stimulus = ""
    if stimulus:
        top = "witness"
        with src.open("a") as f:
            f.write(f"""
module witness(input clk);
    reg [9:0] t = 0;
    always @(posedge clk) t <= t + 1;
{stimulus}
endmodule
""")
    return f"""[options]
mode bmc
depth {depth}
[engines]
smtbmc --nopresat z3
[script]
read_verilog -formal {mod}.v
prep -top {top} -flatten
memory_map
opt -full
[files]
../src/{mod}.v
"""


def check(folder, name, config, args, deadline):
    remaining = int(deadline - time.monotonic())
    if remaining <= 0:
        return "TIMEOUT"
    # SBY owns the solver processes. Give it the deadline so it stops them too.
    config = config.replace("[options]", f"[options]\ntimeout {remaining}")
    (folder / (name + ".sby")).write_text(config)
    command = ["yowasp-sby", "-d", name, name + ".sby", *args]
    with subprocess.Popen(command, cwd=folder, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True) as proc:
        try:
            log, _ = proc.communicate(timeout=remaining + 5)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
            return "TIMEOUT"
    status = folder / name / "status"
    fields = status.read_text().split() if status.exists() else []
    verdict = fields[0] if fields else "ERROR"
    if verdict == "TIMEOUT" or (verdict, proc.returncode) in {("PASS", 0), ("UNKNOWN", 4)}:
        return verdict
    if verdict == "FAIL" and proc.returncode == 2 and (folder / name / "engine_0/trace.vcd").is_file():
        return "FAIL"
    print(log[-800:], flush=True)
    return "ERROR"


def run(n):
    try:
        return run_case(MUTS[n - 1][0], n)
    except (OSError, ValueError) as exc:
        print(f"{n}. ERROR: {exc}", flush=True)
        return "ERROR", "ERROR"


def run_case(mod, n=None):
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        folder = Path(tmp) / "formal"
        folder.mkdir()
        src = Path(tmp) / "src" / (mod + ".v")
        src.parent.mkdir()
        rtl = (RTL / src.name).read_text()
        if n is not None:
            _, a, b, what = MUTS[n - 1]
            if rtl.count(a) != 1:
                raise ValueError(f"mutation {n}: expected one occurrence of {a}")
            rtl = rtl.replace(a, b)
        src.write_text(rtl)
        deadline = time.monotonic() + TIMEOUT
        args = ["prove"] if mod == "t1_spi" else []
        proof = check(folder, "proof", (HERE / (mod + ".sby")).read_text(), args, deadline)
        if n is None:
            print(f"Базовый прогон {mod}: prove={proof}", flush=True)
            return proof, proof
        final = proof
        if proof == "UNKNOWN":
            config = bmc_config(n, mod, src)
            bounded = check(folder, "bounded", config, [], deadline)
            # A bounded PASS does not settle an inconclusive proof.
            final = "UNKNOWN" if bounded == "PASS" else bounded
        detail = f", bmc={bounded}" if proof == "UNKNOWN" else ""
        print(f"{n}. {mod}: {what}: prove={proof}{detail} => {final}", flush=True)
        return proof, final


if __name__ == "__main__":
    for mod in sorted({mutation[0] for mutation in MUTS}):
        proof, _ = run_case(mod)
        if proof != "PASS":
            raise SystemExit(1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        proofs, results = zip(*pool.map(run, range(1, len(MUTS) + 1)))
    for label, outcomes in (("prove", proofs), ("итог", results)):
        counts = Counter(outcomes)
        print(label, " ".join(f"{key}={counts[key]}" for key in ("PASS", "FAIL", "UNKNOWN", "ERROR", "TIMEOUT")))
    raise SystemExit(int(any(result != "FAIL" for result in results)))
