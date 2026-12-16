"""Check of the properties themselves: one bug is injected into the RTL, and the formal proof must fail.
Run from the formal folder: python3 mutants.py   (needs yowasp-sby, yosys, z3 in PATH)

Проверка самих свойств: в RTL вносится одна ошибка, формальное доказательство обязано сломаться.
Запуск из папки formal: python3 mutants.py   (нужны yowasp-sby, yosys, z3 в PATH)
"""
import subprocess, shutil, os
HERE = os.path.dirname(os.path.abspath(__file__)); RTL = os.path.join(HERE, "..", "src")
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
]
for n, (mod, a, b, what) in enumerate(MUTS, 1):
    d = f"/tmp/fmut/m{n}"; shutil.rmtree(d, ignore_errors=True); os.makedirs(d + "/src"); os.makedirs(d + "/formal")
    for f in os.listdir(RTL):
        s = open(os.path.join(RTL, f)).read()
        if f == mod + ".v":
            assert s.count(a) == 1, a
            s = s.replace(a, b)
        open(f"{d}/src/{f}", "w").write(s)
    shutil.copy(os.path.join(HERE, mod + ".sby"), d + "/formal")
    r = subprocess.run(f"yowasp-sby -f {mod}.sby" + (" prove" if mod == "t1_spi" else ""), shell=True, cwd=d + "/formal", capture_output=True, text=True)
    last = [l for l in r.stdout.splitlines() if "DONE" in l]
    verdict = last[-1].split("DONE")[1].strip() if last else "нет итога"
    print(f"{n}. {mod}: {what}: {'поймана' if 'FAIL' in verdict or 'UNKNOWN' in verdict else 'НЕ ПОЙМАНА'} {verdict}", flush=True)
