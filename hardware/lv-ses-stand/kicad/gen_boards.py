# Generates KiCad 9 boards for the low-voltage stand model.
# Run with KiCad's Python: ...\KiCad\9.0\bin\python.exe gen_boards.py

import json
import math
import re
import uuid
from pathlib import Path

import pcbnew

ROOT = Path(__file__).resolve().parent
SYM = Path(r"C:\Users\Docker\AppData\Local\Programs\KiCad\9.0\share\kicad\symbols")
FP = Path(r"C:\Users\Docker\AppData\Local\Programs\KiCad\9.0\share\kicad\footprints")

FP_R = "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal"
FP_R2 = "Resistor_THT:R_Axial_DIN0414_L11.9mm_D4.5mm_P15.24mm_Horizontal"
FP_R5 = "Resistor_THT:R_Axial_Power_L25.0mm_W9.0mm_P27.94mm"
FP_C = "Capacitor_THT:C_Rect_L13.0mm_W5.0mm_P10.00mm_FKS3_FKP3_MKS4"
FP_CP = "Capacitor_THT:CP_Radial_D18.0mm_P7.50mm"
FP_LED = "LED_THT:LED_D5.0mm"
FP_FUSE = "Fuse:Fuseholder_Clip-5x20mm_Littelfuse_111_Inline_P20.00x5.00mm_D1.05mm_Horizontal"
FP_BANANA = "Connector:Banana_Jack_1Pin"
FP_TERM = "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal"
FP_H3 = "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical"
FP_H16 = "Connector_PinHeader_2.54mm:PinHeader_1x16_P2.54mm_Vertical"
FP_DIP8 = "Package_DIP:DIP-8_W7.62mm"
FP_NANO = "Module:Arduino_Nano_WithMountingHoles"
FP_POT = "Potentiometer_THT:Potentiometer_Bourns_3296W_Vertical"
FP_HOLE = "MountingHole:MountingHole_3.2mm_M3"


def uid():
    return str(uuid.uuid4())


def extract_named(text, name):
    key = f'(symbol "{name}"'
    start = text.find(key)
    if start < 0:
        raise KeyError(name)
    depth = 0
    i = start
    while i < len(text):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
        i += 1
    raise KeyError(name)


class Lib:
    def __init__(self):
        self.cache = {}

    def raw(self, lib, name):
        key = (lib, name)
        if key not in self.cache:
            text = (SYM / f"{lib}.kicad_sym").read_text(encoding="utf-8")
            self.cache[key] = extract_named(text, name)
        return self.cache[key]

    def flat(self, lib, name):
        block = self.raw(lib, name)
        ext = re.search(r'\(extends "([^"]+)"\)', block)
        if not ext:
            return block
        parent = self.flat(lib, ext.group(1))
        parent = parent.replace(f'(symbol "{ext.group(1)}"', f'(symbol "{name}"', 1)
        parent = parent.replace(f'(symbol "{ext.group(1)}_', f'(symbol "{name}_')
        for prop in ("Value", "Datasheet", "Description"):
            child = re.search(rf'\(property "{prop}" "([^"]*)"', block)
            if child:
                parent = re.sub(
                    rf'(\(property "{prop}" ")[^"]*"',
                    rf'\1{child.group(1)}"',
                    parent,
                    count=1,
                )
        return parent

    def pins(self, lib, name, unit=1):
        block = self.flat(lib, name)
        pins = []
        for m in re.finditer(
            r'\(pin\s+(\S+)\s+\S+\s+\(at\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\)[\s\S]*?\(name\s+"([^"]*)"[\s\S]*?\(number\s+"([^"]+)"',
            block,
        ):
            pins.append(
                {
                    "type": m.group(1),
                    "x": float(m.group(2)),
                    "y": float(m.group(3)),
                    "name": m.group(5),
                    "num": m.group(6),
                }
            )
        # Unit filtering: pins live in child symbols *_<unit>_1 or *_0_1 / *_1_1.
        units = re.findall(rf'\(symbol "{re.escape(name)}_(\d+)_1"', block)
        if not units or unit == 0:
            return pins
        # Re-parse only the requested unit plus common unit 0.
        selected = []
        for unit_id in ("0", str(unit)):
            marker = f'(symbol "{name}_{unit_id}_1"'
            start = block.find(marker)
            if start < 0:
                marker = f'(symbol "{name}_{unit_id}_0"'
                start = block.find(marker)
            if start < 0:
                continue
            depth = 0
            i = start
            while i < len(block):
                if block[i] == "(":
                    depth += 1
                elif block[i] == ")":
                    depth -= 1
                    if depth == 0:
                        chunk = block[start : i + 1]
                        for m in re.finditer(
                            r'\(pin\s+(\S+)\s+\S+\s+\(at\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\)[\s\S]*?\(name\s+"([^"]*)"[\s\S]*?\(number\s+"([^"]+)"',
                            chunk,
                        ):
                            selected.append(
                                {
                                    "type": m.group(1),
                                    "x": float(m.group(2)),
                                    "y": float(m.group(3)),
                                    "name": m.group(5),
                                    "num": m.group(6),
                                }
                            )
                        break
                i += 1
        return selected or pins


LIB = Lib()


def pin_world(sx, sy, rot, px, py):
    # Schematic Y grows downward. Library Y grows upward.
    if rot == 0:
        return sx + px, sy - py
    if rot == 90:
        return sx + py, sy + px
    if rot == 180:
        return sx - px, sy + py
    if rot == 270:
        return sx - py, sy - px
    raise ValueError(rot)


def embed_symbol(lib, name):
    block = LIB.flat(lib, name)
    return block.replace(f'(symbol "{name}"', f'(symbol "{lib}:{name}"', 1)


