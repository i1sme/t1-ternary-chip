#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""PC-side host for T1 on an FPGA board (stage 7) and, later, for the real chip (stage 10).

It drives T1 over SPI through a MicroPython board, mirrors every write into the bit-exact model
(model/t1_chip.py) and compares everything it reads back with the model.

  python3 t1host.py --link model selftest                 # dry run without hardware
  python3 t1host.py --port /dev/ttyACM0 selftest          # Tiny Tapeout demo board + FPGA breakout
  python3 t1host.py --port /dev/ttyACM0 train --mode A --steps 200
  python3 t1host.py --port COM5 --board pins --pins 2,3,4,5,6,7,8 selftest   # any MicroPython board

Commands: selftest (reset state, registers, memory, one inference, one training step),
          train (on-chip training on the digits dataset, every step checked against the model).
The hardware links have not been run on a board yet; the logic above them is tested against the RTL
in ../simtest. See ../README.md.

Программа для ПК: управляет T1 на плате FPGA (этап 7), а позже настоящим чипом (этап 10).
Каждую запись она повторяет в точной модели (model/t1_chip.py) и всё прочитанное сверяет с моделью.
Связь с платой на железе ещё не запускалась; логика поверх неё проверена на RTL в ../simtest.
"""
import argparse
from contextlib import suppress
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "model"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "experiments"))
from t1_chip import T1Chip  # noqa: E402

WRITE, READ = 0x80, 0x00
ID, CTRL, STATUS, LABEL, THR, MARGIN, KEXP, SCRATCH = 0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07
LFSR_LO, LFSR_HI, WLIM, X_BASE, W_BASE = 0x14, 0x15, 0x16, 0x20, 0x80
N_IN, N_CELLS = 32, 128
# Every address that holds state, for full comparisons / все адреса с состоянием, для полной сверки
STATE = list(range(0x00, 0x17)) + list(range(X_BASE, X_BASE + N_IN)) + list(range(W_BASE, W_BASE + N_CELLS))


class LinkError(Exception):
    pass


def checked_reply(reply, expected, source):
    if len(reply) != expected:
        raise LinkError(f"{source}: expected {expected} reply bytes, got {len(reply)}")
    return reply


class Mismatch(Exception):
    pass


# ---------------------------------------------------------------- links / каналы связи

class ModelLink:
    """No hardware: a second copy of the model answers. Checks the program itself.
    Без железа: отвечает вторая копия модели. Проверяет саму программу."""

    def __init__(self):
        self.chip = T1Chip()

    def reset(self):
        self.chip.reset()

    def frames(self, frames):
        out = []
        for cmd, addr, data in frames:
            if cmd == WRITE:
                self.chip.write(addr, data)
                out.append(0)
            else:
                out.append(self.chip.read(addr))
        return checked_reply(out, len(frames), "ModelLink")

    def busy_counts(self):
        return None  # No BUSY pin on the model.

    def close(self):
        pass


class AgentLink:
    """Calls an Agent object directly (used by the simulation test). / Вызывает объект Agent напрямую (для теста в симуляции)."""

    def __init__(self, agent):
        self.agent = agent

    def reset(self):
        self.agent.reset()

    def frames(self, frames):
        reply = self.agent.frames(bytes(b for f in frames for b in f))
        return list(checked_reply(reply, len(frames), "AgentLink"))

    def busy_counts(self):
        return self.agent.busy_seen, self.agent.starts

    def close(self):
        pass


class MpLink:
    """MicroPython board on a serial port. Sends t1_agent.py to the board and calls it through the raw REPL.
    Плата с MicroPython на последовательном порту. Отправляет на неё t1_agent.py и вызывает его через raw REPL."""

    CHUNK = 64          # frames per call / кадров за один вызов

    def __init__(self, port, io_expr):
        from mpremote.transport_serial import SerialTransport
        self.t = SerialTransport(port, baudrate=115200)
        self.init_stdout = ""
        self.frame_count = 0
        entered = False
        try:
            self.t.enter_raw_repl(soft_reset=False)
            entered = True
            with open(os.path.join(HERE, "t1_agent.py"), encoding="utf8") as f:
                self._init_exec(f.read())
            self._init_exec("A = Agent(%s)" % io_expr)
        except BaseException:
            # Preserve the initial failure even if the board stopped responding.
            with suppress(Exception):
                if entered:
                    self.close()
                else:
                    self.t.close()
            raise

    def _exec(self, code):
        from mpremote.transport import TransportExecError
        try:
            return self.t.exec(code)
        except TransportExecError as exc:
            lines = str(exc).strip().splitlines()
            raise LinkError(lines[-1] if lines else "Agent execution failed") from exc

    def _init_exec(self, code):
        output = self._exec(code).decode("utf8", errors="replace")
        self.init_stdout += output
        if output:
            print(output.rstrip())
        # ttboard FPGA loader catches OSError and reports it only on stdout.
        if "error accessing file" in output.lower():
            raise LinkError("FPGA bitstream load failed: " + output.strip())

    def reset(self):
        self._exec("A.reset()")
        self.frame_count = 0

    def frames(self, frames):
        out = []
        for n in range(0, len(frames), self.CHUNK):
            chunk = frames[n:n + self.CHUNK]
            buf = bytes(b for f in chunk for b in f)
            reply = self._exec("print(A.frames(%r).hex())" % buf)
            source = f"MpLink at frame {self.frame_count}"
            try:
                data = bytes.fromhex(reply.decode().strip())
            except ValueError as exc:
                raise LinkError(f"{source}: invalid hex reply") from exc
            out.extend(checked_reply(data, len(chunk), source))
            self.frame_count += len(chunk)
        return checked_reply(out, len(frames), "MpLink")

    def busy_counts(self):
        reply = self._exec("print(A.busy_seen, A.starts)")
        try:
            seen, starts = map(int, reply.split())
        except ValueError as exc:
            raise LinkError("Invalid BUSY counts from agent") from exc
        return seen, starts

    def close(self):
        try:
            self.t.exit_raw_repl()
        finally:
            self.t.close()


# ---------------------------------------------------------------- host / хост

class T1Host:
    """Queues SPI frames, mirrors writes into the model and checks reads against it.
    Копит кадры SPI, повторяет записи в модели и сверяет с ней чтения."""

    def __init__(self, link):
        self.link = link
        self.model = T1Chip()
        self.queue = []          # (cmd, addr, data, expected or None)
        self.frames_sent = 0
        self.checked = 0

    def reset(self):
        self.flush()
        self.link.reset()
        self.model.reset()
        self.frames_sent = self.checked = 0

    def report_busy(self, log):
        counts = self.link.busy_counts()
        if counts is None:
            log("BUSY: unavailable on model link")
            return
        seen, starts = counts
        log("BUSY high after %d of %d starts" % (seen, starts))
        if not seen:
            log("WARNING: BUSY never observed high. With slow bit-banging the operation may "
                "finish before sampling. Retry at a lower chip clock, e.g. --clock 100000.")

    def write(self, addr, data):
        data &= 0xFF
        self.model.write(addr, data)
        self.queue.append((WRITE, addr, data, None))

    def check(self, addr):
        """Queue a read; at flush the value must equal the model. / Ставит чтение в очередь; при отправке значение должно совпасть с моделью."""
        self.queue.append((READ, addr, 0, self.model.read(addr)))

    def flush(self):
        if not self.queue:
            return
        q, self.queue = self.queue, []
        rx = self.link.frames([(c, a, d) for c, a, d, _ in q])
        checked_reply(rx, len(q), "T1Host.flush")
        self.frames_sent += len(q)
        for (cmd, addr, _, want), got in zip(q, rx):
            if want is not None:
                self.checked += 1
                if got != want:
                    raise Mismatch("address 0x%02X: read 0x%02X, model says 0x%02X" % (addr, got, want))

    def check_state(self):
        for addr in STATE:
            self.check(addr)
        self.flush()

    def load_inputs(self, x):
        """Writes only the inputs that differ from what the chip holds. / Пишет только входы, которые отличаются от записанных в чипе."""
        for i, v in enumerate(x):
            if self.model.read(X_BASE + i) != (int(v) & 0xFF):
                self.write(X_BASE + i, int(v))

    def infer(self, x, mode_b=False):
        self.load_inputs(x)
        self.write(CTRL, 0b001 | (0b100 if mode_b else 0))
        self.check(STATUS)
        self.flush()
        return (self.model.read(STATUS) >> 3) & 3

    def train_step(self, x, label, mode_b=False):
        self.load_inputs(x)
        self.write(LABEL, label)
        self.write(CTRL, 0b010 | (0b100 if mode_b else 0))
        self.check(STATUS)
        return (self.model.read(STATUS) >> 3) & 3


# ---------------------------------------------------------------- commands / команды

def selftest(host, log=print):
    host.reset()
    host.check(ID)
    host.check_state()
    log("reset state: ok")
    for v in (0x01, 0x80, 0x55, 0xAA, 0x00):
        host.write(SCRATCH, v)
        host.check(SCRATCH)
    rng = random.Random(1)
    for n in range(N_CELLS):
        host.write(W_BASE + n, rng.randrange(32))
    for i in range(N_IN):
        host.write(X_BASE + i, rng.randrange(256))
    for j in range(4):
        host.write(0x10 + j, rng.randrange(256))
    host.check_state()
    log("registers and memory: ok")
    for mode_b in (False, True):
        host.infer([rng.randrange(-128, 128) for _ in range(N_IN)], mode_b)
        host.check_state()
    log("inference in modes A and B: ok")
    for mode_b in (False, True):
        host.write(MARGIN, 40)
        host.write(KEXP, 1)
        host.train_step([rng.randrange(-128, 128) for _ in range(N_IN)], rng.randrange(4), mode_b)
        host.check_state()
    log("training step in modes A and B: ok")
    host.report_busy(log)
    log("selftest passed: %d frames, %d values compared with the model" % (host.frames_sent, host.checked))


TRAIN_CONFIGS = {"A": dict(mode_b=False, thr=7, margin=128, k=0), "B": dict(mode_b=True, thr=0, margin=16, k=6)}


def train(host, mode="A", steps=200, check_every=50, test_n=100, seed=0, log=print):
    """On-chip training on the digits dataset. Every step's STATUS and, every check_every steps,
    the whole state are compared with the model. Ends with an accuracy measurement done by the chip itself.
    Обучение на кристалле на наборе цифр. STATUS каждого шага и всё состояние каждые check_every шагов
    сверяются с моделью. В конце точность измеряется самим чипом."""
    from dataset import make
    cfg = TRAIN_CONFIGS[mode]
    x_tr, y_tr = make(steps, 100 + seed)
    x_te, y_te = make(test_n, 200 + seed)
    host.reset()
    host.check(ID)
    host.flush()
    host.write(THR, cfg["thr"])
    host.write(MARGIN, cfg["margin"])
    host.write(KEXP, cfg["k"])
    t0 = time.time()
    for n in range(steps):
        host.train_step([int(v) for v in x_tr[n]], int(y_tr[n]), cfg["mode_b"])
        if (n + 1) % check_every == 0 or n + 1 == steps:
            host.check_state()
            log("step %d: state matches the model" % (n + 1))
    right = sum(host.infer([int(v) for v in x_te[n]], cfg["mode_b"]) == int(y_te[n]) for n in range(test_n))
    host.check_state()
    host.report_busy(log)
    log("mode %s: %d training steps, accuracy %d/%d, %d frames, %d values compared, %.1f s"
        % (mode, steps, right, test_n, host.frames_sent, host.checked, time.time() - t0))
    return right / test_n


def main():
    p = argparse.ArgumentParser(description="T1 host: drives the chip over SPI and checks it against the model")
    p.add_argument("--link", choices=["mp", "model"], default="mp", help="mp: MicroPython board on --port; model: dry run")
    p.add_argument("--port", default="/dev/ttyACM0")
    p.add_argument("--board", choices=["ttboard", "pins"], default="ttboard")
    p.add_argument("--project", default="tt_um_i1sme_t1", help="bitstream name on the Tiny Tapeout board; empty to skip")
    p.add_argument("--clock", type=int, default=10_000_000, help="chip clock in Hz")
    p.add_argument("--pins", default="", help="for --board pins: GPIO numbers sck,cs_n,mosi,miso,busy,rst_n,clk")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("selftest")
    t = sub.add_parser("train")
    t.add_argument("--mode", choices=["A", "B"], default="A")
    t.add_argument("--steps", type=int, default=200)
    t.add_argument("--check-every", type=int, default=50)
    t.add_argument("--test", type=int, default=100)
    args = p.parse_args()

    link = None
    try:
        if args.link == "model":
            link = ModelLink()
        elif args.board == "ttboard":
            link = MpLink(args.port, "TTBoardIO(%r, %d)" % (args.project, args.clock))
        else:
            pins = [int(v) for v in args.pins.split(",")]
            if len(pins) != 7:
                p.error("--pins needs 7 GPIO numbers: sck,cs_n,mosi,miso,busy,rst_n,clk")
            link = MpLink(args.port, "PinIO(%s, %d)" % (", ".join(map(str, pins)), args.clock))
        host = T1Host(link)
        if args.command == "selftest":
            selftest(host)
        else:
            train(host, args.mode, args.steps, args.check_every, args.test)
    except Mismatch as e:
        sys.exit("MISMATCH after %d frames: %s" % (host.frames_sent, e))
    except LinkError as e:
        sys.exit("LINK ERROR: %s" % e)
    finally:
        if link is not None:
            link.close()


if __name__ == "__main__":
    main()
