# SPDX-License-Identifier: Apache-2.0
"""Runs the real host program and the real board agent against the RTL.

The agent talks to a stand-in for the board I/O that drives the simulated pins. Each pin change takes
several clock cycles, like slow bit-banging from MicroPython at a 10 MHz chip clock.
Not covered here: the USB serial link (MpLink) and the board SDK calls (TTBoardIO, PinIO).

Запускает настоящую программу хоста и настоящий агент платы на RTL.
Агент работает с заменой ввода-вывода платы, которая управляет выводами в симуляции. Здесь не проверяются
связь по USB (MpLink) и вызовы SDK платы (TTBoardIO, PinIO).
"""
import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.task import bridge, resume
from cocotb.triggers import ClockCycles

HOST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "host")
sys.path.insert(0, HOST)
import t1host  # noqa: E402
from t1_agent import Agent  # noqa: E402

CLK_NS = 100            # 10 MHz, as on the FPGA board / как на плате FPGA
CYCLES_PER_PIN_WRITE = 5


class SimIO:
    def __init__(self, dut):
        self.dut = dut

    @resume
    async def set_ui(self, value):
        self.dut.ui_in.value = value
        await ClockCycles(self.dut.clk, CYCLES_PER_PIN_WRITE)

    @resume
    async def get_uo(self):
        await ClockCycles(self.dut.clk, 1)
        return int(self.dut.uo_out.value)

    @resume
    async def reset(self):
        self.dut.rst_n.value = 0
        await ClockCycles(self.dut.clk, 10)
        self.dut.rst_n.value = 1
        await ClockCycles(self.dut.clk, 5)


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, CLK_NS, unit="ns").start())
    dut.ena.value = 1
    dut.uio_in.value = 0
    dut.ui_in.value = 0b010
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 2)
    # the agent touches the pins when created, so it is built on the bridged thread / агент трогает выводы при создании
    return await bridge(lambda: t1host.T1Host(t1host.AgentLink(Agent(SimIO(dut)))))()


@cocotb.test()
async def test_selftest(dut):
    host = await start(dut)
    await bridge(t1host.selftest)(host, dut._log.info)
    assert host.checked > 1000
    assert host.link.busy_counts() == (4, 4)


@cocotb.test()
async def test_training_matches_model(dut):
    host = await start(dut)
    for mode in ("A", "B"):
        await bridge(t1host.train)(host, mode, 12, 6, 6, 0, dut._log.info)
        assert host.link.busy_counts() == (18, 18)


@cocotb.test()
async def test_host_detects_a_wrong_chip(dut):
    """The comparison must fail when the chip and the model disagree: here the model is given a different weight.
    Сверка обязана сработать, когда чип и модель расходятся: здесь модели дан другой вес."""
    host = await start(dut)

    def scenario():
        host.reset()
        host.write(0x80, 5)
        host.flush()
        host.model.write(0x80, 6)
        try:
            host.check_state()
        except t1host.Mismatch:
            return True
        return False

    assert await bridge(scenario)()