CUSTOM_SW = {}


def custom_switch(poles, throws):
    name = f"SW_{poles}P{throws}T"
    if name in CUSTOM_SW:
        return CUSTOM_SW[name]
    pins = []
    n = 1
    graphics = []
    for p in range(poles):
        y0 = (poles - 1) * 7.62 / 2 - p * 7.62
        pins.append(
            f'''(pin passive line (at -10.16 {y0:.2f} 0) (length 2.54)
          (name "C{p+1}" (effects (font (size 1.27 1.27))))
          (number "{n}" (effects (font (size 1.27 1.27)))))'''
        )
        n += 1
        for t in range(throws):
            pins.append(
                f'''(pin passive line (at 10.16 {y0 + 5.08 - t * 2.54:.2f} 180) (length 2.54)
          (name "P{p+1}T{t+1}" (effects (font (size 1.27 1.27))))
          (number "{n}" (effects (font (size 1.27 1.27)))))'''
            )
            n += 1
        graphics.append(
            f'(rectangle (start -7.62 {y0 - 6.0:.2f}) (end 7.62 {y0 + 6.0:.2f}) (stroke (width 0.254) (type default)) (fill (type background)))'
        )
    body = f'''(symbol "Stand:{name}"
      (pin_names (offset 1.016) hide)
      (in_bom yes) (on_board yes)
      (property "Reference" "SA" (at 0 {poles * 8:.2f} 0) (effects (font (size 1.27 1.27))))
      (property "Value" "{name}" (at 0 {-poles * 8:.2f} 0) (effects (font (size 1.27 1.27))))
      (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (property "Datasheet" "~" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (symbol "{name}_0_1"
        {"".join(graphics)}
      )
      (symbol "{name}_1_1"
        {"".join(pins)}
      )
    )'''
    pin_list = []
    n = 1
    for p in range(poles):
        y0 = (poles - 1) * 7.62 / 2 - p * 7.62
        pin_list.append({"num": str(n), "name": f"C{p+1}", "x": -10.16, "y": y0, "type": "passive"})
        n += 1
        for t in range(throws):
            pin_list.append(
                {
                    "num": str(n),
                    "name": f"P{p+1}T{t+1}",
                    "x": 10.16,
                    "y": y0 + 5.08 - t * 2.54,
                    "type": "passive",
                }
            )
            n += 1
    CUSTOM_SW[name] = (body, pin_list)
    write_switch_footprint(poles, throws)
    return CUSTOM_SW[name]


def write_switch_footprint(poles, throws):
    name = f"SW_{poles}P{throws}T"
    pretty = ROOT / "lv_stand.pretty"
    pretty.mkdir(parents=True, exist_ok=True)
    pads = []
    n = 1
    pitch = 2.54
    for p in range(poles):
        y = p * 7.62
        pads.append(
            f'(pad "{n}" thru_hole circle (at 0 {y:.2f}) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask"))'
        )
        n += 1
        for t in range(throws):
            pads.append(
                f'(pad "{n}" thru_hole circle (at {(t + 1) * pitch:.2f} {y:.2f}) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask"))'
            )
            n += 1
    text = f'''(footprint "{name}"
  (version 20241229)
  (generator "pcbnew")
  (layer "F.Cu")
  (descr "Generic {poles}-pole {throws}-position switch land pattern")
  (property "Reference" "REF**" (at 0 -3 0) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))
  (property "Value" "{name}" (at 0 {poles * 7.62:.2f} 0) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))
  (attr through_hole)
  (fp_rect (start -2.2 -2.2) (end {(throws + 1) * 2.54 + 1.2:.2f} {(poles - 1) * 7.62 + 2.2:.2f}) (stroke (width 0.05) (type default)) (fill none) (layer "F.CrtYd"))
  {"".join(pads)}
)
'''
    (pretty / f"{name}.kicad_mod").write_text(text, encoding="utf-8")


class Board:
    def __init__(self, name, title, width, height):
        self.name = name
        self.title = title
        self.width = width
        self.height = height
        self.parts = []
        self.nets = {}
        self.nc = []

    def add(self, ref, lib, sym, value, footprint, x, y, pins, rot=0, unit=1):
        self.parts.append(
            {
                "ref": ref,
                "lib": lib,
                "sym": sym,
                "value": value,
                "fp": footprint,
                "x": x,
                "y": y,
                "rot": rot,
                "unit": unit,
                "pins": pins,
            }
        )
        for pin, net in pins.items():
            if net:
                self.nets.setdefault(net, []).append((ref, str(pin)))

    def no_connect(self, ref, pin):
        self.nc.append((ref, str(pin)))


