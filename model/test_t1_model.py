"""Tests of the reference inference model of T1. Usage: python3 test_t1_model.py / Тесты эталонной модели инференса T1. Запуск: python3 test_t1_model.py"""
import random
from t1_model import T1Model, N_IN, N_OUT, encode_trit, decode_trit, to_signed


def load(m, weights, biases, inputs):
    for j in range(N_OUT):
        m.write_bias(j, biases[j])
        for i in range(N_IN):
            m.write_weight(j, i, encode_trit(weights[j][i]))
    for i in range(N_IN):
        m.write_input(i, inputs[i])


def test_trit_codes():
    for v in (-1, 0, 1):
        assert decode_trit(encode_trit(v)) == (v, False)
    assert decode_trit(0b10) == (0, True)


def test_reset_state():
    m = T1Model()
    assert m.infer() == 0 and m.y == [0, 0, 0, 0] and not m.err


def test_hand_example():
    # Worked example: x = (5, -3, 7, 2), t = (+1, 0, -1, +1) -> sum 0
    # Пример из переписки: x = (5, -3, 7, 2), t = (+1, 0, -1, +1) -> сумма 0
    m = T1Model()
    w = [[0] * N_IN for _ in range(N_OUT)]
    w[1][:4] = [1, 0, -1, 1]
    x = [5, -3, 7, 2] + [0] * (N_IN - 4)
    load(m, w, [0, 3, 0, 0], x)
    assert m.infer() == 1          # neuron 1: 5 - 7 + 2 + bias 3 = 3 / нейрон 1: 5 - 7 + 2 + смещение 3 = 3
    assert m.y == [0, 3, 0, 0]


def test_extremes_fit_16_bits():
    # Largest sum by magnitude: 32 inputs of -128, all weights -1, bias +127
    # Самая большая по модулю сумма: 32 входа по -128, все веса -1, смещение +127
    m = T1Model()
    load(m, [[-1] * N_IN] * N_OUT, [127] * N_OUT, [-128] * N_IN)
    m.infer()
    assert m.y[0] == 32 * 128 + 127 == 4223
    load(m, [[1] * N_IN] * N_OUT, [-128] * N_OUT, [-128] * N_IN)
    m.infer()
    assert m.y[0] == -(32 * 128) - 128 == -4224


def test_tie_goes_to_lowest_index():
    m = T1Model()
    load(m, [[0] * N_IN] * N_OUT, [5, 9, 9, 2], [0] * N_IN)
    assert m.infer() == 1


def test_illegal_code_sets_err_and_counts_as_zero():
    m = T1Model()
    load(m, [[1] * N_IN] * N_OUT, [0] * N_OUT, [1] * N_IN)
    m.write_weight(2, 7, 0b10)
    m.infer()
    assert m.err and m.y == [32, 32, 31, 32]


def test_input_wraps_like_8_bit_register():
    assert to_signed(200, 8) == -56 and to_signed(-129, 8) == 127


def test_random_against_plain_math():
    rng = random.Random(1)
    for _ in range(2000):
        w = [[rng.choice((-1, 0, 1)) for _ in range(N_IN)] for _ in range(N_OUT)]
        b = [rng.randint(-128, 127) for _ in range(N_OUT)]
        x = [rng.randint(-128, 127) for _ in range(N_IN)]
        m = T1Model()
        load(m, w, b, x)
        got = m.infer()
        want = [sum(w[j][i] * x[i] for i in range(N_IN)) + b[j] for j in range(N_OUT)]
        assert m.y == want and got == want.index(max(want)) and not m.err


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} тестов пройдено")
