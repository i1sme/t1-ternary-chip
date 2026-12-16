#!/usr/bin/env python3
"""Draw the placed design with cells coloured by what they are in the RTL.

The stock KLayout render shows all metal layers at once, and the top power
straps hide everything. This picture shows only the standard cells: each
flip-flop is coloured by the RTL register it belongs to (found from the net on
its Q pin), combinational logic and buffers are grey. Fill, tap, decap and
antenna cells are not drawn.

Usage:
  python3 render_layout.py <final.def> <final.nl.v> <sky130_fd_sc_hd tt liberty> <out.png>

The DEF and the netlist come from a LibreLane run (runs/<tag>/final/def and
final/nl). The liberty file is only read for cell areas (width = area / row height).
"""
import re
import sys
from PIL import Image, ImageDraw, ImageFont

ROW_H = 2.72          # sky130_fd_sc_hd row height, micrometres
SCALE = 3.0           # pixels per micrometre
MARGIN = 20
LEGEND_H = 92

GROUPS = [  # name, colour, legend text
    ("w",    (38, 110, 200),  "weight memory W: 128 cells x 5 bits"),
    ("x",    (240, 140, 30),  "input memory X: 32 x 8 bits"),
    ("data", (40, 160, 90),   "sums Y, biases B, accumulator"),
    ("ctrl", (200, 50, 70),   "control, registers, LFSR, SPI"),
    ("comb", (150, 150, 158), "combinational logic"),
    ("buf",  (212, 212, 218), "buffers, clock tree, hold fixes"),
]
COLOUR = {g[0]: g[1] for g in GROUPS}
SKIP = ("__fill", "__decap", "__tapvpwrvgnd", "__diode", "__conb")


def cell_widths(lib):
    area, cur = {}, None
    for line in open(lib):
        m = re.match(r'\s*cell \("?(\w+)"?\)', line)
        if m:
            cur = m.group(1)
            continue
        m = re.match(r"\s*area : ([\d.]+);", line)
        if m and cur and cur not in area:
            area[cur] = float(m.group(1))
    return {c: a / ROW_H for c, a in area.items()}


def flop_groups(netlist):
    """Instance name -> group, from the net connected to the Q pin."""
    out = {}
    text = open(netlist).read()
    for m in re.finditer(r"sky130_fd_sc_hd__\w*df\w+\s+(\S+)\s*\((.*?)\);", text, re.S):
        inst, pins = m.group(1), m.group(2)
        q = re.search(r"\.Q\(\s*\\?([^\s\)]+)", pins)
        net = q.group(1) if q else ""
        if net.startswith("core.w["):
            g = "w"
        elif net.startswith("core.x["):
            g = "x"
        elif re.match(r"core\.(y|b|acc|best_y|x_q|cell_q)\b", net):
            g = "data"
        else:
            g = "ctrl"
        out[inst.lstrip("\\")] = g
    return out


def main(def_path, nl_path, lib_path, out_path):
    widths = cell_widths(lib_path)
    flops = flop_groups(nl_path)
    text = open(def_path).read()
    die = re.search(r"DIEAREA \( (\d+) (\d+) \) \( (\d+) (\d+) \)", text)
    dbu = int(re.search(r"UNITS DISTANCE MICRONS (\d+)", text).group(1))
    die_w, die_h = int(die.group(3)) / dbu, int(die.group(4)) / dbu

    W = int(die_w * SCALE) + 2 * MARGIN
    H = int(die_h * SCALE) + 2 * MARGIN + LEGEND_H
    img = Image.new("RGB", (W, H), (250, 250, 252))
    d = ImageDraw.Draw(img)
    d.rectangle([MARGIN, MARGIN, MARGIN + die_w * SCALE, MARGIN + die_h * SCALE],
                fill=(255, 255, 255), outline=(60, 60, 70), width=2)

    counts = {g[0]: 0 for g in GROUPS}
    comps = re.search(r"\nCOMPONENTS .*?\nEND COMPONENTS", text, re.S).group(0)
    for m in re.finditer(r"- (\S+) (\S+)[^;]*?(?:PLACED|FIXED) \( (-?\d+) (-?\d+) \)", comps):
        inst, cell, x, y = m.group(1).replace("\\", ""), m.group(2), int(m.group(3)) / dbu, int(m.group(4)) / dbu
        if any(s in cell for s in SKIP) or cell not in widths:
            continue
        if inst in flops:
            g = flops[inst]
        elif re.search(r"__(clk)?buf_|__clkinv|__dlygate|__clkdlybuf", cell):
            g = "buf"
        else:
            g = "comb"
        counts[g] += 1
        x0 = MARGIN + x * SCALE
        y1 = MARGIN + (die_h - y) * SCALE          # DEF origin is bottom left
        x1 = x0 + widths[cell] * SCALE - 1
        y0 = y1 - ROW_H * SCALE + 1
        d.rectangle([x0, y0, x1, y1], fill=COLOUR[g])

    try:
        font = ImageFont.load_default(size=17)
    except TypeError:
        font = ImageFont.load_default()
    y_leg = MARGIN + die_h * SCALE + 16
    col_w = (W - 2 * MARGIN) // 3
    for k, (g, colour, label) in enumerate(GROUPS):
        cx = MARGIN + (k % 3) * col_w
        cy = y_leg + (k // 3) * 32
        d.rectangle([cx, cy, cx + 22, cy + 18], fill=colour, outline=(60, 60, 70))
        d.text((cx + 32, cy - 1), f"{label} ({counts[g]} cells)", fill=(30, 30, 40), font=font)
    img.save(out_path, optimize=True)
    print(out_path, img.size, counts)


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
