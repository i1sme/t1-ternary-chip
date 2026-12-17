# SPDX-License-Identifier: Apache-2.0
"""Transport and diagnostics tests. No simulator, serial port or board required."""
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from t1_agent import Agent, BUSY, MISO, TTBoardIO
from t1host import (AgentLink, CTRL, ID, LinkError, Mismatch, ModelLink, MpLink,
                    READ, T1Host, WRITE, main, selftest, train)

READ_ID = (READ, ID, 0)


class TransportExecError(Exception):
    pass


@pytest.fixture
def serial(monkeypatch):
    port = Mock()
    port.exec.return_value = b""
    module = SimpleNamespace(SerialTransport=Mock(return_value=port))
    monkeypatch.setitem(sys.modules, "mpremote.transport_serial", module)
    monkeypatch.setitem(sys.modules, "mpremote.transport",
                        SimpleNamespace(TransportExecError=TransportExecError))
    return port


@pytest.mark.parametrize("size", [0, 1, 3])
def test_bad_reply_length(size, serial):
    data = bytes(size)
    agent = Mock()
    agent.frames.return_value = data
    with pytest.raises(LinkError, match="AgentLink"):
        AgentLink(agent).frames([READ_ID] * 2)

    link = MpLink("fake", "FakeIO()")
    serial.exec.return_value = data.hex().encode()
    with pytest.raises(LinkError, match="MpLink at frame 0"):
        link.frames([READ_ID] * 2)
    link.close()

    host = T1Host(agent)
    host.check(ID)
    host.check(ID)
    with pytest.raises(LinkError, match="T1Host.flush"):
        host.flush()
    assert host.checked == 0


def test_chunk_lengths_cannot_cancel(serial):
    link = MpLink("fake", "FakeIO()")
    serial.exec.side_effect = [b"00" * (link.CHUNK - 1), b"0000"]
    with pytest.raises(LinkError, match="frame 0"):
        link.frames([READ_ID] * (link.CHUNK + 1))
    serial.exec.side_effect = [b"00" * link.CHUNK, b""]
    with pytest.raises(LinkError, match=f"frame {link.CHUNK}"):
        link.frames([READ_ID] * (link.CHUNK + 1))
    link.close()


@pytest.mark.parametrize("stage", ["enter_raw_repl", "exec", "exit_raw_repl"])
def test_close_on_error(serial, stage):
    getattr(serial, stage).side_effect = OSError(stage)
    with pytest.raises(OSError, match=stage):
        link = MpLink("fake", "FakeIO()")
        assert stage == "exit_raw_repl"
        link.close()
    serial.close.assert_called_once()


def test_bitstream_load_failed(serial, capsys):
    serial.exec.side_effect = [b"", b"Error accessing file: [Errno 2] ENOENT\r\nState machine deactivated\r\n"]
    with pytest.raises(LinkError, match="bitstream load failed"):
        MpLink("fake", "FakeIO()")
    assert "ENOENT" in capsys.readouterr().out
    serial.close.assert_called_once()


def test_init_error_survives_failed_exit(serial):
    serial.exec.side_effect = [b"", b"Error accessing file: ENOENT\r\n"]
    serial.exit_raw_repl.side_effect = OSError("exit failed")
    with pytest.raises(LinkError, match="bitstream load failed.*ENOENT"):
        MpLink("fake", "FakeIO()")
    serial.exit_raw_repl.assert_called_once()
    serial.close.assert_called_once()


def test_agent_error_in_main(serial, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["t1host.py", "--port", "fake", "selftest"])
    error = TransportExecError("Traceback (most recent call last):\r\n"
                               "  File \"<stdin>\", line 1\r\n"
                               "RuntimeError: BUSY did not fall after frame 67\r\n")
    serial.exec.side_effect = [b"", b"", b"", b"00" * MpLink.CHUNK, error]
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == "LINK ERROR: RuntimeError: BUSY did not fall after frame 67"
    serial.close.assert_called_once()


