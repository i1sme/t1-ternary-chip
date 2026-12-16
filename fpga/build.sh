#!/bin/bash
# Local FPGA build of T1 for the Tiny Tapeout FPGA breakout (iCE40UP5K, package SG48).
# It repeats what the GitHub workflow "fpga" does (tt-support-tools, tt_fpga.py harden) with the open tools
# from pip, so the result can be checked without GitHub:  pip install yowasp-yosys yowasp-nextpnr-ice40
# Usage: bash build.sh [target frequency in MHz, 12 by default]. Output: build/tt_um_i1sme_t1.bin and the logs.
# For another board replace the .pcf file (pin numbers) and the --up5k --package options.
#
# Локальная сборка T1 для платы FPGA от Tiny Tapeout (iCE40UP5K, корпус SG48).
# Повторяет то, что делает сборка GitHub "fpga", открытыми инструментами из pip.
# Запуск: bash build.sh [целевая частота в МГц, по умолчанию 12]. Итог: build/tt_um_i1sme_t1.bin и журналы.
# Для другой платы заменить файл .pcf (номера выводов) и ключи --up5k --package.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"; FREQ="${1:-12}"; TOP=tt_um_i1sme_t1
B="$HERE/build"; rm -rf "$B"; mkdir -p "$B"; cd "$B"
cp "$HERE"/../src/*.v "$HERE"/tt_fpga_fabricfoxv2.pcf .
sed "s/__tt_um_placeholder/$TOP/" "$HERE"/tt_fpga_top.v > _tt_fpga_top.v
yowasp-yosys -q -l 01-synth.log -DSYNTH -p "read_verilog -sv _tt_fpga_top.v $TOP.v t1_core.v t1_spi.v; synth_ice40 -top tt_fpga_top -json $TOP.json"
yowasp-nextpnr-ice40 -q -l 02-nextpnr.log --pcf-allow-unconstrained --seed 10 --freq "$FREQ" --package sg48 --up5k \
  --asc $TOP.asc --pcf tt_fpga_fabricfoxv2.pcf --json $TOP.json
yowasp-icepack $TOP.asc $TOP.bin
grep -E "ICESTORM_LC|Max frequency" 02-nextpnr.log | tail -2
ls -l $TOP.bin
