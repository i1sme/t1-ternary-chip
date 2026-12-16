"""Register-level model of the T1 chip: what is visible from outside over SPI.

Builds on T1Model (forward-pass arithmetic) and adds the register map,
modes A and B, the training step and reset behaviour. Bit-exact, including the LFSR.

Training step (a write to CTRL with bit 1 set):
  1. Forward pass with the current weights. RESULT is the answer before the update.
  2. Error of every neuron j for label c and margin M4 = 4 * M:
       e = +1 if j == c and y_j <  M4      (the labelled neuron is not confident enough)
       e = -1 if j != c and y_j > -M4      (another neuron is not suppressed enough)
       e =  0 otherwise
  3. Walk over all 128 weights in order. Direction d = e_j * sign(x_i).
       Mode A: latent weight += d, saturating at the limits lo..hi from the WLIM register (0x16):
               hi = WLIM[3:0], lo = -hi if WLIM[4] = 1 (symmetric limits), otherwise -hi-1.
               After reset WLIM = 0x0F, that is -16..+15. Examples: 0x07 is 4 bits (-8..+7),
               0x1D is a 3-trit counter (-13..+13), 0x14 a 2-trit one (-4..+4).
               A weight at or beyond a limit does not move in direction d (the value is not pulled back).
       Mode B: trit += d, saturating at -1..+1, but only if a random event fired.
     The random number r is taken from the LFSR on every weight, then the LFSR advances 16 steps.
       Event: the low k bits of r are zero (probability 2^-k).
  4. Bias b_j += e_j, saturating at -128..+127.

Модель чипа T1 на уровне регистров: то, что видно снаружи через SPI.

Опирается на T1Model (арифметика прямого прохода) и добавляет карту регистров,
режимы A и B, шаг обучения и поведение при сбросе. Точна до бита, включая LFSR.

Шаг обучения (запись в CTRL с битом 1):
  1. Прямой проход с текущими весами. RESULT это ответ до обновления.
  2. Ошибка каждого нейрона j при метке c и запасе M4 = 4 * M:
       e = +1, если j == c и y_j <  M4      (свой нейрон недостаточно уверен)
       e = -1, если j != c и y_j > -M4      (чужой нейрон недостаточно подавлен)
       e =  0  иначе
  3. Обход всех 128 весов по порядку. Направление d = e_j * sign(x_i).
       Режим A: скрытый вес += d с насыщением в границах lo..hi из регистра WLIM (0x16):
                hi = WLIM[3:0], lo = -hi при WLIM[4] = 1 (симметричные границы), иначе -hi-1.
                После сброса WLIM = 0x0F, то есть -16..+15. Примеры: 0x07 это 4 бита (-8..+7),
                0x1D это счётчик на 3 трита (-13..+13), 0x14 на 2 трита (-4..+4).
                Вес на границе или за ней в сторону d не меняется (значение не «притягивается»).
       Режим B: трит += d с насыщением в -1..+1, но только если сработало случайное событие.
     Случайное число r берётся из LFSR на каждом весе, после чего LFSR уходит на 16 шагов вперёд.
       Событие: младшие k бит r равны нулю (вероятность 2^-k).
  4. Смещение b_j += e_j с насыщением в -128..+127.
"""
from t1_model import T1Model, N_IN, N_OUT, encode_trit, to_signed

ID = 0xA1
THR_RESET = 4
LFSR_RESET = 0xACE1
WLIM_RESET = 0x0F


def lfsr_step(s):
    """One step of the 16-bit Fibonacci LFSR, polynomial x^16 + x^14 + x^13 + x^11 + 1. / Один шаг 16-битного LFSR Фибоначчи, многочлен x^16 + x^14 + x^13 + x^11 + 1."""
    bit = (s ^ (s >> 2) ^ (s >> 3) ^ (s >> 5)) & 1
    return (s >> 1) | (bit << 15)


def _lfsr16(s):
    for _ in range(16):
        s = lfsr_step(s)
    return s


# 16 LFSR steps are a linear map, so it can be built from two per-byte tables.
# 16 шагов LFSR это линейное преобразование, поэтому его можно собрать из двух таблиц по байтам.
_ADV_LO = [_lfsr16(v) for v in range(256)]
_ADV_HI = [_lfsr16(v << 8) for v in range(256)]


def lfsr_advance16(s):
    return _ADV_LO[s & 0xFF] ^ _ADV_HI[s >> 8]


def sat(value, lo, hi):
    return lo if value < lo else hi if value > hi else value


