"""Dataset for T1: four digits (0, 1, 2, 3) on a picture of 8 rows by 4 columns = 32 inputs.

Every sample is the reference drawing of a digit with distortions: some pixels are flipped
and noise is added to all of them. Input values are as in the chip: 8-bit signed.

Набор данных для T1: четыре цифры (0, 1, 2, 3) на картинке 8 строк на 4 столбца = 32 входа.

Каждый пример это эталонный рисунок цифры с помехами: часть пикселей перевёрнута
и ко всем добавлен шум. Значения входов как в чипе: 8 бит со знаком.
"""
import numpy as np

GLYPHS = {
    0: [".##.", "#..#", "#..#", "#..#", "#..#", "#..#", "#..#", ".##."],
    1: ["..#.", ".##.", "#.#.", "..#.", "..#.", "..#.", "..#.", "####"],
    2: [".##.", "#..#", "...#", "..#.", ".#..", "#...", "#...", "####"],
    3: ["###.", "...#", "...#", ".##.", "...#", "...#", "...#", "###."],
}
AMPLITUDE = 48      # pixel brightness: +48 filled, -48 empty / яркость пикселя: +48 закрашен, -48 пуст


def prototypes():
    return np.array([[AMPLITUDE if ch == "#" else -AMPLITUDE for row in GLYPHS[d] for ch in row]
                     for d in range(4)], dtype=np.int64)


def make(n, seed, flip=0.12, sigma=45.0):
    """n samples. flip: fraction of flipped pixels, sigma: noise strength. / n примеров. flip: доля перевёрнутых пикселей, sigma: сила шума."""
    rng = np.random.default_rng(seed)
    labels = rng.integers(0, 4, n)
    x = prototypes()[labels].astype(np.float64)
    x *= np.where(rng.random(x.shape) < flip, -1.0, 1.0)
    x += rng.normal(0.0, sigma, x.shape)
    return np.clip(np.rint(x), -128, 127).astype(np.int64), labels
