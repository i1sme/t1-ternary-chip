#!/usr/bin/env python3
"""Draw the placed design with cells coloured by what they are in the RTL.

The stock KLayout render shows all metal layers at once, and the top power
straps hide everything. This picture shows only the standard cells: each
flip-flop is coloured by the RTL register it belongs to (found from the net on
its Q pin), combinational logic and buffers are grey, and cells without logic
(filler, decoupling, taps, antenna diodes) are very light. Each register group
is outlined: the outline is the convex hull of the 85% of its flip-flops that
lie closest to the group's centre.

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
LEGEND_H = 124

GROUPS = [  # name, colour, legend text
    ("w",    (38, 110, 200),  "weight memory W: 128 cells x 5 bits"),
    ("x",    (240, 140, 30),  "input memory X: 32 x 8 bits"),
    ("data", (40, 160, 90),   "sums Y, biases B, accumulator"),
    ("ctrl", (200, 50, 70),   "control, registers, LFSR, SPI"),
    ("comb", (176, 178, 186), "combinational logic"),
    ("buf",  (214, 216, 222), "buffers, clock tree, hold fixes"),
    ("fill", (238, 239, 243), "filler, decoupling and tap cells (no logic)"),
]
REGION_LABEL = {"w": "Weight memory W", "x": "Input memory X", "data": "Sums and adder", "ctrl": "Control and SPI"}
COLOUR = {g[0]: g[1] for g in GROUPS}
FILL = ("__fill", "__decap", "__tapvpwrvgnd", "__diode", "__conb")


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


def convex_hull(pts):
    pts = sorted(set(pts))
    def half(seq):
        h = []
        for p in seq:
            while len(h) >= 2 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(p)
        return h[:-1]
    return half(pts) + half(reversed(pts))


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
    points = {g: [] for g in REGION_LABEL}
    comps = re.search(r"\nCOMPONENTS .*?\nEND COMPONENTS", text, re.S).group(0)
    for m in re.finditer(r"- (\S+) (\S+)[^;]*?(?:PLACED|FIXED) \( (-?\d+) (-?\d+) \)", comps):
        inst, cell, x, y = m.group(1).replace("\\", ""), m.group(2), int(m.group(3)) / dbu, int(m.group(4)) / dbu
        if cell not in widths:
            continue
        if any(s in cell for s in FILL):
            g = "fill"
        elif inst in flops:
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
        if g in REGION_LABEL:
            points[g].append(((x0 + x1) / 2, (y0 + y1) / 2))

    try:
        font = ImageFont.load_default(size=17)
        big = ImageFont.load_default(size=30)
    except TypeError:
        font = big = ImageFont.load_default()
    for g, pts in points.items():
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        near = sorted(pts, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)[: max(3, int(len(pts) * 0.85))]
        hull = convex_hull(near)
        dark = tuple(int(c * 0.6) for c in COLOUR[g])
        d.line(hull + [hull[0]], fill=dark, width=4, joint="curve")
        hx = sum(p[0] for p in hull) / len(hull)
        hy = sum(p[1] for p in hull) / len(hull)
        box = d.textbbox((hx, hy), REGION_LABEL[g], font=big, anchor="mm")
        d.rectangle([box[0] - 10, box[1] - 7, box[2] + 10, box[3] + 7], fill=(255, 255, 255), outline=dark, width=3)
        d.text((hx, hy), REGION_LABEL[g], fill=dark, font=big, anchor="mm")
    y_leg = MARGIN + die_h * SCALE + 16
    col_w = (W - 2 * MARGIN) // 3  # three legend columns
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
