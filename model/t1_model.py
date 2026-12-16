"""Reference inference model of the T1 chip (stage 1 of specification v0.1).

The model is bit-exact: every number is stored the same way as in the chip,
and every operation gives the same result the Verilog must give.

What is modelled:
  F1 - forward pass: y_j = sum_i(t_ij * x_i) + b_j, answer = index of the largest sum
  F2 - reading and writing weights, biases and inputs
  F5 - detection of the illegal trit code (10)

Эталонная модель инференса чипа T1 (этап 1 спецификации v0.1).

Модель точна до бита: каждое число хранится так же, как в будущем чипе,
и каждая операция даёт тот же результат, что должен дать Verilog.

Что моделируется:
  F1 - прямой проход: y_j = сумма_i(t_ij * x_i) + b_j, ответ = номер наибольшей суммы
  F2 - чтение и запись весов, смещений и входов
  F5 - обнаружение недопустимого кода трита (10)
"""

N_IN = 32   # number of inputs / число входов
N_OUT = 4   # number of neurons (classes) / число нейронов (классов)

# Trit encoding: 2 bits, two's complement.
# Кодирование трита: 2 бита в дополнительном коде.
TRIT_CODES = {0b00: 0, 0b01: +1, 0b11: -1}
ILLEGAL_CODE = 0b10


def decode_trit(code):
    """2-bit code -> trit value. Returns (value, error). / Код 2 бита -> значение трита. Возвращает (значение, ошибка)."""
    if code == ILLEGAL_CODE:
        return 0, True          # an illegal code counts as zero and raises the ERR flag / недопустимый код считается нулём и поднимает флаг ERR
    return TRIT_CODES[code & 0b11], False


def encode_trit(value):
    """Trit value (-1, 0, +1) -> 2-bit code. / Значение трита (-1, 0, +1) -> код 2 бита."""
    return {0: 0b00, 1: 0b01, -1: 0b11}[value]


def to_signed(value, bits):
    """Truncates a number to bits bits and reads it as signed (like a register in the chip). / Обрезает число до bits бит и читает его как число со знаком (как регистр в чипе)."""
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


class T1Model:
    def __init__(self):
        # Weight memory: N_OUT neurons with N_IN trit codes each. All zero after reset.
        # Память весов: N_OUT нейронов по N_IN кодов трита. После сброса всё равно нулю.
        self.w = [[0b00] * N_IN for _ in range(N_OUT)]
        self.b = [0] * N_OUT    # biases, 8-bit signed / смещения, 8 бит со знаком
        self.x = [0] * N_IN     # inputs, 8-bit signed / входы, 8 бит со знаком
        self.y = [0] * N_OUT    # sums, 16-bit signed / суммы, 16 бит со знаком
        self.result = 0         # index of the winning neuron / номер победившего нейрона
        self.err = False        # ERR flag: code 10 was seen / флаг ERR: встречен код 10

    # --- F2: state access / доступ к состоянию -------------------------------------------
    def write_weight(self, neuron, index, code):
        self.w[neuron][index] = code & 0b11

    def write_bias(self, neuron, value):
        self.b[neuron] = to_signed(value, 8)

    def write_input(self, index, value):
        self.x[index] = to_signed(value, 8)

    # --- F1: forward pass / прямой проход ---------------------------------------------------
    def infer(self):
        """Computes the four sums and picks the largest. Returns the neuron index. / Считает четыре суммы и выбирает наибольшую. Возвращает номер нейрона."""
        self.err = False
        for j in range(N_OUT):
            acc = self.b[j]                     # the accumulator starts from the bias / накопитель стартует со смещения
            for i in range(N_IN):               # one weight per cycle, as in the chip / один вес за такт, как в чипе
                trit, bad = decode_trit(self.w[j][i])
                self.err |= bad
                if trit == +1:
                    acc += self.x[i]            # add the input / прибавить вход
                elif trit == -1:
                    acc -= self.x[i]            # subtract the input / вычесть вход
                # trit == 0: skip
                # trit == 0: пропустить
            self.y[j] = to_signed(acc, 16)
        # Largest sum; on a tie the neuron with the lower index wins.
        # Наибольшая сумма; при равенстве побеждает нейрон с меньшим номером.
        best = 0
        for j in range(1, N_OUT):
            if self.y[j] > self.y[best]:
                best = j
        self.result = best
        return best
