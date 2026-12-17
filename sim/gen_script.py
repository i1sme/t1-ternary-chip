"""Builds the T1 check scenario and the expected responses from the reference model.

Every line of script.hex: operation, address, data.
  00 write   01 read and compare   02 wait for the operation to end   03 reset
  04 truncated SPI frame (no write must happen)
  05 write frame with 32 extra SCK cycles (the extra cycles must not cause a second write)
  06 read STATUS during training, expect 0x01 under mask 0xE3 (BUSY and fixed zeros)

Строит сценарий проверки чипа T1 и ожидаемые ответы по эталонной модели.

Каждая строка script.hex: операция, адрес, данные.
  00 запись   01 чтение со сверкой   02 ждать конца операции   03 сброс
  04 оборванный кадр SPI (запись не должна произойти)
  05 кадр записи с 32 лишними тактами SCK (лишние такты не должны дать вторую запись)
  06 чтение STATUS при обучении, ожидается 0x01 по маске 0xE3 (BUSY и постоянные нули)
"""
import random, sys
sys.path.insert(0, "../model")
from t1_chip import T1Chip, ID
from t1_model import N_IN, N_OUT

WR, RD, WAIT, RST, ABORT, LONGF, RD_BUSY = range(7)
chip = T1Chip()
ops = []
starts = 0

def wr(a, d):
    global starts
    chip.write(a, d); ops.append((WR, a, d & 0xFF))
    if a == 0x01 and d & 3:
        starts += 1; ops.append((WAIT, 0, 0))
def rd(a):      ops.append((RD, a, chip.read(a)))
def rst():      chip.reset(); ops.append((RST, 0, 0))
def abort(a, d): ops.append((ABORT, a, d))          # the model does not change / модель не меняется
def longf(a, d): chip.write(a, d); ops.append((LONGF, a, d & 0xFF))   # in the tail of the frame the testbench sends a write of 0xEE to 0x07 / в хвосте кадра тестбенч шлёт запись 0xEE в 0x07
def rd_all():
    for a in range(256): rd(a)
def run(mode_b): wr(0x01, (mode_b << 2) | 1)
def train(mode_b, extra=0): wr(0x01, (mode_b << 2) | 2 | extra)
def train_peek(mode_b, a):                            # training step and an immediate read, without waiting for the operation to end / шаг обучения и сразу чтение, не дожидаясь конца операции
    global starts
    d = (mode_b << 2) | 2
    chip.write(0x01, d); ops.append((WR, 0x01, d)); starts += 1
    if a == 0x02:
        ops.append((RD_BUSY, a, 0x01))
    else:
        exp = 0 if a >= 0x80 or 0x20 <= a <= 0x3F else chip.read(a)
        ops.append((RD, a, exp))
    ops.append((WAIT, 0, 0))
def cfg(label=0, margin=0, k=0, thr=4, wlim=0x0F):
    wr(0x03, label); wr(0x05, margin); wr(0x06, k); wr(0x04, thr); wr(0x16, wlim)
def seed(v): wr(0x14, v & 0xFF); wr(0x15, v >> 8)
def rd_state():                                       # everything a training step can change / всё, что может изменить шаг обучения
    for a in range(0x80, 0x100): rd(a)
    for a in range(0x10, 0x16): rd(a)
    rd_result()
def rd_result():
    for a in range(0x08, 0x10): rd(a)
    rd(0x02)
def load(cells, xs, bs):
    for n, v in enumerate(cells): wr(0x80 + n, v)
    for i, v in enumerate(xs):    wr(0x20 + i, v)
    for j, v in enumerate(bs):    wr(0x10 + j, v)

rng = random.Random(14122026)
B = {0: 0b00, 1: 0b01, -1: 0b11}                      # trit codes for mode B / коды тритов для режима B

# 1. State after reset: read all 256 addresses
# 1. Состояние после сброса: читаем все 256 адресов
rst(); rd_all()

# 2. Scratch register: walking one and walking zero
# 2. Тестовый регистр: бегущая единица и бегущий ноль
for k in range(8):
    wr(0x07, 1 << k); rd(0x07); wr(0x07, ~(1 << k)); rd(0x07)

