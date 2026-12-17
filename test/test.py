# SPDX-License-Identifier: Apache-2.0
"""Cocotb tests for T1. The chip is driven over SPI exactly as a host would drive it,
and every value read back is compared with the bit-exact Python model in ../model.

The same file runs against the RTL (make) and against the gate-level netlist (make GATES=yes).
The exhaustive regression (210 000 SPI operations, 200 000 random training steps) lives in ../sim.
"""
import os
import random
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge, Timer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "model"))
from t1_chip import T1Chip  # noqa: E402

N_IN, N_OUT = 32, 4
CTRL, STATUS, LABEL, THR, MARGIN, KEXP, SCRATCH, WLIM = 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x16
INFER_CYCLES, TRAIN_CYCLES = 260, 516
SPI_HALF_NS = 250          # 2 MHz SPI clock
CLK_NS = 40                # 25 MHz system clock


class Host:
    """SPI host plus the reference model. Every write goes to both."""

    def __init__(self, dut):
        self.dut = dut
        self.model = T1Chip()
        self.pins = 0b010   # ui_in: bit0 SCK, bit1 CS_N, bit2 MOSI
        self.frames = 0

    def _drive(self, sck=None, cs_n=None, mosi=None):
        for bit, val in ((0, sck), (1, cs_n), (2, mosi)):
            if val is not None:
                self.pins = (self.pins & ~(1 << bit)) | (int(val) << bit)
        self.dut.ui_in.value = self.pins

    async def start(self):
        dut = self.dut
        cocotb.start_soon(Clock(dut.clk, CLK_NS, unit="ns").start())
        dut.ena.value = 1
        dut.uio_in.value = 0
        self._drive(sck=0, cs_n=1, mosi=0)
        dut.rst_n.value = 0
        await ClockCycles(dut.clk, 10)
        dut.rst_n.value = 1
        await ClockCycles(dut.clk, 5)
        self.model.reset()

    async def _frame(self, cmd, addr, data):
        self._drive(cs_n=0)
        await Timer(SPI_HALF_NS, unit="ns")
        rx = 0
        for byte in (cmd, addr, data):
            for k in range(7, -1, -1):
                self._drive(mosi=(byte >> k) & 1)
                await Timer(SPI_HALF_NS, unit="ns")
                self._drive(sck=1)
                rx = ((rx << 1) | (int(self.dut.uo_out.value) & 1)) & 0xFF
                await Timer(SPI_HALF_NS, unit="ns")
                self._drive(sck=0)
        await Timer(SPI_HALF_NS, unit="ns")
        self._drive(cs_n=1)
        await Timer(2 * SPI_HALF_NS, unit="ns")
        self.frames += 1
        return rx

    async def write(self, addr, data):
        """Write a register on the chip and in the model."""
        await self._frame(0x80, addr, data & 0xFF)
        self.model.write(addr, data & 0xFF)

    async def read(self, addr):
        return await self._frame(0x00, addr, 0x00)

    async def check(self, addr, what=""):
        got, exp = await self.read(addr), self.model.read(addr)
        assert got == exp, f"{what} addr 0x{addr:02x}: chip 0x{got:02x}, model 0x{exp:02x}"

    def busy(self):
        return (int(self.dut.uo_out.value) >> 1) & 1

    async def run(self, ctrl):
        """Start an operation, wait for BUSY to fall and return its length in clock cycles."""
        await self.write(CTRL, ctrl)
        for _ in range(8):                      # BUSY rises two or three cycles after the last SPI bit
            if self.busy():
                break
            await RisingEdge(self.dut.clk)
        assert self.busy(), "BUSY never rose"
        return await self.wait_idle()

    async def wait_idle(self):
        cycles = 0
        while self.busy():
            await RisingEdge(self.dut.clk)
            cycles += 1
            assert cycles < 2000, "BUSY never fell"
        return cycles

    async def load(self, cells, xs, bs):
        for n, c in enumerate(cells):
            await self.write(0x80 + n, c)
        for i, x in enumerate(xs):
            await self.write(0x20 + i, x)
        for j, b in enumerate(bs):
            await self.write(0x10 + j, b)

    async def check_result(self):
        for a in range(0x08, 0x10):
            await self.check(a, "sum Y")
        await self.check(STATUS, "STATUS")
        status = self.model.read(STATUS)
        uo = int(self.dut.uo_out.value)
        assert (uo >> 4) & 3 == (status >> 3) & 3, "RESULT pins differ from STATUS"
        assert (uo >> 3) & 1 == (status >> 2) & 1, "ERR pin differs from STATUS"

    async def check_state(self):
        """Everything a training step may change."""
        for n in range(N_IN * N_OUT):
            await self.check(0x80 + n, "weight cell")
        for a in (0x10, 0x11, 0x12, 0x13, 0x14, 0x15):
            await self.check(a, "bias / LFSR")
        await self.check_result()


