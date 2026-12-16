"""Training on the exact chip model (model/t1_chip.py, with the real LFSR).
Confirms the numbers from the quick exploration in explore.py for the chosen settings.

Обучение на точной модели чипа (model/t1_chip.py, с настоящим LFSR).
Подтверждает числа из быстрой разведки explore.py на выбранных настройках.
"""
import sys, random
import numpy as np
sys.path.insert(0, "../model")
from t1_chip import T1Chip
from t1_model import to_signed
from dataset import make

CONFIGS = {                     # mode: CTRL bits, threshold T, margin M (multiplied by 4 in the chip), k / режим: биты CTRL, порог T, запас M (в чипе умножается на 4), k
    "A":           dict(ctrl=0b0010, thr=7, margin=128, k=0),
    "B":           dict(ctrl=0b0110, thr=0, margin=16,  k=6),
}


def trits(chip):
    w = np.zeros(128, dtype=np.int64)
    for n, cell in enumerate(chip.cells):
        code = chip._trit_code(cell)
        w[n] = {0: 0, 1: 1, 3: -1, 2: 0}[code]
    return w.reshape(4, 32)


def accuracy(chip, x, y):
    b = np.array(chip.core.b)
    return float(np.mean(np.argmax(x @ trits(chip).T + b, axis=1) == y))


def train(cfg, x_tr, y_tr, x_te, y_te, seed, epochs=5):
    chip = T1Chip()
    chip.write(0x04, cfg["thr"]); chip.write(0x05, cfg["margin"]); chip.write(0x06, cfg["k"])
    chip.write(0x14, (0xACE1 + 977 * seed) & 0xFF); chip.write(0x15, ((0xACE1 + 977 * seed) >> 8) & 0xFF)
    chip.mode_b = (cfg["ctrl"] >> 2) & 1
    order = list(range(len(x_tr))); rng = random.Random(seed)
    accs = []
    for ep in range(epochs):
        rng.shuffle(order)
        for n in order:
            for i in range(32): chip.core.x[i] = int(x_tr[n][i])   # same as writing the X registers / то же, что запись в регистры X
            chip.label = int(y_tr[n])
            chip.write(0x01, cfg["ctrl"])
        accs.append(accuracy(chip, x_te, y_te))
    return accs


if __name__ == "__main__":
    for flip, sigma in ((0.12, 45.0), (0.05, 30.0)):
        x_tr, y_tr = make(2000, 100, flip, sigma)
        x_te, y_te = make(4000, 200, flip, sigma)
        print(f"помехи: flip={flip}, sigma={sigma}")
        for name, cfg in CONFIGS.items():
            finals = [train(cfg, x_tr, y_tr, x_te, y_te, s)[-1] for s in range(4)]
            print(f"  {name:12s} точность после 5 эпох: средняя {np.mean(finals):.3f}, от {min(finals):.3f} до {max(finals):.3f}")
