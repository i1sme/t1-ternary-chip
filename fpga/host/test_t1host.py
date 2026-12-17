# SPDX-License-Identifier: Apache-2.0
"""Transport and diagnostics tests. No simulator, serial port or board required."""
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from t1_agent import Agent, BUSY, TTBoardIO
from t1host import (AgentLink, CTRL, ID, LinkError, Mismatch, ModelLink, MpLink,
                    READ, T1Host, WRITE, selftest, train)

READ_ID = (READ, ID, 0)


@pytest.fixture
def serial(monkeypatch):
    port = Mock()
    port.exec.return_value = b""
    module = SimpleNamespace(SerialTransport=Mock(return_value=port))
    monkeypatch.setitem(sys.modules, "mpremote.transport_serial", module)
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


def test_startup_and_busy_count(serial, capsys):
    serial.exec.side_effect = [b"ready\n", b"Transmission complete\n", b"4\r\n"]
    link = MpLink("fake", "FakeIO()")
    assert link.init_stdout == capsys.readouterr().out == "ready\nTransmission complete\n"
    assert link.busy_seen() == 4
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
        assert any("WARNING: BUSY never observed high" in line for line in messages)


def test_busy_count_once_per_start_and_timeout():
    io = Mock()
    agent = Agent(io, busy_polls=3)
    agent.frame = Mock(return_value=0)
    io.get_uo.side_effect = [BUSY, BUSY, 0, BUSY, 0]
    agent.frames(bytes([WRITE, CTRL, 1, WRITE, CTRL, 2]))
    assert agent.busy_seen == 2
    agent.reset()
    assert agent.busy_seen == 0
    io.get_uo.side_effect = None
    io.get_uo.return_value = BUSY
    with pytest.raises(RuntimeError, match="BUSY did not fall"):
        agent.frames(bytes([WRITE, CTRL, 1]))
