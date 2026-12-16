"""Long random training check (specification criterion 3): at least 100 000 steps in each mode.

The steps form a chain: the chip state is not reloaded, so any divergence from the model
persists and shows up at the comparisons. Every step changes two inputs and the label and reads one
random address. Every 64 steps the whole state is compared. Every 256 steps the settings,
the LFSR seed and some weights and biases change, so that weights do not freeze at the limits.
The line format is the same as in gen_script.py. Usage: python3 gen_long.py [steps per mode]

Длинная случайная проверка обучения (критерий 3 спецификации): не менее 100 000 шагов в каждом режиме.

Шаги идут цепочкой: состояние чипа не перезагружается, поэтому любое расхождение с моделью
сохраняется и всплывает на сверках. На каждом шаге меняются два входа и метка и читается один
случайный адрес. Каждые 64 шага сверяется всё состояние. Каждые 256 шагов меняются настройки,
зерно LFSR и часть весов и смещений, чтобы веса не застывали на границах.
Формат строк тот же, что у gen_script.py. Запуск: python3 gen_long.py [шагов на режим]
"""
import random, sys
sys.path.insert(0, "../model")
from t1_chip import T1Chip

STEPS = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000
WR, RD, WAIT, RST = 0, 1, 2, 3
chip, ops, starts = T1Chip(), [], 0
rng = random.Random(51214)

def wr(a, d):
    global starts
    chip.write(a, d); ops.append((WR, a, d & 0xFF))
    if a == 0x01 and d & 3:
        starts += 1; ops.append((WAIT, 0, 0))
def rd(a): ops.append((RD, a, chip.read(a)))
def rd_state():
    for a in list(range(0x80, 0x100)) + list(range(0x10, 0x17)) + list(range(0x02, 0x10)): rd(a)
def x_value(): return rng.choice([0, 1, -1, 127, -128, rng.randint(-128, 127), rng.randint(-128, 127), rng.randint(-20, 20)])
STATE_ADDRS = list(range(0x80, 0x100)) + list(range(0x08, 0x16)) + [0x02]

ops.append((RST, 0, 0)); chip.reset()
for mode_b in (0, 1):
    for step in range(STEPS):
        if step % 256 == 0:
            wr(0x05, rng.choice([0, 1, 4, 16, 64, 128, 255, rng.randint(0, 255)]))
            wr(0x06, rng.randint(0, 7)); wr(0x04, rng.randint(0, 15)); wr(0x16, rng.randint(0, 31))
            wr(0x14, rng.randint(0, 255)); wr(0x15, rng.randint(0, 255))
            for _ in range(16): wr(0x80 + rng.randint(0, 127), rng.randint(0, 31))
            for i in range(32): wr(0x20 + i, x_value())
            wr(0x10 + rng.randint(0, 3), rng.choice([127, -128, rng.randint(-128, 127)]))
        wr(0x20 + rng.randint(0, 31), x_value()); wr(0x20 + rng.randint(0, 31), x_value())
        wr(0x03, rng.randint(0, 3))
        wr(0x01, (mode_b << 2) | 2)
        rd(rng.choice(STATE_ADDRS))
        if step % 64 == 63: rd_state()
    rd_state()

open("long.hex", "w").write("\n".join(f"{o:02x}{a:02x}{d:02x}" for o, a, d in ops) + "\n")
open("long_len.vh", "w").write(f"localparam N_OPS = {len(ops)};\nlocalparam N_STARTS = {starts};\n")
print(len(ops), "операций,", starts, "шагов обучения")