# 3. Memory: a distinct value into every cell, then read all addresses (addressing check)
# 3. Память: в каждую ячейку своё значение, затем чтение всех адресов (проверка адресации)
for a in range(0x80, 0x100): wr(a, (a * 7 + 3))        # the top 3 bits must be dropped / старшие 3 бита должны отброситься
for a in range(0x20, 0x40):  wr(a, (a * 13 + 5))
for a in range(0x10, 0x14):  wr(a, (a * 29 + 1))
REGS = [0x03, 0x05, 0x06, 0x14, 0x15, 0x16]            # training registers / регистры обучения
for a in REGS: wr(a, (a * 37 + 0x5A))
wr(0x04, 0xFF); rd_all()
# inverted values: every memory bit has been both 0 and 1
# инверсные значения: каждый бит памяти побывал и в 0, и в 1
for a in range(0x80, 0x100): wr(a, ~(a * 7 + 3))
for a in range(0x20, 0x40):  wr(a, ~(a * 13 + 5))
for a in range(0x10, 0x14):  wr(a, ~(a * 29 + 1))
for a in REGS: wr(a, ~(a * 37 + 0x5A))
wr(0x04, 0x00); rd_all()

# 4. Writes to non-existent addresses change nothing
# 4. Запись по несуществующим адресам ничего не меняет
for a in [0x00, 0x02] + list(range(0x08, 0x10)) + list(range(0x17, 0x20)) + list(range(0x40, 0x80)):
    wr(a, 0xFF)
rd_all()

# 5. A write to CTRL without a start bit changes only the mode
# 5. Запись в CTRL без бита запуска меняет только режим
rst(); wr(0x01, 0b100); wr(0x01, 0b1000); wr(0x01, 0b1100); wr(0x01, 0b000); rd(0x02); rd_state()

# 6. Truncated SPI frames and reads must not write anything
# 6. Оборванные кадры SPI и чтение не должны ничего записать
wr(0x07, 0x3C); abort(0x07, 0xFF); rd(0x07)
longf(0x04, 0x09); rd(0x04); rd(0x07); longf(0x07, 0x11); rd(0x07)

# 7. Directed forward-pass checks (mode B)
# 7. Направленные проверки прямого прохода (режим B)
rst()
w = [0] * 128; w[32:36] = [B[1], B[0], B[-1], B[1]]    # worked example, neuron 1 / пример из переписки, нейрон 1
load(w, [5, -3, 7, 2] + [0] * 28, [0, 3, 0, 0]); run(1); rd_result()
load([B[-1]] * 128, [-128] * 32, [127] * 4); run(1); rd_result()      # largest sum +4223 / наибольшая сумма +4223
load([B[1]] * 128, [-128] * 32, [-128] * 4); run(1); rd_result()      # smallest sum -4224 / наименьшая сумма -4224
load([B[0]] * 128, [0] * 32, [5, 9, 9, 2]); run(1); rd_result()       # tie: the lower index wins / равенство: побеждает меньший номер
load([B[0]] * 128, [0] * 32, [-7, -7, -7, -7]); run(1); rd_result()   # all equal: neuron 0 / все равны: нейрон 0
for win in range(4):                                                  # every neuron wins / каждый нейрон побеждает
    bs = [-100] * 4; bs[win] = 100
    load([B[0]] * 128, [1] * 32, bs); run(1); rd_result()
# illegal code 10: counts as zero, ERR flag; the next start clears the flag
# недопустимый код 10: считается нулём, флаг ERR; следующий запуск флаг снимает
cells = [B[1]] * 128; cells[2 * 32 + 7] = 0b10
load(cells, [1] * 32, [0] * 4); run(1); rd_result()
wr(0x80 + 2 * 32 + 7, B[1]); run(1); rd_result()
# the same code 10 in mode A is not an error (there it is latent weight +2)
# тот же код 10 в режиме A ошибкой не является (там это скрытый вес +2)
wr(0x80 + 2 * 32 + 7, 0b10); wr(0x04, 2); run(0); rd_result()

