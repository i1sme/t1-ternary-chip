"""Latent weight as a counter of n balanced-ternary trits.
Range: -(3^n-1)/2 .. +(3^n-1)/2. Working weight = the top trit of the counter,
that is +1 for values >= (3^(n-1)+1)/2, -1 for <= -(3^(n-1)+1)/2, otherwise 0.
Compared with the binary limits of mode A (-2^(b-1) .. 2^(b-1)-1) at the best threshold T.
The learning rule is the same as in explore.py (mode A). Usage: python3 trit_counter.py flip sigma

Скрытый вес как счётчик из n тритов уравновешенной троичной системы.
Диапазон: -(3^n-1)/2 .. +(3^n-1)/2. Рабочий вес = старший трит счётчика,
то есть +1 при значении >= (3^(n-1)+1)/2, -1 при <= -(3^(n-1)+1)/2, иначе 0.
Сравнение с двоичными границами режима A (-2^(b-1) .. 2^(b-1)-1) при лучшем пороге T.
Правило обучения то же, что в explore.py (режим A). Запуск: python3 trit_counter.py flip sigma
"""
import sys
import numpy as np
from dataset import make

N_IN, N_OUT = 32, 4


def run(x_tr, y_tr, x_te, y_te, epochs, seed, lo, hi, T, M):
    rng = np.random.default_rng(seed)
    lat = np.zeros((N_OUT, N_IN), dtype=np.int64)
    b = np.zeros(N_OUT, dtype=np.int64)
    w = lambda: (lat >= T).astype(np.int64) - (lat <= -T).astype(np.int64)
    accs = []
    for ep in range(epochs):
        for n in rng.permutation(len(x_tr)):
            x, c = x_tr[n], y_tr[n]
            yv = w() @ x + b
            e = np.zeros(N_OUT, dtype=np.int64)
            for j in range(N_OUT):
                if j == c and yv[j] < M:      e[j] = 1
                elif j != c and yv[j] > -M:   e[j] = -1
            lat[:] = np.clip(lat + np.outer(e, np.sign(x)), lo, hi)
            b[:] = np.clip(b + e, -128, 127)
        accs.append(float(np.mean(np.argmax(x_te @ w().T + b, axis=1) == y_te)))
    return np.mean(accs[-2:])


if __name__ == "__main__":
    flip, sigma = float(sys.argv[1]), float(sys.argv[2])
    x_tr, y_tr = make(2000, 100, flip, sigma)
    x_te, y_te = make(4000, 200, flip, sigma)
    seeds, Ms = range(8), [0, 64, 255, 512, 1024]

    def best(lo, hi, Ts):
        out = []
        for T in Ts:
            for M in Ms:
                f = [run(x_tr, y_tr, x_te, y_te, 5, s, lo, hi, T, M) for s in seeds]
                out.append((np.mean(f), np.min(f), np.max(f), T, M))
        return max(out)

    print(f"помехи: flip={flip}, sigma={sigma}")
    for n in (1, 2, 3, 4):
        L, T = (3 ** n - 1) // 2, (3 ** (n - 1) + 1) // 2
        m, lo_, hi_, T_, M_ = best(-L, L, [T])
        print(f"  {n} трит(а), {3**n} состояний, +-{L}, T={T} (старший трит): {m:.3f} ({lo_:.3f}-{hi_:.3f}), M={M_}")
    for L in (4, 13):
        m, lo_, hi_, T_, M_ = best(-L, L, range(1, L + 1))
        print(f"  границы +-{L}, лучший порог T={T_}: {m:.3f} ({lo_:.3f}-{hi_:.3f}), M={M_}")
    for bits in (2, 3, 4, 5):
        lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
        m, lo_, hi_, T_, M_ = best(lo, hi, range(1, hi + 1))
        print(f"  {bits} бит, {1<<bits} состояний, {lo}..{hi}, лучший T={T_}: {m:.3f} ({lo_:.3f}-{hi_:.3f}), M={M_}")