def write_schematic(board):
    lib_ids = []
    embeds = []
    seen = set()
    for part in board.parts:
        key = (part["lib"], part["sym"])
        if key in seen:
            continue
        seen.add(key)
        if part["lib"] == "Stand":
            embeds.append(custom_switch(*[int(n) for n in re.findall(r"\d+", part["sym"])])[0])
        else:
            embeds.append(embed_symbol(part["lib"], part["sym"]))
        lib_ids.append(key)

    chunks = []
    labels = []
    ncs = []
    pin_pos = {}
    for i, part in enumerate(board.parts):
        if part["lib"] == "Stand":
            pins = custom_switch(*[int(n) for n in re.findall(r"\d+", part["sym"])])[1]
        else:
            pins = LIB.pins(part["lib"], part["sym"], part["unit"])
        pin_uuid = []
        for pin in pins:
            pin_uuid.append(f'(pin "{pin["num"]}" (uuid "{uid()}"))')
            wx, wy = pin_world(part["x"], part["y"], part["rot"], pin["x"], pin["y"])
            pin_pos[(part["ref"], pin["num"], part["unit"])] = (wx, wy)
            net = part["pins"].get(pin["num"]) or part["pins"].get(pin["name"])
            if net:
                labels.append(
                    f'''(global_label "{net}" (shape passive) (at {wx:.2f} {wy:.2f} {part["rot"]})
          (effects (font (size 1.27 1.27)) (justify left))
          (uuid "{uid()}"))'''
                )
        chunks.append(
            f'''(symbol (lib_id "{part["lib"]}:{part["sym"]}") (at {part["x"]:.2f} {part["y"]:.2f} {part["rot"]}) (unit {part["unit"]})
        (in_bom yes) (on_board yes) (dnp no)
        (uuid "{uid()}")
        (property "Reference" "{part["ref"]}" (at {part["x"]:.2f} {part["y"] - 5.08:.2f} 0) (effects (font (size 1.27 1.27))))
        (property "Value" "{part["value"]}" (at {part["x"]:.2f} {part["y"] + 5.08:.2f} 0) (effects (font (size 1.27 1.27))))
        (property "Footprint" "{part["fp"]}" (at {part["x"]:.2f} {part["y"]:.2f} 0) (effects (font (size 1.27 1.27)) hide))
        (property "Datasheet" "~" (at {part["x"]:.2f} {part["y"]:.2f} 0) (effects (font (size 1.27 1.27)) hide))
        {"".join(pin_uuid)}
        (instances (project "{board.name}" (path "/" (reference "{part["ref"]}") (unit {part["unit"]}))))
      )'''
        )
    for ref, pin in board.nc:
        # Place no-connect on the first matching unit pin.
        hits = [pos for (r, p, u), pos in pin_pos.items() if r == ref and p == pin]
        if hits:
            x, y = hits[0]
            ncs.append(f'(no_connect (at {x:.2f} {y:.2f}) (uuid "{uid()}"))')

    text = f'''(kicad_sch
  (version 20250114)
  (generator "eeschema")
  (generator_version "9.0")
  (uuid "{uid()}")
  (paper "A3")
  (title_block (title "{board.title}") (date "2026-12-24") (rev "1") (company "lv-ses-stand"))
  (lib_symbols
    {"".join(embeds)}
  )
  {"".join(chunks)}
  {"".join(labels)}
  {"".join(ncs)}
  (sheet_instances (path "/" (page "1")))
)
'''
    folder = ROOT / board.name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{board.name}.kicad_sch").write_text(text, encoding="utf-8")
    return pin_pos


def mm(v):
    return pcbnew.FromMM(v)


def load_fp(fp_id):
    lib, name = fp_id.split(":", 1)
    if lib == "lv_stand":
        path = ROOT / "lv_stand.pretty"
    else:
        path = FP / f"{lib}.pretty"
    fp = pcbnew.FootprintLoad(str(path), name)
    if fp is None:
        raise RuntimeError(fp_id)
    return fp


def write_pcb(board):
    pcb = pcbnew.BOARD()
    pcb.SetCopperLayerCount(2)
    net_items = {}
    for net in board.nets:
        item = pcbnew.NETINFO_ITEM(pcb, net)
        pcb.Add(item)
        net_items[net] = item

    placed = {}
    for part in board.parts:
        if part["unit"] != 1 or not part["fp"]:
            continue
        fp = load_fp(part["fp"])
        fp.SetReference(part["ref"])
        fp.SetValue(part["value"])
        fp.SetPosition(pcbnew.VECTOR2I(mm(part.get("px", 20)), mm(part.get("py", 20))))
        pcb.Add(fp)
        placed[part["ref"]] = fp
        for pad in fp.Pads():
            net = part["pins"].get(pad.GetNumber())
            if net:
                pad.SetNet(net_items[net])

    # Mounting holes.
    for i, (x, y) in enumerate(
        ((4, 4), (board.width - 4, 4), (4, board.height - 4), (board.width - 4, board.height - 4)),
        start=1,
    ):
        hole = load_fp(FP_HOLE)
        hole.SetReference(f"H{i}")
        hole.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y)))
        pcb.Add(hole)

    outline = pcbnew.PCB_SHAPE(pcb)
    outline.SetShape(pcbnew.SHAPE_T_RECT)
    outline.SetLayer(pcbnew.Edge_Cuts)
    outline.SetStart(pcbnew.VECTOR2I(0, 0))
    outline.SetEnd(pcbnew.VECTOR2I(mm(board.width), mm(board.height)))
    outline.SetWidth(mm(0.1))
    pcb.Add(outline)

    title = pcbnew.PCB_TEXT(pcb)
    title.SetText(board.title)
    title.SetLayer(pcbnew.F_SilkS)
    title.SetPosition(pcbnew.VECTOR2I(mm(8), mm(board.height - 6)))
    title.SetTextSize(pcbnew.VECTOR2I(mm(1.5), mm(1.5)))
    pcb.Add(title)

    check_pad_clearance(pcb, board)
    failed = route(pcb, board)
    folder = ROOT / board.name
    pcbnew.SaveBoard(str(folder / f"{board.name}.kicad_pcb"), pcb)
    project = {
        "meta": {"filename": f"{board.name}.kicad_pro", "version": 1},
        "sheets": [[uid(), board.name]],
        "text_variables": {},
    }
    (folder / f"{board.name}.kicad_pro").write_text(json.dumps(project, indent=2), encoding="utf-8")
    (folder / "fp-lib-table").write_text(
        '(fp_lib_table\n  (lib (name "lv_stand")(type "KiCad")(uri "${KIPRJMOD}/../lv_stand.pretty")(options "")(descr "stand"))\n)\n',
        encoding="utf-8",
    )
    return failed


