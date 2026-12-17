"""Tests of the chip model with training. Usage: python3 test_t1_chip.py / Тесты модели чипа с обучением. Запуск: python3 test_t1_chip.py"""
from t1_chip import T1Chip, lfsr_step, lfsr_advance16, LFSR_RESET
from t1_model import N_IN, N_OUT


def test_lfsr_has_full_period():
    s = LFSR_RESET
    for n in range(1, 65536):
        s = lfsr_step(s)
        if s == LFSR_RESET:
            assert n == 65535
            return
    raise AssertionError("LFSR did not return to its seed within 65535 steps")


def test_advance16_equals_16_steps():
    s = LFSR_RESET
    for _ in range(5000):
        t = s
        for _ in range(16): t = lfsr_step(t)
        assert lfsr_advance16(s) == t
        s = lfsr_step(s)


def setup(mode_b, x, label, margin=0, k=0, thr=4):
    c = T1Chip()
    for i, v in enumerate(x): c.write(0x20 + i, v)
    c.write(0x03, label); c.write(0x05, margin); c.write(0x06, k); c.write(0x04, thr)
    return c


def test_mode_a_single_step():
    x = [10, -10, 0] + [1] * 29
    c = setup(0, x, label=2, margin=1)
    c.write(0x01, 0b010)                       # training step, mode A / шаг обучения, режим A
    # the sums were 0: the labelled neuron (2) gets e=+1, the others e=-1 (0 > -4)
    # суммы были 0: свой нейрон (2) получает e=+1, чужие e=-1 (0 > -4)
    assert c.read(0x80 + 2 * 32 + 0) == 1      # x>0: +1
    assert c.read(0x80 + 2 * 32 + 1) == 0x1F   # x<0: -1 in five bits / x<0: -1 в пяти битах
    assert c.read(0x80 + 2 * 32 + 2) == 0      # x=0: no change / x=0: без изменений
    assert c.read(0x80 + 0) == 0x1F and c.read(0x10) == 0xFF and c.read(0x12) == 1


def test_mode_a_no_update_when_margin_met():
    c = setup(0, [1] * 32, label=0, margin=0)  # M=0: own y=0 is not below 0, others' y=0 is not above 0 / M=0: свой y=0 не меньше 0, чужие y=0 не больше 0
    c.write(0x01, 0b010)
    assert all(c.read(a) == 0 for a in range(0x80, 0x100)) and all(c.read(0x10 + j) == 0 for j in range(4))


def test_mode_a_saturates():
    c = setup(0, [1] * 32, label=1, margin=255)
    for _ in range(40): c.write(0x01, 0b010)
    assert all(c.read(0x80 + 32 + i) == 15 for i in range(32))    # +15: does not grow further / +15: дальше не растёт
    c2 = setup(0, [1] * 32, label=1, margin=255, thr=15)   # threshold 15: trits stay 0, sums do not grow / порог 15: триты остаются 0, суммы не растут
    for _ in range(40): c2.write(0x01, 0b010)
    assert c2.read(0x80 + 32) == 15 and c2.read(0x80) == 0x10   # +15 and -16: saturation without overflow / +15 и -16: насыщение без переполнения


def test_mode_b_k0_steps_every_time_and_saturates():
    c = setup(1, [5] * 32, label=3, margin=255, k=0)
    c.write(0x01, 0b110)
    assert c.read(0x80 + 3 * 32) == 0b01 and c.read(0x80) == 0b11
    c.write(0x01, 0b110)
    assert c.read(0x80 + 3 * 32) == 0b01 and c.read(0x80) == 0b11   # +1 and -1 have nowhere further to go / дальше +1 и -1 идти некуда


def test_mode_b_probability():
    c = setup(1, [5] * 32, label=0, margin=255, k=3)
    c.write(0x01, 0b110)
    changed = sum(c.read(a) != 0 for a in range(0x80, 0x100))
    assert 5 <= changed <= 30                  # about 128 / 8 = 16 expected / ожидается около 128 / 8 = 16


def test_lfsr_advances_per_weight_and_is_readable():
    c = setup(0, [0] * 32, label=0)
    s = LFSR_RESET
    for _ in range(128): s = lfsr_advance16(s)
    c.write(0x01, 0b010)
    assert (c.read(0x15) << 8 | c.read(0x14)) == s
    c.write(0x14, 0x34); c.write(0x15, 0x12)
    assert c.lfsr == 0x1234


def test_inference_does_not_touch_weights_or_lfsr():
    c = setup(1, [7] * 32, label=1, margin=9, k=2)
    before = (list(c.cells), c.lfsr, list(c.core.b))
    c.write(0x01, 0b101)
    assert before == (c.cells, c.lfsr, c.core.b)


def test_wlim_limits():
    # (WLIM, expected upper, expected lower): binary 5/4/3/2 bits and ternary counters of 3 and 2 trits
    # (WLIM, ожидаемый верх, ожидаемый низ): двоичные 5/4/3/2 бита и троичные счётчики на 3 и 2 трита
    for wlim, hi, lo in [(0x0F, 15, -16), (0x07, 7, -8), (0x03, 3, -4), (0x01, 1, -2), (0x1D, 13, -13), (0x14, 4, -4)]:
        c = setup(0, [1] * 32, label=1, margin=255, thr=15)   # threshold 15: trits are 0, sums do not change / порог 15: триты 0, суммы не меняются
        c.write(0x16, wlim); assert c.read(0x16) == wlim
        for _ in range(40): c.write(0x01, 0b010)
        assert c.read(0x80 + 32) == hi & 0x1F and c.read(0x80) == lo & 0x1F, hex(wlim)


def test_wlim_does_not_pull_outside_values():
    c = setup(0, [1] * 32, label=1, margin=255, thr=15)
    c.write(0x16, 0x14)                        # limits -4..+4 / границы -4..+4
    c.write(0x80 + 32, 9); c.write(0x80, (-9) & 0x1F)   # weights beyond the limits, the update pushes outwards / веса за границами, обновление толкает наружу
    c.write(0x01, 0b010)
    assert c.read(0x80 + 32) == 9 and c.read(0x80) == (-9) & 0x1F
    c.write(0x03, 0); c.write(0x01, 0b010)     # now it pushes inwards: an ordinary step of 1 / теперь толкает внутрь: обычный шаг на 1
    assert c.read(0x80 + 32) == 8 and c.read(0x80) == (-8) & 0x1F


def test_ctrl_bit3_is_ignored():
    a, b = setup(1, [5] * 32, label=0, margin=255, k=3), setup(1, [5] * 32, label=0, margin=255, k=3)
    a.write(0x01, 0b0110); b.write(0x01, 0b1110)
    assert a.cells == b.cells and a.lfsr == b.lfsr


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t(); print("ok  ", t.__name__)
    print(f"{len(tests)} тестов пройдено")
