"""Эталонная модель инференса чипа T1 (этап 1 спецификации v0.1).

Модель точна до бита: каждое число хранится так же, как в будущем чипе,
и каждая операция даёт тот же результат, что должен дать Verilog.

Что моделируется:
  F1 - прямой проход: y_j = сумма_i(t_ij * x_i) + b_j, ответ = номер наибольшей суммы
  F2 - чтение и запись весов, смещений и входов
  F5 - обнаружение недопустимого кода трита (10)
"""

N_IN = 32   # число входов
N_OUT = 4   # число нейронов (классов)

# Кодирование трита: 2 бита в дополнительном коде.
TRIT_CODES = {0b00: 0, 0b01: +1, 0b11: -1}
ILLEGAL_CODE = 0b10


def decode_trit(code):
    """Код 2 бита -> значение трита. Возвращает (значение, ошибка)."""
    if code == ILLEGAL_CODE:
        return 0, True          # недопустимый код считается нулём и поднимает флаг ERR
    return TRIT_CODES[code & 0b11], False


def encode_trit(value):
    """Значение трита (-1, 0, +1) -> код 2 бита."""
    return {0: 0b00, 1: 0b01, -1: 0b11}[value]


def to_signed(value, bits):
    """Обрезает число до bits бит и читает его как число со знаком (как регистр в чипе)."""
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


class T1Model:
    def __init__(self):
        # Память весов: N_OUT нейронов по N_IN кодов трита. После сброса всё равно нулю.
        self.w = [[0b00] * N_IN for _ in range(N_OUT)]
        self.b = [0] * N_OUT    # смещения, 8 бит со знаком
        self.x = [0] * N_IN     # входы, 8 бит со знаком
        self.y = [0] * N_OUT    # суммы, 16 бит со знаком
        self.result = 0         # номер победившего нейрона
        self.err = False        # флаг ERR: встречен код 10

    # --- F2: доступ к состоянию -------------------------------------------
    def write_weight(self, neuron, index, code):
        self.w[neuron][index] = code & 0b11

    def write_bias(self, neuron, value):
        self.b[neuron] = to_signed(value, 8)

    def write_input(self, index, value):
        self.x[index] = to_signed(value, 8)

    # --- F1: прямой проход ---------------------------------------------------
    def infer(self):
        """Считает четыре суммы и выбирает наибольшую. Возвращает номер нейрона."""
        self.err = False
        for j in range(N_OUT):
            acc = self.b[j]                     # накопитель стартует со смещения
            for i in range(N_IN):               # один вес за такт, как в чипе
                trit, bad = decode_trit(self.w[j][i])
                self.err |= bad
                if trit == +1:
                    acc += self.x[i]            # прибавить вход
                elif trit == -1:
                    acc -= self.x[i]            # вычесть вход
                # trit == 0: пропустить
            self.y[j] = to_signed(acc, 16)
        # Наибольшая сумма; при равенстве побеждает нейрон с меньшим номером.
        best = 0
        for j in range(1, N_OUT):
            if self.y[j] > self.y[best]:
                best = j
        self.result = best
        return best