def check_pad_clearance(pcb, board):
    pads = []
    for fp in pcb.GetFootprints():
        for pad in fp.Pads():
            pos = pad.GetPosition()
            size = pad.GetSize()
            pads.append(
                (
                    fp.GetReference(),
                    pad.GetNumber(),
                    pad.GetNetname(),
                    pcbnew.ToMM(pos.x),
                    pcbnew.ToMM(pos.y),
                    max(pcbnew.ToMM(size.x), pcbnew.ToMM(size.y)) / 2,
                )
            )
            x = pcbnew.ToMM(pos.x)
            y = pcbnew.ToMM(pos.y)
            if x < 1 or y < 1 or x > board.width - 1 or y > board.height - 1:
                print("pad off board", board.name, fp.GetReference(), pad.GetNumber(), round(x, 2), round(y, 2))
    for i, a in enumerate(pads):
        for b in pads[i + 1 :]:
            if a[2] and a[2] == b[2]:
                continue
            dist = math.hypot(a[3] - b[3], a[4] - b[4])
            need = a[5] + b[5] + 0.25
            if dist < need:
                print(
                    "pad clash",
                    board.name,
                    a[0],
                    a[1],
                    a[2],
                    b[0],
                    b[1],
                    b[2],
                    round(dist, 2),
                )