def test_startup_and_busy_count(serial, capsys):
    serial.exec.side_effect = [b"ready\n", b"Transmission complete\n", b"4 5\r\n"]
    link = MpLink("fake", "FakeIO()")
    assert link.init_stdout == capsys.readouterr().out == "ready\nTransmission complete\n"
    assert link.busy_counts() == (4, 5)
    link.close()


def test_enable_changes_mode(monkeypatch):
    board = Mock()
    board.shuttle.project.enable.side_effect = lambda: setattr(board, "mode", 0)
    monkeypatch.setitem(sys.modules, "ttboard.demoboard", SimpleNamespace(DemoBoard=Mock()))
    sys.modules["ttboard.demoboard"].DemoBoard.get.return_value = board
    monkeypatch.setitem(sys.modules, "ttboard.mode", SimpleNamespace(RPMode=SimpleNamespace(ASIC_RP_CONTROL=1)))
    TTBoardIO("project", 10_000_000)
    board.shuttle.project.enable.assert_called_once()
    assert board.mode == 1


def test_train_checks_id_first():
    link = Mock()
    link.frames.return_value = [0]
    with pytest.raises(Mismatch, match="address 0x00"):
        train(T1Host(link), steps=1, test_n=1)
    link.frames.assert_called_once_with([READ_ID])


def test_busy_never_high():
    io = Mock()
    io.get_uo.return_value = 0
    chip = ModelLink()
    io.reset.side_effect = chip.reset
    agent = Agent(io)
    agent.frame = lambda *frame: chip.frames([frame])[0]
    host = T1Host(AgentLink(agent))
    for command in (selftest, train):
        messages = []
        options = {"steps": 1, "test_n": 1} if command is train else {}
        command(host, log=messages.append, **options)
        assert agent.busy_seen == 0
        starts = 2 if command is train else 4
        assert f"BUSY high after 0 of {starts} starts" in messages
        assert any("WARNING: BUSY never observed high" in line and "--clock 100000" in line
                   for line in messages)
        assert "wiring" not in " ".join(messages).lower()


def test_slow_io_busy_only_on_last_edge():
    io = Mock()
    # The operation ends between the last MISO sample and the first poll.
    io.get_uo.side_effect = [0] * 23 + [BUSY | MISO, 0]
    agent = Agent(io)
    assert agent.frames(bytes([WRITE, CTRL, 1])) == b"\x01"
    assert io.get_uo.call_count == 25
    assert agent.busy_seen == 1
    assert agent.starts == 1


def test_timeout_frame_since_reset():
    io = Mock()
    io.get_uo.return_value = BUSY
    agent = Agent(io, busy_polls=2)
    agent.frame = Mock(return_value=0)
    agent.frames(bytes(READ_ID) * MpLink.CHUNK)
    start = bytes([WRITE, CTRL, 2])
    with pytest.raises(RuntimeError, match="after frame 67$"):
        agent.frames(bytes(READ_ID) * 3 + start)
    agent.reset()
    with pytest.raises(RuntimeError, match="after frame 0$"):
        agent.frames(start)


def test_busy_count_once_per_start_and_timeout():
    io = Mock()
    agent = Agent(io, busy_polls=3)
    io.get_uo.side_effect = ([BUSY] * 24 + [0] * 24 + [BUSY, BUSY, 0]
                             + [0] * 23 + [BUSY, BUSY, 0])
    agent.frames(bytes([WRITE, CTRL, 4, WRITE, CTRL, 1, WRITE, CTRL, 2]))
    assert agent.busy_seen == agent.starts == 2
    agent.reset()
    assert agent.busy_seen == agent.starts == 0
    io.get_uo.side_effect = None
    io.get_uo.return_value = BUSY
    with pytest.raises(RuntimeError, match="BUSY did not fall"):
        agent.frames(bytes([WRITE, CTRL, 1]))
