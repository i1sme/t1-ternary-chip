# SPDX-License-Identifier: Apache-2.0
"""T1 SPI agent. Runs in MicroPython on the board that is wired to the FPGA (or, later, to the chip).

The PC program (t1host.py) sends this file to the board and then calls Agent.frames() over the USB serial
link. The agent bit-bangs SPI mode 0 on the T1 pins: ui_in[0] SCK, ui_in[1] CS_N, ui_in[2] MOSI,
uo_out[0] MISO, uo_out[1] BUSY. Bit-banging from MicroPython is far slower than the chip clock,
which is what the synchronisers inside T1 need.

The file must stay valid for both MicroPython and CPython: the simulation test in ../simtest runs
exactly this code against the RTL.

Агент SPI для T1. Работает в MicroPython на плате, соединённой с FPGA (а позже с чипом).
Программа на ПК (t1host.py) отправляет этот файл на плату и вызывает Agent.frames() через USB.
Агент выдаёт SPI режима 0 на выводах T1 программно. Файл должен работать и в MicroPython, и в CPython:
тест в ../simtest запускает этот же код на RTL.
"""

SCK, CS_N, MOSI = 1, 2, 4      # bits of ui_in / биты ui_in
MISO, BUSY = 1, 2              # bits of uo_out / биты uo_out
CTRL = 0x01


class TTBoardIO:
    """Tiny Tapeout demo board (RP2 with the ttboard SDK) with the FPGA breakout or a real chip.
    Демоплата Tiny Tapeout (RP2 с SDK ttboard) с платой FPGA или настоящим чипом."""

    def __init__(self, project, clock_hz):
        from ttboard.demoboard import DemoBoard
        from ttboard.mode import RPMode
        self.tt = DemoBoard.get()
        self.tt.mode = RPMode.ASIC_RP_CONTROL
        if project:
            getattr(self.tt.shuttle, project).enable()
        if self.tt.mode != RPMode.ASIC_RP_CONTROL:
            self.tt.mode = RPMode.ASIC_RP_CONTROL
            if self.tt.mode != RPMode.ASIC_RP_CONTROL:
                raise RuntimeError("Cannot restore ASIC_RP_CONTROL after project enable")
        self.tt.clock_project_PWM(clock_hz)

    def set_ui(self, value):
        self.tt.ui_in.value = value

    def get_uo(self):
        return int(self.tt.uo_out.value)

    def reset(self):
        import time
        self.tt.reset_project(True)
        time.sleep_ms(2)
        self.tt.reset_project(False)
        time.sleep_ms(2)


class PinIO:
    """Any MicroPython board wired to any FPGA board: plain GPIO numbers and a PWM clock.
    Любая плата с MicroPython, соединённая с любой платой FPGA: номера GPIO и тактовый сигнал от PWM."""

    def __init__(self, sck, cs_n, mosi, miso, busy, rst_n, clk, clock_hz):
        from machine import Pin, PWM
        self.out = [Pin(sck, Pin.OUT, value=0), Pin(cs_n, Pin.OUT, value=1), Pin(mosi, Pin.OUT, value=0)]
        self.inp = [Pin(miso, Pin.IN), Pin(busy, Pin.IN)]
        self.rst = Pin(rst_n, Pin.OUT, value=1)
        self.pwm = PWM(Pin(clk), freq=clock_hz, duty_u16=32768)

    def set_ui(self, value):
        for n, pin in enumerate(self.out):
            pin.value((value >> n) & 1)

    def get_uo(self):
        return self.inp[0].value() | (self.inp[1].value() << 1)

    def reset(self):
        import time
        self.rst.value(0)
        time.sleep_ms(2)
        self.rst.value(1)
        time.sleep_ms(2)


class Agent:
    def __init__(self, io, busy_polls=2000):
        self.io = io
        self.busy_polls = busy_polls
        self._clear_counts()
        self.io.set_ui(CS_N)

    def _clear_counts(self):
        self.busy_seen = self.starts = self.frame_count = 0
        self.busy_at_edge = 0

    def reset(self):
        self.io.set_ui(CS_N)
        self.io.reset()
        self._clear_counts()

    def frame(self, cmd, addr, data):
        """One 3-byte SPI frame. Returns the byte clocked out of MISO during the third byte.
        Один кадр SPI из трёх байт. Возвращает байт, принятый с MISO во время третьего байта."""
        io = self.io
        io.set_ui(0)                               # CS_N low, SCK low
        rx = 0
        for byte in (cmd, addr, data):
            for k in range(7, -1, -1):
                m = MOSI if (byte >> k) & 1 else 0
                io.set_ui(m)                       # data changes while SCK is low / данные меняются при низком SCK
                io.set_ui(m | SCK)                 # rising edge: the chip samples MOSI / фронт: чип читает MOSI
                sample = io.get_uo()
                rx = ((rx << 1) | (sample & MISO)) & 0xFF
                io.set_ui(m)                       # falling edge: the chip shifts MISO / спад: чип сдвигает MISO
        io.set_ui(0)
        io.set_ui(CS_N)
        self.busy_at_edge = sample & BUSY  # Reuse the MISO sample on rising edge 24.
        return rx

    def wait_idle(self):
        """Waits until BUSY is low. Returns False on timeout. / Ждёт спада BUSY. При превышении времени возвращает False."""
        for poll in range(self.busy_polls):
            busy = self.io.get_uo() & BUSY
            if poll == 0 and (self.busy_at_edge or busy):
                self.busy_seen += 1
            if not busy:
                return True
        return False

    def frames(self, buf):
        """Runs len(buf) / 3 frames (cmd, addr, data each) and returns one received byte per frame.
        After a write to CTRL the agent waits for the operation to end; a timeout is reported as an exception.
        Выполняет len(buf) / 3 кадров и возвращает по одному принятому байту на кадр.
        После записи в CTRL агент ждёт конца операции; превышение времени даёт исключение."""
        out = bytearray(len(buf) // 3)
        for n in range(len(out)):
            cmd, addr, data = buf[3 * n], buf[3 * n + 1], buf[3 * n + 2]
            out[n] = self.frame(cmd, addr, data)
            self.frame_count += 1
            if cmd == 0x80 and addr == CTRL and data & 3:
                self.starts += 1
                if not self.wait_idle():
                    raise RuntimeError("BUSY did not fall after frame %d" % (self.frame_count - 1))
        return bytes(out)