def route(pcb, board):
    from heapq import heappop, heappush

    grid = 1.27
    track_w = 0.6
    clearance = 0.25
    cols = int(board.width / grid) + 1
    rows = int(board.height / grid) + 1
    layers = (pcbnew.F_Cu, pcbnew.B_Cu)
    owner = [[[None for _ in range(cols)] for _ in range(rows)] for _ in range(2)]

    def cell_of(x_mm, y_mm):
        return (
            max(0, min(cols - 1, int(round(x_mm / grid)))),
            max(0, min(rows - 1, int(round(y_mm / grid)))),
        )

    def mark_disk(x_mm, y_mm, radius, net, layers=(0, 1)):
        cx, cy = cell_of(x_mm, y_mm)
        span = int(math.ceil(radius / grid)) + 1
        for y in range(max(0, cy - span), min(rows, cy + span + 1)):
            for x in range(max(0, cx - span), min(cols, cx + span + 1)):
                if math.hypot(x * grid - x_mm, y * grid - y_mm) > radius:
                    continue
                for layer in layers:
                    cur = owner[layer][y][x]
                    if cur in (None, net):
                        owner[layer][y][x] = net
                    elif cur != net:
                        owner[layer][y][x] = "#"

    pad_anchor = {}
    pads_by_net = {}
    for fp in pcb.GetFootprints():
        for pad in fp.Pads():
            pos = pad.GetPosition()
            x_mm = pcbnew.ToMM(pos.x)
            y_mm = pcbnew.ToMM(pos.y)
            size = pad.GetSize()
            radius = max(pcbnew.ToMM(size.x), pcbnew.ToMM(size.y)) / 2
            name = pad.GetNetname() or "#"
            mark_disk(x_mm, y_mm, radius + clearance + 1.05, name)
            cx, cy = cell_of(x_mm, y_mm)
            if name != "#":
                for layer in (0, 1):
                    owner[layer][cy][cx] = name
                pads_by_net.setdefault(name, []).append(pad)
                pad_anchor[id(pad)] = (cx, cy, x_mm, y_mm)
        if fp.GetReference().startswith("H"):
            pos = fp.GetPosition()
            mark_disk(pcbnew.ToMM(pos.x), pcbnew.ToMM(pos.y), 1.6 + clearance + 1.05, "#")

    margin = 1
    for layer in (0, 1):
        for y in range(rows):
            for x in range(cols):
                if x < margin or y < margin or x > cols - 1 - margin or y > rows - 1 - margin:
                    if owner[layer][y][x] is None:
                        owner[layer][y][x] = "#"

    def find_escape(fp, pad, cx, cy, net):
        box = fp.GetBoundingBox(False, False)
        mid_x = (pcbnew.ToMM(box.GetLeft()) + pcbnew.ToMM(box.GetRight())) / 2
        mid_y = (pcbnew.ToMM(box.GetTop()) + pcbnew.ToMM(box.GetBottom())) / 2
        px = pcbnew.ToMM(pad.GetPosition().x)
        py = pcbnew.ToMM(pad.GetPosition().y)
        prefer = []
        if px <= mid_x:
            prefer.append((-1, 0))
        else:
            prefer.append((1, 0))
        if py <= mid_y:
            prefer.append((0, -1))
        else:
            prefer.append((0, 1))
        prefer.extend([(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1)])
        for dx, dy in prefer:
            for dist in range(1, 16):
                x, y = cx + dx * dist, cy + dy * dist
                if not (1 <= x < cols - 1 and 1 <= y < rows - 1):
                    break
                open_cell = owner[0][y][x] in (None, net) and owner[1][y][x] in (None, net)
                if not open_cell:
                    break
                if dist >= 2 and owner[0][y][x] is None and owner[1][y][x] is None:
                    blocked = False
                    for sx in range(min(cx, x), max(cx, x) + 1):
                        for sy in range(min(cy, y), max(cy, y) + 1):
                            if owner[0][sy][sx] not in (None, net) or owner[1][sy][sx] not in (None, net):
                                blocked = True
                    if not blocked:
                        return x, y
        return cx, cy

    escape_of = {}
    for pads in pads_by_net.values():
        for pad in pads:
            name = pad.GetNetname()
            fp = pad.GetParentFootprint()
            cx, cy, x_mm, y_mm = pad_anchor[id(pad)]
            ex, ey = find_escape(fp, pad, cx, cy, name)
            escape_of[id(pad)] = (ex, ey)
            if (ex, ey) != (cx, cy):
                steps = max(abs(ex - cx), abs(ey - cy))
                for step in range(steps + 1):
                    x = cx + (ex - cx) * step // steps
                    y = cy + (ey - cy) * step // steps
                    mark_disk(x * grid, y * grid, track_w / 2 + clearance + 0.45, name)
                    for layer in (0, 1):
                        if owner[layer][y][x] in (None, name):
                            owner[layer][y][x] = name

    def free(layer, x, y, net):
        if not (0 <= x < cols and 0 <= y < rows):
            return False
        return owner[layer][y][x] in (None, net)

    def astar(start, goals, net):
        goalset = set(goals)
        openh = [(0, start)]
        came = {start: None}
        cost = {start: 0}
        seen = set()
        while openh:
            _, cur = heappop(openh)
            if cur in seen:
                continue
            seen.add(cur)
            if cur in goalset:
                path = []
                while cur is not None:
                    path.append(cur)
                    cur = came[cur]
                path.reverse()
                return path
            layer, x, y = cur
            for nl, nx, ny, step in (
                (layer, x + 1, y, 1),
                (layer, x - 1, y, 1),
                (layer, x, y + 1, 1),
                (layer, x, y - 1, 1),
                (1 - layer, x, y, 6),
            ):
                if not free(nl, nx, ny, net):
                    continue
                if nl != layer and not free(layer, x, y, net):
                    continue
                nxt = (nl, nx, ny)
                new_cost = cost[cur] + step
                if nxt not in cost or new_cost < cost[nxt]:
                    cost[nxt] = new_cost
                    came[nxt] = cur
                    heappush(openh, (new_cost + abs(goals[0][1] - nx) + abs(goals[0][2] - ny), nxt))
        return None

    def add_track(x1, y1, x2, y2, layer, netitem):
        if x1 == x2 and y1 == y2:
            return
        track = pcbnew.PCB_TRACK(pcb)
        track.SetStart(pcbnew.VECTOR2I(x1, y1))
        track.SetEnd(pcbnew.VECTOR2I(x2, y2))
        track.SetWidth(mm(track_w))
        track.SetLayer(layer)
        track.SetNet(netitem)
        pcb.Add(track)

    def add_via(x, y, netitem):
        via = pcbnew.PCB_VIA(pcb)
        via.SetPosition(pcbnew.VECTOR2I(mm(x * grid), mm(y * grid)))
        via.SetWidth(mm(0.8))
        via.SetDrill(mm(0.4))
        via.SetNet(netitem)
        pcb.Add(via)

    failed = 0
    def net_rank(name):
        refs = {pad.GetParentFootprint().GetReference() for pad in pads_by_net[name]}
        dense = 0 if refs & {"A1", "DS1", "U1", "SA1", "SA2", "SA3"} else 1
        return (dense, len(pads_by_net[name]), name)

    nets = sorted(pads_by_net, key=net_rank)
    for net in nets:
        pads = pads_by_net[net]
        if len(pads) < 2:
            continue
        netitem = pads[0].GetNet()
        connected = set()
        first = pad_anchor[id(pads[0])]
        fx, fy = escape_of[id(pads[0])]
        connected.add((0, fx, fy))
        connected.add((1, fx, fy))
        add_track(mm(first[2]), mm(first[3]), mm(fx * grid), mm(fy * grid), pcbnew.F_Cu, netitem)
        add_track(mm(first[2]), mm(first[3]), mm(fx * grid), mm(fy * grid), pcbnew.B_Cu, netitem)
        rest = pads[1:]
        while rest:
            rest.sort(key=lambda pad: min(abs(pad_anchor[id(pad)][0] - c[1]) + abs(pad_anchor[id(pad)][1] - c[2]) for c in connected))
            pad = rest.pop(0)
            cx, cy, x_mm, y_mm = pad_anchor[id(pad)]
            cx, cy = escape_of[id(pad)]
            start = (1, cx, cy)
            if not free(1, cx, cy, net):
                start = (0, cx, cy)
            path = astar(start, list(connected), net)
            if not path:
                print("route fail", board.name, net, (cx, cy))
                failed += 1
                continue
            add_track(mm(x_mm), mm(y_mm), mm(cx * grid), mm(cy * grid), pcbnew.F_Cu, netitem)
            add_track(mm(x_mm), mm(y_mm), mm(cx * grid), mm(cy * grid), pcbnew.B_Cu, netitem)
            mark_disk(cx * grid, cy * grid, track_w / 2 + clearance + 0.45, net)
            for (l1, x1, y1), (l2, x2, y2) in zip(path, path[1:]):
                if l1 != l2:
                    add_via(x1, y1, netitem)
                    mark_disk(x1 * grid, y1 * grid, 0.4 + clearance + track_w / 2, net)
                else:
                    add_track(mm(x1 * grid), mm(y1 * grid), mm(x2 * grid), mm(y2 * grid), layers[l1], netitem)
                    mark_disk(x1 * grid, y1 * grid, track_w / 2 + clearance + track_w / 2, net, (l1,))
                    mark_disk(x2 * grid, y2 * grid, track_w / 2 + clearance + track_w / 2, net, (l1,))
                connected.add((l1, x1, y1))
                connected.add((l2, x2, y2))
            connected.add((0, cx, cy))
            connected.add((1, cx, cy))
    return failed


def place(board, ref, px, py):
    for part in board.parts:
        if part["ref"] == ref:
            part["px"] = px
            part["py"] = py


def banana(board, ref, net, x, y, px, py):
    board.add(ref, "Connector_Generic", "Conn_01x01", net, FP_BANANA, x, y, {"1": net})
    place(board, ref, px, py)