@cocotb.test()
async def test_reset_and_registers(dut):
    h = Host(dut)
    await h.start()
    for a in (0x00, STATUS, LABEL, THR, MARGIN, KEXP, SCRATCH, 0x14, 0x15, WLIM, 0x10, 0x08, 0x20, 0x80, 0xFF, 0x17, 0x40):
        await h.check(a, "reset value")
    for v in (0x01, 0x80, 0x55, 0xAA, 0xFF, 0x00):
        await h.write(SCRATCH, v)
        await h.check(SCRATCH, "scratch")
    await h.write(0x00, 0x5A)                   # ID is read-only
    await h.write(0x40, 0x5A)                   # unmapped address
    await h.check(0x00, "ID")
    await h.check(0x40, "unmapped")
    uo = int(dut.uo_out.value)
    assert uo >> 6 == 0 and int(dut.uio_oe.value) == 0 and int(dut.uio_out.value) == 0, "reserved pins must be zero"


@cocotb.test()
async def test_inference(dut):
    h = Host(dut)
    await h.start()
    rng = random.Random(1)
    # mode B: the two low bits of each cell are the trit
    await h.load([rng.choice((0b00, 0b01, 0b11)) for _ in range(128)],
                 [rng.randint(-128, 127) for _ in range(32)], [rng.randint(-128, 127) for _ in range(4)])
    cycles = await h.run(0b101)
    dut._log.info(f"inference: BUSY high for {cycles} cycles after the SPI frame")
    await h.check_result()
    # illegal trit code 10 counts as zero and raises ERR; the next clean run clears it
    await h.write(0x80 + 37, 0b10)
    await h.run(0b101)
    await h.check_result()
    assert h.model.read(STATUS) & 0b100, "model did not flag the illegal code"
    await h.write(0x80 + 37, 0b00)
    await h.run(0b101)
    await h.check_result()
    # mode A: 5-bit latent weights, trit taken by threshold T
    await h.load([rng.randint(0, 31) for _ in range(128)], [rng.randint(-128, 127) for _ in range(32)], [0, 0, 0, 0])
    for thr in (1, 4, 9, 15):
        await h.write(THR, thr)
        await h.run(0b001)
        await h.check_result()
    # extremes: all weights +1 and all inputs at the limits must not overflow the sums
    await h.load([0b01] * 128, [127] * 16 + [-128] * 16, [127, -128, 127, -128])
    await h.run(0b101)
    await h.check_result()


