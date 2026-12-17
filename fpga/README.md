# T1 on an FPGA (stage 7)

Русская версия: [README.ru.md](README.ru.md).

This folder holds everything needed to run T1 on an FPGA board before the chip is ordered: the build for the board,
the program that drives it from a PC, and a test of that program against the RTL. No board has been connected yet;
what has and has not been checked is listed at the end.

Target board: the Tiny Tapeout FPGA Development Kit, that is the FPGA breakout (Lattice iCE40UP5K) on the Tiny Tapeout
ETR demo board. Its RP2350B runs MicroPython, loads the bitstream, generates the clock and drives
the project pins, so no other hardware is needed. The pins are the same as on the future chip.

## What is here

| Path | What it is |
| --- | --- |
| `build.sh` | Local build with the open tools (Yosys, nextpnr). Repeats the `fpga` GitHub workflow. |
| `tt_fpga_top.v`, `tt_fpga_fabricfoxv2.pcf` | Top-level wrapper and pin numbers of the breakout, copied unchanged from TinyTapeout/tt-support-tools (Apache-2.0). |
| `host/t1host.py` | PC program: sends SPI frames, mirrors every write into the model `model/t1_chip.py`, compares every read with it. |
| `host/t1_agent.py` | Small MicroPython program for the board: bit-bangs SPI on the T1 pins. The PC program uploads it by itself. |
| `host/test_t1host.py` | Transport and diagnostic tests without a board or simulator. |
| `simtest/` | cocotb test that runs the real `t1host.py` and `t1_agent.py` against the RTL at a 10 MHz clock. |

## Build result

Run the commands in this file from `fpga/`. The build script recreates `build/` each time.

    pip install yowasp-yosys yowasp-nextpnr-ice40
    bash build.sh            # about one minute, output in build/tt_um_i1sme_t1.bin

| | iCE40UP5K, local build of 17 Dec 2026 (`build/02-nextpnr.log`) |
| --- | --- |
| Logic cells | 2772 of 5280 (52%) |
| Maximum clock | 20.70 MHz |
| Target of the build | 12 MHz, met |

An earlier build used 2826 cells (53%) and reached 20.5 to 22.6 MHz over three placement seeds.

The chip target of 25 MHz does not fit this FPGA, so on the board T1 runs at 10 MHz. The logic is the same; only the
duration of an operation changes (a training step takes 52 us instead of 21 us). The `fpga` workflow on GitHub builds
the same bitstream on every push and stores it as the `fpga_bitstream` artifact.

The agent drives SPI in software (mode 0, MSB first). On the [ETR pinout](https://github.com/TinyTapeout/tt-demo-pcb#rp2-pinout),
T1's SCK is on `ui_in[0]` (GPIO17), while SPI0's clock is on GPIO18, T1's CS_N. The RP2350 hardware SPI
cannot use this assignment. On another board with hardware SPI, keep SCK at or below 1 MHz for a 10 MHz
project clock. Leave CS_N high for at least 4 project clock cycles between frames.

## When the board arrives

1. Assemble the kit and connect the demo board over USB. It appears as a serial port
   (`/dev/ttyACM0` on Linux, `/dev/cu.usbmodem…` on macOS, `COMn` on Windows). Use your port below.
   Check and, if needed, update the [ETR firmware](https://tinytapeout.com/guides/get-started-demoboard-etr/) before copying the
   bitstream. Back up files including `config.ini` before upgrading, as the update can erase them.
2. `pip install mpremote==1.29.0 numpy`, then build the bitstream (`bash build.sh`) or download `fpga_bitstream` from GitHub.
3. Copy the bitstream to the board, into the `/bitstreams` folder of its filesystem:
   `mpremote connect /dev/ttyACM0 fs mkdir :bitstreams` (if missing), then
   `mpremote connect /dev/ttyACM0 cp build/tt_um_i1sme_t1.bin :bitstreams/tt_um_i1sme_t1.bin + reset`.
4. After reset, open the REPL with `mpremote connect /dev/ttyACM0 repl` and check that the SDK sees T1.

   ```python
   from ttboard.demoboard import DemoBoard
   tt = DemoBoard.get()
   print(tt.shuttle.has("tt_um_i1sme_t1"))
   ```

   Expect `True`. If it prints `False`, check the breakout and bitstream path. Leave the REPL before running the host.
5. `python3 host/t1host.py --port /dev/ttyACM0 selftest`. Expected last line:
   `selftest passed: 1414 frames, 1108 values compared with the model`.
6. `python3 host/t1host.py --port /dev/ttyACM0 train --mode A --steps 200`. The chip trains on the digits dataset,
   the whole state is compared with the model every 50 steps, and the accuracy is measured by the chip itself.
   In the model, 100 steps in mode A already give about 90%. Mode B needs thousands of steps (`--mode B --steps 5000`):
   with k = 6 the update test passes about once in 64 trials.

Any mismatch stops the program with the address, the value read and the value the model expected.
The same two commands run without hardware with `--link model`.

The host checks for one reply byte per frame, including each USB chunk. It prints the SDK startup output,
stops on a bitstream file access error and closes the port if initialisation fails. After project selection
the agent restores `ASIC_RP_CONTROL` if needed. Both commands check the chip ID after reset.

`BUSY high after N of M starts` reports how many of the M starts since reset showed BUSY high.
The agent counts each start once if BUSY is high at the 24th rising SCK edge or at the first poll
after the frame. Slow bit-banging can miss a short operation at both samples. If N is zero, retry
at a lower chip clock with `--clock 100000 selftest` (100 kHz).
If BUSY stays high for 2000 polls, the agent stops and reports the frame index (from zero since reset).

## Another board

The PC program does not depend on the board. Two things change:

- The build: another `.pcf` file with the pin numbers and other nextpnr options in `build.sh` (for example
  `--hx8k --package ct256`). The wrapper `tt_fpga_top.v` has no board-specific parts apart from the iCE40 pin primitive
  for the unused `uio` pins.
- The pins on the host side: `--board pins --pins sck,cs_n,mosi,miso,busy,rst_n,clk` makes the agent use plain GPIO
  numbers of any MicroPython board (for example a Raspberry Pi Pico) and generate the clock with PWM.

## What is verified and what is not

Verified without hardware:

- the build fits the FPGA and meets timing at 12 MHz (local run, open tools).
- all 3 tests in `simtest` pass. The host and agent drive the RTL through a self-test (1108 values compared)
  and 12 training steps in each mode with full state checks. The tests also check the BUSY counts
  and detect a deliberately wrong model.
- the dry run `--link model` and all 17 host tests (`python3 -m pytest -q host/test_t1host.py`), including
  simulated transport errors, GPIO mode changes, BUSY counts and timeouts.
- the calls used by the host and agent were checked against the sources of `mpremote` 1.29.0 and SDK `ttboard` v3.1.3.

Not verified, because it needs the board:

- the USB link to MicroPython (`MpLink`) and the calls into the Tiny Tapeout SDK (`TTBoardIO`: project selection,
  bitstream loading, 10 MHz clock, reset, pin access and the first self-test).
- the speed: bit-banging from MicroPython is estimated at a few milliseconds per frame, so the self-test should take
  seconds and 200 training steps under a minute;
- the behaviour of the real FPGA pins (the synchronisers in T1 are designed for a slow, asynchronous SPI clock).