def term(board, ref, value, a, b, x, y, px, py):
    board.add(ref, "Connector_Generic", "Conn_01x02", value, FP_TERM, x, y, {"1": a, "2": b})
    place(board, ref, px, py)


def resistor(board, ref, value, fp, a, b, x, y, px, py):
    board.add(ref, "Device", "R", value, fp, x, y, {"1": a, "2": b})
    place(board, ref, px, py)


def capacitor(board, ref, value, fp, a, b, x, y, px, py):
    board.add(ref, "Device", "C", value, fp, x, y, {"1": a, "2": b})
    place(board, ref, px, py)


def build_source():
    b = Board("source_in", "Ввод трёхфазной сети 20,78 В", 180, 120)
    for i, ph in enumerate("ABC"):
        y = 22 + i * 22
        banana(b, f"J{i+1}", f"IN_{ph}", 30, 30 + i * 15, 18, y)
        b.add(f"F{i+1}", "Device", "Fuse", "0.5A T", FP_FUSE, 70, 30 + i * 15, {"1": f"IN_{ph}", "2": f"BUS_{ph}"})
        place(b, f"F{i+1}", 42, y)
        banana(b, f"J{i+4}", f"BUS_{ph}", 110, 30 + i * 15, 88, y)
        banana(b, f"J{i+7}", f"BUS_{ph}", 150, 30 + i * 15, 118, y)
    banana(b, "JN1", "N", 30, 90, 18, 92)
    banana(b, "JN2", "N", 110, 90, 88, 92)
    banana(b, "JN3", "N", 150, 90, 118, 92)
    pairs = (("A", "B", "D1", "R1"), ("B", "C", "D2", "R2"), ("C", "A", "D3", "R3"))
    for i, (p, q, d, r) in enumerate(pairs):
        resistor(b, r, "9.1k", FP_R, f"BUS_{p}", f"LED_{p}{q}", 40, 110 + i * 12, 40 + i * 42, 108)
        b.add(d, "Device", "LED", "LED", FP_LED, 70, 110 + i * 12, {"2": f"LED_{p}{q}", "1": f"BUS_{q}"})
        place(b, d, 56 + i * 42, 108)
    return b


def build_line():
    b = Board("line", "Модель линии 33/66/100 %", 300, 220)
    phases = "ABC"
    for i, ph in enumerate(phases):
        banana(b, f"JIN{ph}", f"IN_{ph}", 25, 30 + i * 12, 18, 22 + i * 22)
        banana(b, f"JOUT{ph}", f"OUT_{ph}", 280, 30 + i * 12, 278, 22 + i * 22)
    # Phase A current breaks at start and end. The break is closed by the ammeter or a jumper.
    banana(b, "JIA1", "IN_A", 25, 80, 18, 92)
    banana(b, "JIA2", "A0", 45, 80, 18, 114)
    banana(b, "JOA1", "SEL_A", 250, 80, 248, 92)
    banana(b, "JOA2", "OUT_A", 270, 80, 278, 92)
    banana(b, "JU1A", "A0", 25, 100, 18, 140)
    banana(b, "JU1B", "IN_B", 45, 100, 18, 162)
    banana(b, "JU2A", "OUT_A", 250, 100, 248, 140)
    banana(b, "JU2B", "OUT_B", 270, 100, 278, 140)

    for pi, ph in enumerate(phases):
        prev = "A0" if ph == "A" else f"IN_{ph}"
        row = 24 + pi * 52
        for sec in range(1, 4):
            term(
                b,
                f"XL{ph}{sec}",
                f"159ZG {ph}{sec}",
                prev,
                f"{ph}{sec}L",
                70,
                30 + pi * 40 + sec * 8,
                48 + (sec - 1) * 46,
                row,
            )
            resistor(
                b,
                f"R{ph}{sec}",
                "2.2",
                FP_R2,
                f"{ph}{sec}L",
                f"{ph}{sec}",
                110,
                30 + pi * 40 + sec * 8,
                66 + (sec - 1) * 46,
                row,
            )
            prev = f"{ph}{sec}"

    pins = {}
    n = 1
    for ph in phases:
        pins[str(n)] = "SEL_A" if ph == "A" else f"OUT_{ph}"
        n += 1
        for sec in range(1, 4):
            pins[str(n)] = f"{ph}{sec}"
            n += 1
    custom_switch(3, 3)
    b.add("SA1", "Stand", "SW_3P3T", "SA1 33/66/100", "lv_stand:SW_3P3T", 180, 50, pins)
    place(b, "SA1", 196, 24)

    def shunt(prefix, sw, ysch, px, node_a, node_b, node_c):
        nodes = {"A": node_a, "B": node_b, "C": node_c}
        pins = {}
        n = 1
        caps = (("A", "B"), ("B", "C"), ("C", "A"))
        for p, q in caps:
            pins[str(n)] = nodes[p]
            n += 1
            pins[str(n)] = f"{prefix}_{p}{q}"
            n += 1
            pins[str(n)] = f"{prefix}_OFF{p}"
            n += 1
        custom_switch(3, 2)
        b.add(sw, "Stand", "SW_3P2T", sw, "lv_stand:SW_3P2T", 180, ysch, pins)
        place(b, sw, px, 176)
        for i, (p, q) in enumerate(caps):
            capacitor(
                b,
                f"C{prefix}{i+1}",
                "1.5uF",
                FP_C,
                f"{prefix}_{p}{q}",
                nodes[q],
                220,
                ysch + i * 10,
                px + 16,
                176 + i * 12,
            )

    shunt("S2", "SA2", 120, 196, "A0", "IN_B", "IN_C")
    shunt("S3", "SA3", 160, 236, "OUT_A", "OUT_B", "OUT_C")
    return b