@cocotb.test()
async def test_training_step(dut):
    h = Host(dut)
    await h.start()
    rng = random.Random(2)
    xs = [rng.randint(-128, 127) for _ in range(31)] + [0]      # x = 0 must leave its weights alone
    # mode A, including a narrowed latent range (WLIM) so that saturation is exercised
    await h.load([rng.randint(0, 31) for _ in range(128)], xs, [126, -127, 5, -5])
    for label, margin, thr, wlim in ((2, 200, 4, 0x0F), (0, 255, 2, 0x14)):
        await h.write(LABEL, label); await h.write(MARGIN, margin); await h.write(THR, thr); await h.write(WLIM, wlim)
        await h.run(0b010)
        await h.check_state()
    # margin boundary: a sum of exactly 4*M (own class) or -4*M (other classes) must not trigger an update,
    # one step closer must
    await h.load([0] * 128, xs, [8, -8, -8, -8])
    await h.write(LABEL, 0); await h.write(THR, 4); await h.write(WLIM, 0x0F)
    for margin in (2, 3):
        await h.write(MARGIN, margin)
        await h.run(0b010)
        await h.check_state()
    # mode B: stochastic trit updates driven by the LFSR
    await h.load([rng.choice((0b00, 0b01, 0b11, 0b10)) for _ in range(128)], xs, [0, 0, 0, 0])
    await h.write(0x14, 0xE1); await h.write(0x15, 0xAC)
    for label, k in ((1, 0), (3, 2)):
        await h.write(LABEL, label); await h.write(MARGIN, 255); await h.write(KEXP, k)
        await h.run(0b110)
        await h.check_state()


@cocotb.test()
async def test_operation_timing_and_busy_rules(dut):
    h = Host(dut)
    await h.start()
    await h.load([(7 * n + 3) & 31 for n in range(128)], [(37 * n + 11) & 0xFF for n in range(32)], [1, 2, 3, 4])
    await h.write(LABEL, 1); await h.write(MARGIN, 10)

    async def measure(ctrl):
        """Exact BUSY length in clock cycles, counted on the pin."""
        counter = {"n": 0, "stop": False}

        async def count():
            for _ in range(3000):
                if counter["stop"]:
                    return
                await RisingEdge(dut.clk)
                if h.busy():
                    counter["n"] += 1
            raise AssertionError("BUSY measurement timed out")

        task = cocotb.start_soon(count())
        await h.run(ctrl)
        await ClockCycles(dut.clk, 3)
        counter["stop"] = True
        await task
        return counter["n"]

    assert await measure(0b001) == INFER_CYCLES
    assert await measure(0b010) == TRAIN_CYCLES
    await h.check_state()
    # While a training step runs (20.6 us): W and X read as 0x00 and STATUS shows BUSY.
    # A read frame started right after the start command samples its data 9.5 us into the step.
    for addr, expect in ((0x80 + 0x55, 0x00), (0x20 + 0x11, 0x00), (STATUS, None)):
        await h._frame(0x80, CTRL, 0b010)
        h.model.write(CTRL, 0b010)
        got = await h.read(addr)
        assert h.busy(), "the step should still be running"
        if expect is None:
            assert got & 1 == 1, "STATUS must show BUSY"
        else:
            assert got == expect, f"memory read during an operation returned 0x{got:02x}"
        await h.wait_idle()
    # A write that lands while BUSY (12.75 us into the step) must be dropped.
    await h.write(SCRATCH, 0x11)
    await h._frame(0x80, CTRL, 0b010)
    h.model.write(CTRL, 0b010)
    await h._frame(0x80, SCRATCH, 0xEE)
    assert h.busy(), "the step should still be running"
    await h.wait_idle()
    await h.check(SCRATCH, "write during BUSY")
    await h.check_state()


@cocotb.test()
async def test_learns_on_chip(dut):
    """Train four classes from zero weights on the chip itself, then classify."""
    h = Host(dut)
    await h.start()
    rng = random.Random(3)
    protos = [[rng.choice((-60, 60)) for _ in range(32)] for _ in range(4)]
    await h.write(MARGIN, 64); await h.write(THR, 2); await h.write(WLIM, 0x0F)
    for step in range(12):
        label = step % 4
        for i, x in enumerate(protos[label]):
            await h.write(0x20 + i, max(-128, min(127, x + rng.randint(-20, 20))))
        await h.write(LABEL, label)
        await h.run(0b010)
    await h.check_state()
    for label in range(4):
        for i, x in enumerate(protos[label]):
            await h.write(0x20 + i, x)
        await h.run(0b001)
        await h.check_result()
        assert (int(dut.uo_out.value) >> 4) & 3 == label, f"class {label} was not learned"
    dut._log.info(f"{h.frames} SPI frames in this test")
