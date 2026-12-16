# T1 on an FPGA (stage 7)

Русская версия: [README.ru.md](README.ru.md).

This folder holds everything needed to run T1 on an FPGA board before the chip is ordered: the build for the board,
the program that drives it from a PC, and a test of that program against the RTL. No board has been connected yet;
what has and has not been checked is listed at the end.

Target board: the Tiny Tapeout FPGA Development Kit, that is the FPGA breakout (Lattice iCE40UP5K) on the Tiny Tapeout
demo board. The demo board's RP2 microcontroller runs MicroPython, loads the bitstream, generates the clock and drives
the project pins, so no other hardware is needed. The pins are the same as on the future chip.

## What is here

| Path | What it is |
| --- | --- |
| `build.sh` | Local build with the open tools (Yosys, nextpnr). Repeats the `fpga` GitHub workflow. |
| `tt_fpga_top.v`, `tt_fpga_fabricfoxv2.pcf` | Top-level wrapper and pin numbers of the breakout, copied unchanged from TinyTapeout/tt-support-tools (Apache-2.0). |
| `host/t1host.py` | PC program: sends SPI frames, mirrors every write into the model `model/t1_chip.py`, compares every read with it. |
| `host/t1_agent.py` | Small MicroPython program for the board: bit-bangs SPI on the T1 pins. The PC program uploads it by itself. |
| `simtest/` | cocotb test that runs the real `t1host.py` and `t1_agent.py` against the RTL at a 10 MHz clock. |

## Build result

    pip install yowasp-yosys yowasp-nextpnr-ice40
    bash build.sh            # about one minute, output in build/tt_um_i1sme_t1.bin

| | iCE40UP5K |
| --- | --- |
| Logic cells | 2826 of 5280 (53%) |
| Maximum clock | about 21 MHz (20.5 to 22.6 MHz over three placement seeds) |
| Target of the build | 12 MHz, met |

The chip target of 25 MHz does not fit this FPGA, so on the board T1 runs at 10 MHz. The logic is the same; only the
duration of an operation changes (a training step takes 52 us instead of 21 us). The `fpga` workflow on GitHub builds
the same bitstream on every push and stores it as the `fpga_bitstream` artifact.

## When the board arrives

1. Assemble the kit and connect the demo board over USB. It appears as a serial port
   (`/dev/ttyACM0` on Linux, `COMn` on Windows).
2. `pip install mpremote numpy`, then build the bitstream (`bash build.sh`) or download `fpga_bitstream` from GitHub.
3. Copy the bitstream to the board, into the `/bitstreams` folder of its filesystem:
   `mpremote connect /dev/ttyACM0 fs mkdir :bitstreams` (once), then
   `mpremote connect /dev/ttyACM0 cp build/tt_um_i1sme_t1.bin :bitstreams/tt_um_i1sme_t1.bin + reset`.
4. `python3 host/t1host.py --port /dev/ttyACM0 selftest`. Expected last line:
   `selftest passed: 1414 frames, 1108 values compared with the model`.
5. `python3 host/t1host.py --port /dev/ttyACM0 train --mode A --steps 200`. The chip trains on the digits dataset,
   the whole state is compared with the model every 50 steps, and the accuracy is measured by the chip itself.
   In the model, 100 steps in mode A already give about 90%. Mode B needs thousands of steps (`--mode B --steps 5000`):
   with k = 6 a weight moves on one step in 64.

Any mismatch stops the program with the address, the value read and the value the model expected.
The same two commands run without hardware with `--link model`.

## Another board

The PC program does not depend on the board. Two things change:

- The build: another `.pcf` file with the pin numbers and other nextpnr options in `build.sh` (for example
  `--hx8k --package ct256`). The wrapper `tt_fpga_top.v` has no board-specific parts apart from the iCE40 pin primitive
  for the unused `uio` pins.
- The pins on the host side: `--board pins --pins sck,cs_n,mosi,miso,busy,rst_n,clk` makes the agent use plain GPIO
  numbers of any MicroPython board (for example a Raspberry Pi Pico) and generate the clock with PWM.

## What is verified and what is not

Verified without hardware:

- the build fits the FPGA and meets timing at 12 MHz (local run, open tools);
- `t1host.py` and `t1_agent.py` drive the RTL correctly: `simtest` passes (self-test with 1108 compared values,
  12 training steps in each mode with full state comparison, and a check that a deliberately wrong model is detected);
- the dry run `--link model`.

Not verified, because it needs the board:

- the USB link to MicroPython (`MpLink`) and the calls into the Tiny Tapeout SDK (`TTBoardIO`: project selection,
  clock, reset, pin access). They are written from the SDK documentation and may need small fixes on first contact;
- the speed: bit-banging from MicroPython is estimated at a few milliseconds per frame, so the self-test should take
  seconds and 200 training steps under a minute;
- the behaviour of the real FPGA pins (the synchronisers in T1 are designed for a slow, asynchronous SPI clock).