def build_load_r():
    b = Board("load_r", "Активная нагрузка, звезда без нуля", 250, 150)
    values = (("1", "68", FP_R5), ("2", "82", FP_R5), ("3", "100", FP_R5), ("4", "150", FP_R2), ("5", "220", FP_R2))
    for i, ph in enumerate("ABC"):
        banana(b, f"J{ph}", f"IN_{ph}", 25, 30 + i * 14, 18, 22 + i * 22)
    pins = {}
    n = 1
    for pi, ph in enumerate("ABC"):
        pins[str(n)] = f"IN_{ph}"
        n += 1
        for pos, value, fp in values:
            pins[str(n)] = f"{ph}{pos}"
            n += 1
            resistor(
                b,
                f"R{ph}{pos}",
                value,
                fp,
                f"{ph}{pos}",
                "STAR",
                80,
                25 + pi * 40 + int(pos) * 6,
                48 + (int(pos) - 1) * 38,
                22 + pi * 32,
            )
    custom_switch(3, 5)
    b.add("SA1", "Stand", "SW_3P5T", "SA1", "lv_stand:SW_3P5T", 50, 50, pins)
    place(b, "SA1", 18, 108)
    return b


def build_load_l():
    b = Board("load_l", "Индуктивная нагрузка, звезда без нуля", 220, 180)
    values = (("1", "150"), ("2", "82"), ("3", "47"), ("4", "22"))
    for i, ph in enumerate("ABC"):
        banana(b, f"J{ph}", f"IN_{ph}", 25, 30 + i * 14, 18, 22 + i * 24)
        term(b, f"XL{ph}", f"159ZB {ph}", f"IN_{ph}", f"L_{ph}", 60, 30 + i * 14, 42, 22 + i * 24)
    pins = {}
    n = 1
    for pi, ph in enumerate("ABC"):
        pins[str(n)] = f"L_{ph}"
        n += 1
        for pos, value in values:
            pins[str(n)] = f"{ph}R{pos}"
            n += 1
            resistor(
                b,
                f"R{ph}{pos}",
                value,
                FP_R2,
                f"{ph}R{pos}",
                "STAR",
                100,
                20 + pi * 30 + int(pos) * 6,
                64 + (int(pos) - 1) * 32,
                22 + pi * 28,
            )
        pins[str(n)] = "STAR"
        n += 1
    custom_switch(3, 5)
    b.add("SA1", "Stand", "SW_3P5T", "SA1", "lv_stand:SW_3P5T", 160, 50, pins)
    place(b, "SA1", 170, 132)
    return b


def build_load_c():
    b = Board("load_c", "Ёмкостная нагрузка, звезда без нуля", 220, 160)
    values = (("1", "4.7uF"), ("2", "6.8uF"), ("3", "10uF"), ("4", "15uF"), ("5", "22uF"))
    for i, ph in enumerate("ABC"):
        banana(b, f"J{ph}", f"IN_{ph}", 25, 30 + i * 14, 18, 22 + i * 24)
        resistor(b, f"RD{ph}", "10k", FP_R, f"IN_{ph}", "STAR", 50, 80 + i * 10, 42, 22 + i * 24)
    pins = {}
    n = 1
    for pi, ph in enumerate("ABC"):
        pins[str(n)] = f"IN_{ph}"
        n += 1
        for pos, value in values:
            pins[str(n)] = f"{ph}C{pos}"
            n += 1
            capacitor(
                b,
                f"C{ph}{pos}",
                value,
                FP_C,
                f"{ph}C{pos}",
                "STAR",
                90,
                20 + pi * 30 + int(pos) * 6,
                64 + (int(pos) - 1) * 26,
                22 + pi * 28,
            )
    custom_switch(3, 5)
    b.add("SA1", "Stand", "SW_3P5T", "SA1", "lv_stand:SW_3P5T", 160, 50, pins)
    place(b, "SA1", 18, 112)
    return b


def build_comp():
    b = Board("comp_series", "Продольная компенсация 330 мкФ", 190, 120)
    pins = {}
    n = 1
    for i, ph in enumerate("ABC"):
        y = 24 + i * 30
        banana(b, f"JIN{ph}", f"IN_{ph}", 25, 30 + i * 14, 18, y)
        banana(b, f"JOUT{ph}", f"OUT_{ph}", 120, 30 + i * 14, 168, y)
        capacitor(b, f"C{ph}", "330uF", FP_CP, f"IN_{ph}", f"CAP_{ph}", 70, 30 + i * 14, 52, y)
        pins[str(n)] = f"OUT_{ph}"
        n += 1
        pins[str(n)] = f"CAP_{ph}"
        n += 1
        pins[str(n)] = f"IN_{ph}"
        n += 1
    custom_switch(3, 2)
    b.add("SA1", "Stand", "SW_3P2T", "Компенсация", "lv_stand:SW_3P2T", 160, 40, pins)
    place(b, "SA1", 100, 24)
    return b


def build_meter():
    b = Board("meter", "Гнёзда тока фазы A и напряжения Uab", 110, 80)
    banana(b, "J1", "IA_IN", 25, 30, 22, 24)
    banana(b, "J2", "IA_OUT", 55, 30, 52, 24)
    banana(b, "J3", "UA", 25, 55, 22, 54)
    banana(b, "J4", "UB", 55, 55, 52, 54)
    # Current path is closed by the ammeter between J1 and J2.
    return b


def nano_pins():
    pins = LIB.pins("MCU_Module", "Arduino_Nano_v3.x", 1)
    return {p["name"]: p["num"] for p in pins}


