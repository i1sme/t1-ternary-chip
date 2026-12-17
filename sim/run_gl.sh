#!/bin/bash
set -o pipefail
# Usage: bash run_gl.sh [gate-level netlist file]. script.hex and script_len.vh must be next to it (python3 gen_script.py).
# inside the iic-osic-tools image: simulation of the final gate-level netlist on the PDK cell models
# Запуск: bash run_gl.sh [файл со схемой из вентилей]. Рядом нужны script.hex и script_len.vh (python3 gen_script.py).
# внутри образа iic-osic-tools: симуляция итогового списка вентилей на моделях ячеек из PDK
V=/foss/pdks/sky130A/libs.ref/sky130_fd_sc_hd/verilog
verilator --binary --timing -Wno-fatal -DFUNCTIONAL -DUNIT_DELAY=#1 --top tb_t1 -j 2 \
  tb_t1.v ${1:-gate_level_netlist.v} $V/primitives.v $V/sky130_fd_sc_hd.v -o simgl > build.log 2>&1 || { tail -20 build.log; exit 1; }
./obj_dir/simgl | tail -5