# 8. Mode A: all latent weight values at every threshold
# 8. Режим A: все значения скрытого веса при каждом пороге
for thr in range(16):
    wr(0x04, thr)
    load([(n * 5 + thr) & 31 for n in range(128)], [rng.randint(-128, 127) for _ in range(32)],
         [rng.randint(-128, 127) for _ in range(4)])
    run(0); rd_result()

# 9. Random checks, both modes
# 9. Случайные проверки, оба режима
for c in range(300):
    wr(0x04, rng.randint(0, 15))
    load([rng.randint(0, 255) for _ in range(128)], [rng.randint(-128, 127) for _ in range(32)],
         [rng.randint(-128, 127) for _ in range(4)])
    run(c & 1); rd_result()

# 10. Training step: directed checks
# 10. Шаг обучения: направленные проверки
rst()
# 10.1 mode A, one step from zero weights: labelled neuron +1, others -1, input sign is respected, x = 0 leaves the weight
# 10.1 режим A, один шаг с нулевых весов: свой нейрон +1, чужие -1, знак входа учитывается, x = 0 не меняет вес
load([0] * 128, [10, -10, 0, 127, -128, 1, -1] + [1] * 25, [0] * 4)
cfg(label=2, margin=1); train(0); rd_state()
train(0, extra=1); rd_state()                          # bits 0 and 1 together: this is a training step / биты 0 и 1 вместе: это шаг обучения
train(0, extra=8); rd_state()                          # bit 3 means nothing / бит 3 ничего не значит
# 10.2 margin boundary: a sum of exactly 4*M and exactly -4*M causes no update, one closer does
# 10.2 граница запаса: сумма ровно 4*M и ровно -4*M обновления не вызывает, на единицу ближе вызывает
for bs in ([4, -4, -4, -4], [3, -4, -4, -4], [4, -3, -4, -4], [4, -4, -4, -3], [-4, 4, 3, -5]):
    load([0] * 128, [1] * 32, bs); cfg(label=0, margin=1, thr=15); train(0); rd_state()
for m in (0, 255):                                     # extreme margin values / крайние значения запаса
    load([0] * 128, [1] * 32, [0, 0, 0, 0]); cfg(label=3, margin=m, thr=15); train(0); rd_state()
# 10.3 latent weight saturation at every WLIM limit (threshold 15: sums do not drift)
# 10.3 насыщение скрытого веса на каждой границе WLIM (порог 15: суммы не уходят)
for wlim in (0x0F, 0x07, 0x03, 0x01, 0x00, 0x1D, 0x14, 0x11, 0x10, 0x1F):
    load([0] * 128, [1, -1] * 16, [0] * 4); cfg(label=1, margin=255, thr=15, wlim=wlim)
    for step in range(18):
        train(0)
        if step in (0, 1, 3, 4, 7, 12, 13, 14, 15, 16, 17): rd_state()
# 10.4 weights beyond the limits: do not move outwards, move inwards one step at a time
# 10.4 веса за границами: наружу не идут, внутрь идут по одному шагу
load([(n * 11) & 31 for n in range(128)], [3, -3] * 16, [0] * 4); cfg(label=0, margin=255, thr=15, wlim=0x14)
for step in range(6): train(0); rd_state()
# 10.5 bias saturation at +127 and -128
# 10.5 насыщение смещений в +127 и -128
load([0] * 128, [0] * 32, [126, -127, 127, -128]); cfg(label=0, margin=255)
for step in range(3): train(0); rd_state()
load([0] * 128, [0] * 32, [-127, 126, -128, 127]); cfg(label=2, margin=255)
for step in range(3): train(1); rd_state()
# 10.6 mode B: every k, trit saturation, code 10 counts as zero and raises ERR
# 10.6 режим B: каждое k, насыщение трита, код 10 считается нулём и поднимает ERR
for k in range(8):
    load([(n % 4) for n in range(128)], [5, -5, 0, 9] * 8, [0] * 4); cfg(label=k & 3, margin=255, k=k); seed(0xACE1 + k)
    for step in range(4): train(1); rd_state()
