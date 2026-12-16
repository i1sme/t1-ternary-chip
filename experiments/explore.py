"""Quick comparison of the training modes (numpy). The arithmetic is the same as in the chip,
but randomness in mode B comes from numpy and not from the LFSR: this is exploration, not the reference.

Быстрое сравнение режимов обучения (numpy). Арифметика та же, что в чипе,
но случайность в режиме B берётся из numpy, а не из LFSR: это разведка, а не эталон.
"""
import sys, itertools
import numpy as np
from dataset import make

N_IN, N_OUT = 32, 4


def run(mode, x_tr, y_tr, x_te, y_te, epochs, seed, T=4, M=64, k=3, lat_bits=5):
    rng = np.random.default_rng(seed)
    lat = np.zeros((N_OUT, N_IN), dtype=np.int64)       # mode A and "ordinary weights": latent weight / режим A и "обычные веса": скрытый вес
    trit = np.zeros((N_OUT, N_IN), dtype=np.int64)      # mode B: the trit itself / режим B: сам трит
    b = np.zeros(N_OUT, dtype=np.int64)
    lo, hi = -(1 << (lat_bits - 1)), (1 << (lat_bits - 1)) - 1

    def weights():
        if mode == "A":    return (lat >= T).astype(np.int64) - (lat <= -T).astype(np.int64)
        if mode in ("B", "B2"): return trit
        return lat                                      # "full": ordinary multi-bit weights / "full": обычные многобитные веса

    def accuracy(x, y):
        return float(np.mean(np.argmax(x @ weights().T + b, axis=1) == y))

    hist = []
    for ep in range(epochs):
        for n in rng.permutation(len(x_tr)):
            x, c = x_tr[n], y_tr[n]
            yv = weights() @ x + b
            e = np.zeros(N_OUT, dtype=np.int64)
            for j in range(N_OUT):
                if j == c and yv[j] < M:        e[j] = 1
                elif j != c and yv[j] > -M:     e[j] = -1
            d = np.outer(e, np.sign(x))                  # update direction of every weight / направление обновления каждого веса
            if mode in ("B", "B2"):
                if mode == "B":                           # step with constant probability 2^-k / шаг с постоянной вероятностью 2^-k
                    fire = rng.random(d.shape) < 2.0 ** -k
                else:                                     # B2: step probability proportional to |x_i| / B2: вероятность шага пропорциональна |x_i|
                    fire = rng.random(d.shape) < (np.abs(x) / 128.0) * 2.0 ** -k
                trit[:] = np.clip(trit + d * fire, -1, 1)
            elif mode == "A":
                lat[:] = np.clip(lat + d, lo, hi)
            else:
                lat[:] = lat + d
            b[:] = np.clip(b + e, -128, 127)
        hist.append(accuracy(x_te, y_te))
    return hist


if __name__ == "__main__":
    flip, sigma = float(sys.argv[1]), float(sys.argv[2])
    seeds = range(8)
    x_tr, y_tr = make(2000, 100, flip, sigma)
    x_te, y_te = make(4000, 200, flip, sigma)
    Ms = [0, 64, 255, 512, 1024]
    def score(mode, **kw):
        finals = [np.mean(run(mode, x_tr, y_tr, x_te, y_te, 5, s, **kw)[-2:]) for s in seeds]
        return np.mean(finals), np.min(finals)
    print(f"помехи: flip={flip}, sigma={sigma}")
    res = {}
    for M in Ms:
        res[("full", M)] = score("full", M=M)
    for T, M in itertools.product([1, 2, 4, 8, 12], Ms):
        res[("A", T, M)] = score("A", T=T, M=M)
    for k, M in itertools.product([0, 1, 2, 3, 4, 5, 6, 7], Ms):
        res[("B", k, M)] = score("B", k=k, M=M)
    for mode in ("full", "A", "B"):
        rows = sorted(((v, key) for key, v in res.items() if key[0] == mode), reverse=True)[:4]
        for (mean, worst), key in rows:
            print(f"  {key}: средняя {mean:.3f}, худшая {worst:.3f}")