class T1Chip:
    def __init__(self):
        self.reset()

    def reset(self):
        self.cells = [0] * (N_IN * N_OUT)   # weight memory cells, 5 bits / ячейки памяти весов, 5 бит
        self.core = T1Model()
        self.mode_b = 0
        self.thr = THR_RESET
        self.scratch = 0
        self.wlim = WLIM_RESET
        self.label = 0
        self.margin = 0
        self.k = 0
        self.lfsr = LFSR_RESET

    def _trit_code(self, cell):
        if self.mode_b:                     # mode B: the trit is in the two low bits / режим B: трит лежит в младших двух битах
            return cell & 0b11
        latent = to_signed(cell, 5)         # mode A: the latent weight is compared with the threshold / режим A: скрытый вес сравнивается с порогом
        if latent >= self.thr:
            return encode_trit(+1)
        if latent <= -self.thr:
            return encode_trit(-1)
        return encode_trit(0)

    def write(self, addr, data):
        addr &= 0xFF; data &= 0xFF
        if addr >= 0x80:
            self.cells[addr & 0x7F] = data & 0x1F
        elif 0x20 <= addr <= 0x3F:
            self.core.write_input(addr & 0x1F, data)
        elif 0x10 <= addr <= 0x13:
            self.core.write_bias(addr & 0x03, data)
        elif addr == 0x01:
            self.mode_b = (data >> 2) & 1
            if data & 2:
                self._train()
            elif data & 1:
                self._infer()
        elif addr == 0x03:
            self.label = data & 0x03
        elif addr == 0x05:
            self.margin = data
        elif addr == 0x06:
            self.k = data & 0x07
        elif addr == 0x14:
            self.lfsr = (self.lfsr & 0xFF00) | data
        elif addr == 0x15:
            self.lfsr = (self.lfsr & 0x00FF) | (data << 8)
        elif addr == 0x16:
            self.wlim = data & 0x1F
        elif addr == 0x04:
            self.thr = data & 0x0F
        elif addr == 0x07:
            self.scratch = data
        # other addresses ignore writes
        # остальные адреса запись игнорируют

    def _infer(self):
        for n, cell in enumerate(self.cells):
            self.core.write_weight(n // N_IN, n % N_IN, self._trit_code(cell))
        self.core.infer()

    def _train(self):
        self._infer()
        c = self.core
        m4 = 4 * self.margin
        for j in range(N_OUT):
            if j == self.label:
                e = 1 if c.y[j] < m4 else 0
            else:
                e = -1 if c.y[j] > -m4 else 0
            for i in range(N_IN):
                n = j * N_IN + i
                r = self.lfsr
                self.lfsr = lfsr_advance16(self.lfsr)       # the LFSR advances on every weight, even if e == 0 / LFSR идёт на каждом весе, даже если e == 0
                x = c.x[i]
                d = e * ((x > 0) - (x < 0))
                if not self.mode_b:
                    hi = self.wlim & 0x0F
                    lo = -hi if self.wlim & 0x10 else -hi - 1
                    latent = to_signed(self.cells[n], 5)
                    if d > 0 and latent < hi:
                        latent += 1
                    elif d < 0 and latent > lo:
                        latent -= 1
                    self.cells[n] = latent & 0x1F
                else:
                    fire = (r & ((1 << self.k) - 1)) == 0
                    code = self.cells[n] & 0b11
                    trit = {0b00: 0, 0b01: 1, 0b11: -1, 0b10: 0}[code]   # code 10 counts as zero / код 10 считается нулём
                    if fire and d != 0:
                        self.cells[n] = encode_trit(sat(trit + d, -1, 1))
            c.b[j] = sat(c.b[j] + e, -128, 127)

    def read(self, addr):
        # The model describes reads outside an operation. During an operation (BUSY = 1) the chip returns 0x00
        # at the W and X memory addresses: that memory has one read multiplexer, and the state machine is using it.
        # Модель описывает чтение вне операции. Во время операции (BUSY = 1) чип отдаёт 0x00
        # по адресам памяти W и X: у этой памяти один мультиплексор чтения, и он занят автоматом.
        addr &= 0xFF
        c = self.core
        if addr >= 0x80:
            return self.cells[addr & 0x7F]
        if 0x20 <= addr <= 0x3F:
            return c.x[addr & 0x1F] & 0xFF
        if 0x10 <= addr <= 0x13:
            return c.b[addr & 0x03] & 0xFF
        if 0x08 <= addr <= 0x0F:
            y = c.y[(addr >> 1) & 3] & 0xFFFF
            return (y >> 8) if addr & 1 else (y & 0xFF)
        if addr == 0x00:
            return ID
        if addr == 0x02:
            return (c.result << 3) | (int(c.err) << 2)   # bit 0 (BUSY) is 0 outside an operation / бит 0 (BUSY) вне операции равен 0
        if addr == 0x03:
            return self.label
        if addr == 0x04:
            return self.thr
        if addr == 0x05:
            return self.margin
        if addr == 0x06:
            return self.k
        if addr == 0x14:
            return self.lfsr & 0xFF
        if addr == 0x15:
            return self.lfsr >> 8
        if addr == 0x16:
            return self.wlim
        if addr == 0x07:
            return self.scratch
        return 0