load([0b11110 if n & 1 else 0b10101 for n in range(128)], [7] * 32, [0] * 4)   # the high bits of the cell are cleared by a step / старшие биты ячейки при шаге обнуляются
cfg(label=1, margin=255, k=0); train(1); rd_state(); train(1); rd_state()
# 10.7 LFSR: zero state (stuck at zero, the event always fires) and a read after a step
# 10.7 LFSR: нулевое состояние (застревает в нуле, событие срабатывает всегда) и чтение после шага
load([0] * 128, [1] * 32, [0] * 4); cfg(label=0, margin=255, k=7); seed(0x0000); train(1); rd_state()
seed(0xFFFF); train(1); rd_state(); seed(0x0001); train(0); rd_state()
# 10.8 a forward pass after training changes nothing
# 10.8 прямой проход после обучения ничего не меняет
run(0); rd_state(); run(1); rd_state()
# 10.9 reads during an operation: W and X memory return 0x00, STATUS shows BUSY, after the operation everything reads as usual
# (a read frame at SPI 2 MHz samples the data 9.5 us after the start, a training step lasts 20.6 us)
# 10.9 чтение во время операции: память W и X отдаёт 0x00, STATUS показывает BUSY, после операции всё читается как обычно
# (кадр чтения при SPI 2 МГц забирает данные через 9,5 мкс после запуска, шаг обучения длится 20,6 мкс)
load([(n * 7 + 3) & 31 for n in range(128)], [(n * 37 + 11) & 0xFF for n in range(32)], [1, -2, 3, -4]); cfg(label=2, margin=10)
for a in (0x80, 0x9F, 0xD5, 0xFF, 0x20, 0x31, 0x3F, 0x02, 0x07, 0x16):
    train_peek(0, a); rd(a)
train_peek(1, 0xAA); train_peek(1, 0x02); rd_state()

# RESULT changes to 3 only after the STATUS sample.
rst(); load([0] * 128, [0] * 32, [0, 0, 0, 100])
train_peek(0, 0x02); rd_result()

# 11. Training step: random states, both modes
# 11. Шаг обучения: случайные состояния, оба режима
for c in range(300):
    load([rng.randint(0, 31) for _ in range(128)],
         [rng.choice([0, 0, 1, -1, 127, -128, rng.randint(-128, 127), rng.randint(-128, 127)]) for _ in range(32)],
         [rng.choice([127, -128, rng.randint(-128, 127), rng.randint(-8, 8)]) for _ in range(4)])
    cfg(label=rng.randint(0, 3), margin=rng.choice([0, 1, 2, 255, rng.randint(0, 255)]), k=rng.randint(0, 7),
        thr=rng.randint(0, 15), wlim=rng.randint(0, 31))
    seed(rng.randint(0, 0xFFFF))
    train(c & 1); rd_state()

# 12. Real training: long chains of steps without reloading the weights, full state comparison
# 12. Настоящее обучение: длинные цепочки шагов без перезагрузки весов, сверка всего состояния
sys.path.insert(0, "../experiments")
from dataset import make
xs, ys = make(160, 7, 0.12, 45.0)
for mode_b, kw in ((0, dict(margin=128, thr=7)), (1, dict(margin=16, k=3)), (0, dict(margin=64, thr=5, wlim=0x1D))):
    rst(); cfg(**kw)
    for n in range(160):
        for i in range(32): wr(0x20 + i, int(xs[n][i]))
        wr(0x03, int(ys[n])); train(mode_b)
        if n % 8 == 7: rd_state()
    run(mode_b); rd_state()

# 13. Reset returns everything to the initial state
# 13. Сброс возвращает всё в исходное состояние
rst(); rd_all()

open("script.hex", "w").write("\n".join(f"{o:02x}{a:02x}{d:02x}" for o, a, d in ops) + "\n")
open("script_len.vh", "w").write(f"localparam N_OPS = {len(ops)};\nlocalparam N_STARTS = {starts};\n")
print(len(ops), "операций,", starts, "запусков (прямой проход и обучение)")