def build_measure():
    b = Board("measure", "Измеритель тока, напряжения, мощности и угла", 230, 170)
    names = nano_pins()
    banana(b, "JN", "GND", 25, 20, 18, 22)
    banana(b, "JA", "IN_A", 25, 35, 18, 44)
    banana(b, "JB", "IN_B", 25, 50, 18, 66)
    banana(b, "JAN", "IA_RET", 25, 65, 18, 88)
    banana(b, "J5V", "+5V", 25, 80, 18, 114)
    banana(b, "JGND", "GND", 45, 80, 18, 140)
    # Shunt in the phase A break. GND is the star neutral.
    resistor(b, "RS", "0.10", FP_R2, "IN_A", "IA_RET", 40, 40, 42, 44)
    resistor(b, "RHA", "100k", FP_R, "IN_A", "DIVA", 70, 40, 42, 62)
    resistor(b, "RLA", "3.6k", FP_R, "DIVA", "GND", 95, 40, 62, 62)
    resistor(b, "RHB", "100k", FP_R, "IN_B", "DIVB", 70, 55, 42, 78)
    resistor(b, "RLB", "3.6k", FP_R, "DIVB", "GND", 95, 55, 62, 78)
    capacitor(b, "CCA", "10uF", FP_C, "DIVA", "VADCA", 120, 40, 84, 62)
    capacitor(b, "CCB", "10uF", FP_C, "DIVB", "VADCB", 120, 55, 84, 78)
    resistor(b, "RBA", "10k", FP_R, "VADCA", "VBIAS", 145, 40, 108, 62)
    resistor(b, "RBB", "10k", FP_R, "VADCB", "VBIAS", 145, 55, 108, 78)
    resistor(b, "RB1", "10k", FP_R, "+5V", "VBIAS", 70, 75, 42, 96)
    resistor(b, "RB2", "10k", FP_R, "VBIAS", "GND", 95, 75, 62, 96)
    capacitor(b, "CB", "10uF", FP_C, "VBIAS", "GND", 120, 75, 84, 96)
    # Differential current amplifier, gain 20, biased at 2.5 V.
    b.add("U1", "Amplifier_Operational", "LM358", "LM358", FP_DIP8, 80, 110, {"3": "AMP_P", "2": "AMP_N", "1": "IADC"}, unit=1)
    b.add("U1", "Amplifier_Operational", "LM358", "LM358", FP_DIP8, 120, 110, {"5": "GND", "6": "GND", "7": "NC7"}, unit=2)
    b.add("U1", "Amplifier_Operational", "LM358", "LM358", FP_DIP8, 100, 130, {"8": "+5V", "4": "GND"}, unit=3)
    place(b, "U1", 108, 108)
    b.no_connect("U1", "7")
    resistor(b, "RINP", "1k", FP_R, "IN_A", "AMP_P", 70, 120, 42, 118)
    resistor(b, "RINN", "1k", FP_R, "IA_RET", "AMP_N", 95, 120, 62, 118)
    resistor(b, "RFB", "20k", FP_R, "IADC", "AMP_N", 120, 120, 84, 118)
    resistor(b, "RGB", "20k", FP_R, "AMP_P", "VBIAS", 145, 120, 42, 134)

    nano = {
        names["+5V"]: "+5V",
        names["GND"]: "GND",
        names["A0"]: "VADCA",
        names["A1"]: "VADCB",
        names["A2"]: "IADC",
        names["D2"]: "LCD_RS",
        names["D3"]: "LCD_E",
        names["D4"]: "LCD_D4",
        names["D5"]: "LCD_D5",
        names["D6"]: "LCD_D6",
        names["D7"]: "LCD_D7",
    }
    b.add("A1", "MCU_Module", "Arduino_Nano_v3.x", "Arduino_Nano_v3.x", FP_NANO, 200, 80, nano)
    place(b, "A1", 150, 28)
    for pin in LIB.pins("MCU_Module", "Arduino_Nano_v3.x", 1):
        if pin["num"] not in nano:
            b.no_connect("A1", pin["num"])

    lcd = {
        "1": "GND",
        "2": "+5V",
        "3": "V0",
        "4": "LCD_RS",
        "5": "GND",
        "6": "LCD_E",
        "11": "LCD_D4",
        "12": "LCD_D5",
        "13": "LCD_D6",
        "14": "LCD_D7",
        "15": "+5V",
        "16": "GND",
    }
    b.add("DS1", "Connector_Generic", "Conn_01x16", "LCD1602", FP_H16, 250, 70, lcd)
    place(b, "DS1", 200, 108)
    for pin in range(7, 11):
        b.no_connect("DS1", str(pin))
    b.add("RV0", "Device", "R_Potentiometer", "10k", FP_POT, 280, 40, {"1": "+5V", "2": "V0", "3": "GND"})
    place(b, "RV0", 140, 140)
    b.add("FLG1", "power", "+5V", "+5V", "", 25, 100, {"1": "+5V"})
    b.add("FLG2", "power", "PWR_FLAG", "PWR_FLAG", "", 45, 100, {"1": "GND"})
    return b


def main():
    builders = (
        build_source,
        build_line,
        build_load_r,
        build_load_l,
        build_load_c,
        build_comp,
        build_meter,
        build_measure,
    )
    index = []
    failed = 0
    for builder in builders:
        board = builder()
        write_schematic(board)
        failed += write_pcb(board) or 0
        index.append(board.name)
        print("wrote", board.name, "parts", len({p["ref"] for p in board.parts}))
    (ROOT / "boards.txt").write_text("\n".join(index) + "\n", encoding="utf-8")
    if failed:
        raise SystemExit(f"route failures: {failed}")


if __name__ == "__main__":
    main()
