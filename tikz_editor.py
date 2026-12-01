"""A4 diagram editor. Run with: py tikz_editor_1.13.py"""
from functools import lru_cache
import colorsys
import copy
import json
import os
from tempfile import NamedTemporaryFile
import math
import re
from contextlib import closing
import time
import sqlite3
from fractions import Fraction
import tkinter as tk
from tkinter import font as tkfont
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk
from uuid import uuid4


PAGE = (210, 297)  # All model coordinates are in millimetres, measured from top left.
INK = "#23324a"
BLUE = "#1669a7"
FONT = {"Sans": ("Arial", r"\sffamily"), "Serif": ("Times New Roman", r"\rmfamily"),
        "Mono": ("Courier New", r"\ttfamily")}
FONT.update({
    "Times": ("Times New Roman", r"\fontfamily{ptm}\selectfont"),
    "Palatino": ("Palatino Linotype", r"\fontfamily{ppl}\selectfont"),
    "Bookman": ("Bookman Old Style", r"\fontfamily{pbk}\selectfont"),
    "Century Schoolbook": ("Century Schoolbook", r"\fontfamily{pnc}\selectfont"),
    "Helvetica": ("Arial", r"\fontfamily{phv}\selectfont"),
    "Courier": ("Courier New", r"\fontfamily{pcr}\selectfont"),
})

# Keyboard bindings in Tk notation, grouped by where they apply.
KEYS = {
    "Open": ("Window", "Control-o"), "Save": ("Window", "Control-s"),
    "Undo": ("Window", "Control-z"), "Redo": ("Window", "Control-y"),
    "Copy": ("Canvas", "Control-c"), "Paste": ("Canvas", "Control-v"),
    "Select all elements": ("Canvas", "Control-a"), "Delete selection": ("Canvas", "Delete"), "Dismiss suggestions": ("Canvas", "Escape"),
    "Next property": ("Properties", "Tab"), "Previous property": ("Properties", "Shift-Tab"),
    "Apply properties": ("Properties", "Return"), "Finish label": ("Label", "Escape"),
    "Delete previous word": ("Label", "Control-BackSpace"), "Delete next word": ("Label", "Control-Delete"),
    "Select / toggle selection": ("Hold", "Control"), "Bypass snap / resize proportionally": ("Hold", "Shift"),
    "Pan with left drag": ("Hold", "Alt"), "Zoom with wheel": ("Wheel", "Control"),
}
MODS = {"Control": 4, "Shift": 1, "Alt": 0x20008}
NUDGES = {}
for direction_name, vector in (("Left", (-1,0)), ("Right",(1,0)), ("Up",(0,-1)), ("Down",(0,1))):
    for step in (1, 5):
        action = f"Nudge {direction_name.lower()} {step} mm"
        KEYS[action] = ("Canvas", ("Shift-" if step == 5 else "") + direction_name)
        NUDGES[action] = tuple(step * component for component in vector)
TOOLS = {"Select tool": "select", "Node tool": "node", "Arrow tool": "arrow"}
for number, action in enumerate(TOOLS, 1):
    KEYS[action] = ("Canvas", str(number))
DEFAULT_KEYS = {name: binding for name, (_, binding) in KEYS.items()}

def display_key(key):
    return key.replace("Return", "Enter").replace("Control", "Ctrl").replace("-", "+")

def valid_keymap(mapping):
    if mapping.keys() != KEYS.keys():
        return False
    for name, binding in mapping.items():
        scope = KEYS[name][0]
        if not isinstance(binding, str):
            return False
        if scope in ("Hold", "Wheel"):
            if binding not in MODS:
                return False
        elif not re.fullmatch(r"(?:(?:Control|Alt|Shift)-)*[A-Za-z0-9_]+", binding):
            return False
        for other, other_binding in mapping.items():
            other_scope = KEYS[other][0]
            if name == other or binding != other_binding:
                continue
            if scope == other_scope or ({scope, other_scope} <= {"Window", "Properties", "Label", "Canvas"}
                    and ("Window" in (scope, other_scope) or {scope, other_scope} == {"Properties","Label"})):
                return False
    return True

NODE = dict(kind="node", shape="Rectangle", w=36., h=18., fill="#e1eff6", horizontal="Centre", vertical="Middle")
ARROW = dict(kind="arrow", bend=0., align="Horizontal", route="Direct")
COMMON = dict(line=INK, thick=0.5, label="", font="Sans", size=11., colour=INK, syntax="Plain text")
DEFAULTS = {"node": NODE | COMMON, "arrow": ARROW | COMMON}


def direction(port):
    # Quarter turns clockwise from north. The original four port IDs keep their meaning.
    angle = port * math.pi / 2
    return round(math.sin(angle), 14), round(-math.cos(angle), 14)


@lru_cache(maxsize=128)
def ellipse_edge_ports(width,height,count):
    # Invert arc length along a quarter ellipse, including non-circular nodes.
    samples=256
    pts=[(width*math.sin(i*math.pi/(2*samples)),height*math.cos(i*math.pi/(2*samples)))
         for i in range(samples+1)]
    lengths=[0.]
    for a,b in zip(pts,pts[1:]):
        lengths.append(lengths[-1]+math.dist(a,b))
    result=[]
    i=1
    for j in range(1,count+1):
        target=lengths[-1]*j/(count+1)
        while lengths[i]<target:
            i+=1
        fraction=(target-lengths[i-1])/(lengths[i]-lengths[i-1])
        result.append((i-1+fraction)/samples)
    return result


def available_ports(n,count,corners,edges):
    if n["shape"] == "Circle":
        inner=ellipse_edge_ports(n["w"],n["h"],count) if edges else []
        ports=[]
        for i in range(4):
            if corners:
                ports.append(i)
            ports.extend(i+t for t in (inner if i%2==0 else [1-v for v in reversed(inner)]))
        return ports
    vertices = outline(n)
    result = []
    for a,b in zip(vertices,vertices[1:]+vertices[:1]):
        points = [a] if corners else []
        if edges:
            points.extend(mix(a,b,j/(count+1)) for j in range(1,count+1))
        for x,y in points:
            result.append((math.atan2((x-n["x"])/n["w"],(n["y"]-y)/n["h"])*2/math.pi)%4)
    return result


def ports(n, count=4):
    return [anchor(n, 4*i/count) for i in range(count)]


def point(end, scene):
    if "node" not in end:
        return tuple(end["xy"])
    return anchor(scene[end["node"]], end["port"], end.get("spread", 0))


def anchor(n, port, spread=0):
    # Intersect a ray with the actual node boundary, in normalised coordinates.
    dx, dy = direction(port)
    dx, dy = dx-dy*spread, dy+dx*spread
    scale = {"Circle": math.hypot(dx,dy), "Diamond": abs(dx)+abs(dy),
             "Triangle": max(dy,2*abs(dx)-dy), "Rectangle": max(abs(dx),abs(dy))}[n["shape"]]
    return n["x"] + n["w"]*dx/(2*scale), n["y"] + n["h"]*dy/(2*scale)


def mix(a, b, t):
    return tuple(x + t*(y-x) for x, y in zip(a, b))


def geometry(edge, scene):
    a, b = (point(edge[k], scene) for k in ("start", "end"))
    dx, dy = b[0]-a[0], b[1]-a[1]
    length = math.hypot(dx, dy) or 1
    m = mix(a, b, .5)
    control = (m[0]-dy/length*edge["bend"], m[1]+dx/length*edge["bend"])
    return a, control, b


def label_angle(e, a, b):
    if e["align"] == "Vertical":
        return 90
    if e["align"] == "Along arrow":
        angle = math.degrees(math.atan2(a[1]-b[1], b[0]-a[0]))
        return (angle+90) % 180 - 90
    return 0


def outline(n):
    x, y, w, h = (n[k] for k in ("x", "y", "w", "h"))
    l, r, t, b = x-w/2, x+w/2, y-h/2, y+h/2
    if n["shape"] == "Triangle":
        return [(x, t), (r, b), (l, b)]
    if n["shape"] == "Diamond":
        return ports(n)
    return [(l, t), (r, t), (r, b), (l, b)]


def node_label(n):
    # A padded text box inside each outline. The triangle's centre is its centroid.
    x, y, w, h = (n[k] for k in ("x","y","w","h"))
    if n["shape"] == "Triangle":
        y += h/6
        w, h = .45*w, .36*h
    elif n["shape"] in ("Diamond","Circle"):
        factor = .48 if n["shape"] == "Diamond" else .68
        w, h = factor*w, factor*h
    else:
        w, h = .88*w, .80*h
    hx = {"Left":-1,"Centre":0,"Right":1}[n.get("horizontal","Centre")]
    vy = {"Top":-1,"Middle":0,"Bottom":1}[n.get("vertical","Middle")]
    anchor = {-1:"n",0:"",1:"s"}[vy] + {-1:"w",0:"",1:"e"}[hx]
    return (x+hx*w/2,y+vy*h/2), anchor or "center"


def route_points(e, scene):
    a, c, b = geometry(e,scene)
    route = e.get("route","Direct")
    if route == "Self-loop":
        side = e.get("loop_side",0)
        dx, dy = direction(side)
        length = e.get("loop_depth", max(10, math.dist(a,b)*.9)) + abs(e["bend"])
        def control(p, sign):
            return (p[0]+length*(dx-sign*.6*dy),p[1]+length*(dy+sign*.6*dx))
        return True, [a,control(a,-1),control(b,1),b]
    if route == "Custom":
        return False, [a, *e.get("elbows", []), b]
    if route.startswith("Elbow"):
        if route == "Elbow H-V":
            corner = (b[0],a[1])
        else:
            corner = (a[0],b[1])
        return False, [a,b] if corner in (a,b) else [a,corner,b]
    if e["bend"]:
        return True, [a,mix(a,c,2/3),mix(b,c,2/3),b]
    return False,[a,b]


def bezier(points,t):
    while len(points)>1:
        points = [mix(a,b,t) for a,b in zip(points,points[1:])]
    return points[0]


def path_label(curved,pts,t=.5):
    if curved:
        return bezier(pts,t),bezier(pts,max(0,t-.01)),bezier(pts,min(1,t+.01))
    remain = sum(math.dist(a,b) for a,b in zip(pts,pts[1:]))*t
    for a,b in zip(pts,pts[1:]):
        length = math.dist(a,b)
        if length and remain <= length:
            return mix(a,b,remain/length),a,b
        remain -= length
    return pts[-1],pts[0],pts[-1]


def arrow_label(edge, curved, pts):
    pos,a,b = path_label(curved,pts,edge.get("label_t",.5))
    dx,dy = edge.get("label_offset",(0,0))
    return (pos[0]+dx,pos[1]+dy),a,b


def project_segment(p,a,b):
    dx,dy = b[0]-a[0], b[1]-a[1]
    t = ((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy or 1)
    t = max(0,min(1,t))
    return math.dist(p,mix(a,b,t)),t


def nearest_path(p,curved,pts):
    samples = [bezier(pts,i/100) for i in range(101)] if curved else pts
    segments = list(zip(samples,samples[1:]))
    _, index, local = min((dist,i,t) for i,(a,b) in enumerate(segments)
                          for dist,t in [project_segment(p,a,b)])
    lengths = [math.dist(a,b) for a,b in segments]
    t = (index+local)/100 if curved else (sum(lengths[:index])+local*lengths[index])/(sum(lengths) or 1)
    return t,index


def make_loop(edge, end):
    side = end["port"]
    edge.update(route="Self-loop",loop_side=side)
    for key,spread in (("start",-.5),("end",.5)):
        edge[key] = {"node":end["node"],"port":side,"spread":spread}


@lru_cache(maxsize=128)
def math_image(label, pixels, colour, angle, family):
    from matplotlib.mathtext import MathTextParser
    from matplotlib.font_manager import FontProperties
    from PIL import Image
    import numpy as np
    prop = FontProperties(size=pixels, family=FONT[family][0])
    raster = MathTextParser("agg").parse(label,dpi=72,prop=prop)
    alpha = Image.fromarray(np.asarray(raster.image))
    ink = Image.new("RGBA",alpha.size,colour)
    ink.putalpha(alpha)
    pad = max(3,math.ceil(pixels*.35))
    result = Image.new("RGBA",(alpha.width+4,alpha.height+2*pad))
    result.paste(ink,(2,pad))
    return result.rotate(angle,resample=Image.Resampling.BICUBIC,expand=True)


def math_source(e):
    s = e["label"]
    return s if "$" in s else "$" + s + "$"


def plain_text(s):
    return s.replace(r"\n", "\n")


def tex_text(s):
    escape = {c: "\\" + c for c in "#$%&_{}"}
    escape.update({"\\": r"\textbackslash{}", "^": r"\textasciicircum{}",
                   "~": r"\textasciitilde{}"})
    return "".join(escape.get(c, c) for c in s)


def tikz(scene, page=PAGE):
    def coord(p):
        return f"({p[0]:.4f},{page[1]-p[1]:.4f})"

    def colour(s):
        return "c" + s[1:].upper()

    rows = [r"% Requires \usepackage{tikz}", r"\begin{tikzpicture}[x=1mm,y=1mm,>=stealth]"]
    colours = sorted({e[k] for e in scene.values() for k in ("line", "fill", "colour") if k in e})
    for s in colours:
        rows.append(r"\definecolor{" + colour(s) + "}{HTML}{" + s[1:].upper() + "}")
    for e in sorted(scene.values(), key=lambda e: e["kind"] == "node"):
        opts = f"draw={colour(e['line'])},line width={e['thick']:g}mm"
        angle = 0
        anchor = "center"
        if e["kind"] == "node":
            pos = (e["x"], e["y"])
            if e["shape"] == "Circle":
                path = coord(pos) + f" ellipse [x radius={e['w']/2:g}mm,y radius={e['h']/2:g}mm]"
            else:
                path = " -- ".join(map(coord, outline(e))) + " -- cycle"
            rows.append(r"\path[" + opts + ",fill=" + colour(e["fill"]) + "] " + path + ";")
            pos, anchor = node_label(e)
        else:
            curved, pts = route_points(e,scene)
            path = (f"{coord(pts[0])} .. controls {coord(pts[1])} and {coord(pts[2])} .. {coord(pts[3])}"
                    if curved else " -- ".join(map(coord,pts)))
            tip = ARROW_STYLES.get(e.get("arrow_style"), ARROW_STYLES["Solid"])[2]
            rows.append(r"\draw[" + tip + "," + opts + "] " + path + ";")
            pos,a,b = arrow_label(e,curved,pts)
            angle = label_angle(e,a,b)
        if e["label"]:
            size = e["size"]
            font = FONT[e["font"]][1] + rf"\fontsize{{{size:g}pt}}{{{1.2*size:g}pt}}\selectfont"
            bg = ",fill=white,inner sep=1pt" if e["kind"] == "arrow" else ",inner sep=0pt"
            anchors = {"n":"north","nw":"north west","ne":"north east","s":"south",
                       "se":"south east","sw":"south west","w":"west","e":"east","center":"center"}
            bg += ",anchor="+anchors[anchor]
            label = math_source(e) if e.get("syntax")=="LaTeX maths" else r"\\".join(tex_text(line) for line in plain_text(e["label"]).split("\n"))
            bg += ",align=" + {"Left":"left","Right":"right"}.get(e.get("horizontal"),"center")
            rows.append(r"\node[" + f"text={colour(e['colour'])},rotate={angle:g},font={{{font}}}{bg}]"
                        + f" at {coord(pos)} " + "{" + label + "};")
    return "\n".join(rows + [r"\end{tikzpicture}", ""])


def figure_export(picture, name, caption, placement="htbp", centre=True, latex_caption=False):
    """Wrap an exported picture and keep its preamble hints above the float."""
    name = name.strip()
    label = ""
    if name:
        key = name[4:] if name.startswith("fig:") else name
        key = re.sub(r"\s+", "-", key.strip())
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", key):
            raise ValueError("Use letters, numbers, spaces, hyphens, underscores, dots or colons in the figure name.")
        label = "fig:" + key
    lines = picture.rstrip("\n").splitlines()
    result = []
    while lines and lines[0].startswith("%"):
        result.append(lines.pop(0))
    if placement == "H":
        result.append(r"% Also requires \usepackage{float}")
    option = f"[{placement}]" if placement else ""
    result.append(r"\begin{figure}" + option)
    if centre:
        result.append(r"  \centering")
    result.extend("  " + line for line in lines)
    caption = caption.strip()
    if caption:
        result.append(r"  \caption{" + (caption if latex_caption else tex_text(caption)) + "}")
    elif label:
        result.append(r"  \refstepcounter{figure}")
    if label:
        result.append(r"  \label{" + label + "}")
    return "\n".join(result + [r"\end{figure}", ""])


LEGACY_FIELDS = {"shape", "fill", "line", "thick", "font", "size", "colour"}
STYLE_FIELDS = tuple(k for k in DEFAULTS["node"] if k not in ("kind", "label")) + ("edge_count",)
ARROW_STYLES = {"Solid": ((), "last", "->"), "Dashed": ((8,4), "last", "->,dashed"),
                "Dotted": ((2,4), "last", "->,dotted"), "Double-headed": ((), "both", "<->"),
                "Plain line": ((), "none", "-")}

def apply_style_values(node, values):
    node.update(values)
    if node.get("edge_count") is None:
        node.pop("edge_count", None)



def style_values(node):
    return {key: node.get(key) for key in STYLE_FIELDS}


def transition_value(label):
    """Recognise common probability labels without evaluating expressions."""
    text = label.strip().strip("$").strip()
    match = re.fullmatch(r"\\(?:d|t)?frac\s*\{([+-]?\d+)\}\s*\{(\d+)\}", text)
    if match:
        text = "/".join(match.groups())
    percent = text.endswith("%")
    number = text[:-1].strip() if percent else text
    number = re.sub(r"\s*/\s*", "/", number)
    if len(number) > 80 or not re.fullmatch(r"[+-]?(?:\d+/\d+|\d+(?:\.\d*)?|\.\d+)", number):
        return None
    try:
        value = Fraction(number)
        return value / 100 if percent else value
    except (ValueError, ZeroDivisionError):
        return None


def transition_table(scene, order):
    cells = {}
    free = 0
    for uid, edge in scene.items():
        if edge["kind"] != "arrow":
            continue
        pair = tuple(edge[k].get("node") for k in ("start", "end"))
        if None in pair:
            free += 1
            continue
        cells.setdefault(pair, []).append((uid, edge["label"].strip()))
    rows = []
    for src in order:
        row = []
        total = Fraction()
        valid = True
        known = True
        for dst in order:
            labels = [label for _, label in cells.get((src, dst), ())]
            values = [transition_value(label) for label in labels]
            if None in values:
                known = False
                row.append(" + ".join(label or "?" for label in labels))
            else:
                value = sum(values, Fraction())
                total += value
                row.append(str(value))
            valid &= all(0 <= v <= 1 for v in values if v is not None)
        status = "Invalid probability" if not valid else "Unresolved" if not known else "OK" if total == 1 else "Check total"
        rows.append((row, str(total) if known else "?", status))
    return cells, rows, free


class RecoveryDraft:
    """An exclusive SQLite lock identifies a live editor, including across processes."""
    def __init__(self, path):
        self.path = path
        self.db = sqlite3.connect(path, timeout=0)
        try:
            self.db.execute("PRAGMA locking_mode=EXCLUSIVE")
            self.db.execute("BEGIN EXCLUSIVE")
            self.db.execute("CREATE TABLE IF NOT EXISTS draft (id INTEGER PRIMARY KEY, payload TEXT)")
            self.db.commit()
        except Exception:
            self.db.close()
            raise

    def read(self):
        row = self.db.execute("SELECT payload FROM draft WHERE id=1").fetchone()
        return row[0] if row else None

    def write(self, payload):
        with self.db:
            if payload is None:
                self.db.execute("DELETE FROM draft")
            else:
                self.db.execute("INSERT OR REPLACE INTO draft VALUES (1, ?)", (payload,))

    def discard(self):
        self.write(None)
        self.db.close()
        self.path.unlink(missing_ok=True)


class Editor:
    def __init__(self, root):
        self.root = root
        root.title("Diagram Studio · TikZ")
        root.geometry("1040x820")
        root.minsize(720, 640)
        self.scene = {}
        self.defaults = copy.deepcopy(DEFAULTS)
        for default in self.defaults.values():
            default["syntax"] = "LaTeX maths"
        self.folds = {}
        self.last_arrow = self.defaults["arrow"].copy()
        self.selected = self.drag = self.clip = self.path = None
        self.selection = set()
        self.guides = []
        self.zoom = 1.
        self.images = []
        self.saved = {}
        self.undo_stack, self.redo_stack = [], []
        self.tool = tk.StringVar(value="select")
        self.shown_tool = tk.StringVar(value="select")
        self.tool.trace_add("write", lambda *_: self.shown_tool.set(self.tool.get()))
        self.anchor_count = tk.IntVar(value=1)
        self.corners = tk.BooleanVar(value=True)
        self.edges = tk.BooleanVar(value=True)
        self.exceed = tk.BooleanVar(value=False)
        self.page = PAGE
        self.margins = (10,10,10,10)
        self.page_anchors = (3,3)
        self.style_clip = None
        self.styles = {}
        self.state_order = []
        self.matrix_win = None
        self.recovery = self.last_draft = None
        self.saved_settings = self.settings()
        self.status = tk.StringVar(value="Choose Node to place a shape, or Arrow to connect two points.")
        self.scale, self.origin = 2., (20, 20)
        bar = ttk.Frame(root, padding=8)
        bar.pack(fill="x")
        ttk.Label(bar, text="Diagram Studio", font=("Segoe UI", 16, "bold")).pack(side="left", padx=8)
        self.dark_workspace = tk.BooleanVar(value=False)
        self.dark_page = tk.BooleanVar(value=False)
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self.mc_mode = tk.BooleanVar(value=False)
        self.auto_curve = tk.BooleanVar(value=True)
        self.curve_mm = 15.
        self.suggestions = {}
        self.key_path = Path(os.getenv("APPDATA") or Path.home()) / "DiagramStudio" / "keymap.json"
        self.catalog_path = self.key_path.with_name("node-styles.sqlite")
        self.recent_styles = {}
        self.recovery_dir = self.key_path.parent / "Recovery"
        self.appearance_path = self.key_path.with_name("appearance.json")
        try:
            prefs = json.loads(self.appearance_path.read_text(encoding="utf-8"))
            if isinstance(prefs, dict):
                self.dark_workspace.set(prefs.get("dark_workspace") is True)
                self.dark_page.set(prefs.get("dark_page") is True)
        except (ValueError, OSError):
            pass
        self.keys = DEFAULT_KEYS.copy()
        try:
            saved = self.keys | json.loads(self.key_path.read_text(encoding="utf-8"))
            if valid_keymap(saved):
                self.keys = saved
        except (ValueError, TypeError, OSError):
            pass
        self.bound_keys = []
        self.key_window = None
        self.toolbar_menus = []
        for title in ("File", "View", "Styles", "Anchors", "Markov chain", "Help"):
            button = ttk.Menubutton(bar, text=title)
            button.pack(side="left", padx=3)
            menu = tk.Menu(button, tearoff=False)
            self.toolbar_menus.append(menu)
            button.configure(menu=menu)
            if title == "Help":
                menu.add_command(label="Keymap…", command=self.keymap_dialog)
            elif title == "File":
                self.file_menu = menu
                menu.add_command(label="Open…", accelerator="Ctrl+O", command=self.open)
                menu.add_command(label="Save…", accelerator="Ctrl+S", command=self.save)
                menu.add_command(label="New",command=self.new)
            elif title == "View":
                menu.add_checkbutton(label="Dark workspace", variable=self.dark_workspace, command=self.change_appearance)
                menu.add_checkbutton(label="Dark page preview", variable=self.dark_page, command=self.change_appearance)
                menu.add_separator()
                for name in ("Margins","Canvas","Page anchors"):
                    menu.add_command(label=name+"…",command=lambda name=name:self.configure_page(name))
                menu.add_checkbutton(label="Exceed margins",variable=self.exceed,command=self.draw)
            elif title == "Styles":
                self.named_menu = menu
                menu.configure(postcommand=self.styles_menu)
            elif title == "Anchors":
                self.anchor_menu = menu
                menu.add_checkbutton(label="Corners",variable=self.corners,command=self.draw)
                menu.add_checkbutton(label="Edges",variable=self.edges,command=self.draw)
                menu.add_command(label="# edges: 1",state="disabled")
                menu.add_command(label="+",command=lambda:self.adjust_count(1))
                menu.add_command(label="−",command=lambda:self.adjust_count(-1))
            else:
                menu.add_checkbutton(label="Markov chain mode", variable=self.mc_mode,
                                     command=self.change_markov_mode)
                menu.add_checkbutton(label="Automatically curve new transitions", variable=self.auto_curve)
                menu.add_command(label="Set curve magnitude…", command=self.set_curve)
                menu.add_separator()
                menu.add_command(label="Transition matrix…", command=self.matrix_dialog)
        ttk.Button(bar, text="Compile TikZ", style="Export.TButton", command=self.export).pack(side="right")
        ttk.Label(root, textvariable=self.status, padding=6).pack(side="bottom", fill="x")
        rail = ttk.Frame(root, padding=(6, 10))
        rail.pack(side="left", fill="y")
        for value, title in (("select", "Select"), ("node", "Node"), ("arrow", "Arrow")):
            btn = ttk.Radiobutton(rail, text=title, value=value, style="Tool.TRadiobutton",
                                  variable=self.shown_tool, command=lambda v=value: self.choose_tool(v))
            btn.pack(fill="x", pady=2)
            self.shortcut_hint(btn, title + " tool")
        ttk.Separator(rail).pack(fill="x", pady=8)
        ttk.Button(rail, text="Fit page", command=self.reset_view).pack(fill="x")
        panel = ttk.Frame(root, padding=(8, 10), width=280)
        panel.pack(side="right", fill="y")
        panel.pack_propagate(False)
        ttk.Label(panel, text="Inspector", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Separator(panel).pack(fill="x", pady=(8, 12))
        self.apply_button = ttk.Button(panel, text="Apply properties", state="disabled")
        self.apply_button.pack(side="bottom", fill="x", pady=(6,0))
        self.shortcut_hint(self.apply_button, "Apply properties")
        self.inspector_view = tk.Canvas(panel, width=210, highlightthickness=0, yscrollincrement=16)
        self.inspector_view.pack(fill="both", expand=True)
        def scroll_inspector(ev):
            if not (ev.widget == self.inspector_view or str(ev.widget).startswith(str(self.inspector_view) + ".")):
                return
            if self.props.winfo_height() <= self.inspector_view.winfo_height():
                return
            units = -1 if ev.num == 4 or ev.delta > 0 else 1
            self.inspector_view.yview_scroll(units * 3, "units")
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            root.bind(event, scroll_inspector, add="+")
        self.props = ttk.Frame(self.inspector_view)
        window = self.inspector_view.create_window(0, 0, window=self.props, anchor="nw")
        self.inspector_view.bind("<Configure>", lambda ev:self.inspector_view.itemconfigure(window,width=ev.width))
        self.props.bind("<Configure>", lambda ev:self.inspector_view.configure(scrollregion=self.inspector_view.bbox("all")))
        self.canvas = tk.Canvas(root, bg="#d8dfe4", highlightthickness=0, takefocus=True)
        self.canvas.pack(expand=True, fill="both")
        for event, fn in [("<Configure>", self.fit), ("<Button-1>", self.press),
                          ("<B1-Motion>", self.motion), ("<ButtonRelease-1>", self.release),
                          ("<Button-3>", self.context)]:
            self.canvas.bind(event, fn)
        self.canvas.bind("<ButtonPress-2>",lambda ev: setattr(self,"pan",(ev.x,ev.y,self.origin)))
        self.canvas.bind("<B2-Motion>",self.pan_view)
        root.bind("<FocusOut>", lambda ev: self.shown_tool.set(self.tool.get()) if ev.widget == root else None)
        self.apply_appearance()
        self.install_keys()
        root.after_idle(self.recover_session)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.inspector()

    def change_appearance(self):
        self.apply_appearance()
        prefs = {"dark_workspace": self.dark_workspace.get(), "dark_page": self.dark_page.get()}
        try:
            self.appearance_path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.appearance_path.parent,
                                    delete=False) as tmp:
                json.dump(prefs, tmp)
            os.replace(tmp.name, self.appearance_path)
        except OSError:
            self.status.set("Appearance applied for this session. Preferences could not be saved.")

    def apply_appearance(self):
        dark = self.dark_workspace.get()
        panel, field, ink, edge, hover, accent, desk = (
            ("#292d35", "#20232a", "#f0f2f7", "#444b57", "#39414e", "#315b94", "#191c22")
            if dark else
            ("#f7f8fa", "#ffffff", "#232a35", "#c8ced7", "#e5ebf3", "#315b94", "#d3d8df")
        )
        style = self.style
        style.configure(".", background=panel, foreground=ink, fieldbackground=field,
                        bordercolor=edge, lightcolor=panel, darkcolor=edge,
                        arrowcolor=ink, insertcolor=ink, selectbackground=accent,
                        selectforeground="white")
        for name in ("TButton", "TMenubutton", "TCombobox"):
            style.map(name, background=[("active", hover), ("!disabled", panel)],
                      foreground=[("!disabled", ink)])
        style.map("TCombobox", fieldbackground=[("readonly", field)])
        style.configure("Export.TButton", padding=(10, 5), foreground="white", background=accent)
        style.map("Export.TButton", background=[("active", "#3c70ad"), ("!disabled", accent)],
                  foreground=[("!disabled", "white")])
        style.layout("Tool.TRadiobutton", style.layout("TButton"))
        style.configure("Tool.TRadiobutton", padding=(7, 6), anchor="w")
        style.map("Tool.TRadiobutton", background=[("selected", accent), ("active", hover)],
                  foreground=[("selected", "white"), ("!disabled", ink)])
        style.configure("Treeview", background=field, fieldbackground=field, foreground=ink)
        style.map("Treeview", foreground=[("selected","white"),("!selected",ink)],
                  background=[("selected",accent),("!selected",field)])
        style.map("Treeview.Heading", foreground=[("!disabled",ink)],
                  background=[("active",hover),("!active",panel)])
        self.inspector_view.configure(bg=panel)
        self.root.configure(background=panel)
        self.canvas.configure(background=desk)
        if self.root.tk.call("tk", "windowingsystem") != "win32":
            for pattern, value in (("background", panel), ("foreground", ink),
                                   ("activeBackground", accent), ("activeForeground", "white")):
                self.root.option_add("*Menu." + pattern, value)
            for menu in self.toolbar_menus:
                menu.configure(background=panel, foreground=ink, activebackground=accent,
                               activeforeground="white")
        self.root.option_add("*TCombobox*Listbox.background", field)
        self.root.option_add("*TCombobox*Listbox.foreground", ink)
        self.draw()

    @lru_cache(maxsize=512)
    def dark_page_colour(self, colour):
        rgb = self.root.winfo_rgb(colour)
        hue, light, saturation = colorsys.rgb_to_hls(*(v / 65535 for v in rgb))
        adjusted = colorsys.hls_to_rgb(hue, 0.95 - 0.82 * light, saturation * 0.85)
        return "#" + "".join(f"{round(v * 255):02x}" for v in adjusted)

    def style_names(self):
        if self.catalog_path.exists():
            try:
                with closing(sqlite3.connect(self.catalog_path)) as db:
                    self.recent_styles = {n:json.loads(v) for n,v in db.execute(
                        "SELECT name, fields FROM styles ORDER BY used DESC, name")}
            except (ValueError, sqlite3.Error) as err:
                self.status.set(f"Could not load saved styles · {err}")
        return list(dict.fromkeys([*self.recent_styles, *sorted(self.styles)]))

    def remember_style(self, name):
        fields = self.styles[name].copy()
        self.recent_styles[name] = fields
        try:
            self.catalog_path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.catalog_path)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS styles (name TEXT PRIMARY KEY, fields TEXT, used INTEGER)")
                db.execute("INSERT OR REPLACE INTO styles VALUES (?,?,?)", (name, json.dumps(fields), time.time_ns()))
        except (OSError, sqlite3.Error) as err:
            self.status.set(f"Could not save style · {err}")

    def arrow_style(self, name):
        arrows = [self.scene[k] for k in self.selection if self.scene[k]["kind"] == "arrow"]
        if arrows:
            self.checkpoint()
        for arrow in [*arrows, self.defaults["arrow"], self.last_arrow]:
            arrow["arrow_style"] = name
        self.draw()

    def styles_menu(self):
        menu = self.named_menu
        menu.delete(0, "end")
        nodes = [k for k in self.selection if self.scene[k]["kind"] == "node"]
        menu.add_command(label="Create from selected node…", command=self.create_style,
                         state="normal" if len(nodes) == 1 else "disabled")
        menu.add_command(label="Detach selected nodes", command=lambda: self.assign_style(None),
                         state="normal" if any("style" in self.scene[k] for k in nodes) else "disabled")
        if self.styles:
            menu.add_separator()
        for name in self.style_names():
            menu.add_command(label=name, command=lambda n=name: self.assign_style(n),
                             state="normal" if nodes else "disabled")

        menu.add_separator()
        if not hasattr(self, "arrow_styles_menu"):
            self.arrow_styles_menu = tk.Menu(menu, tearoff=False)
            for name in ARROW_STYLES:
                self.arrow_styles_menu.add_command(label=name, command=lambda n=name:self.arrow_style(n))
        menu.add_cascade(label="Arrow style", menu=self.arrow_styles_menu)

    def create_style(self):
        node = next(self.scene[k] for k in self.selection if self.scene[k]["kind"] == "node")
        name = simpledialog.askstring("Named style", "Style name", parent=self.root)
        if not name or not name.strip():
            return
        name = name.strip()
        if name in self.style_names():
            messagebox.showinfo("Named style", "Choose a new name, or select the existing style from Styles.")
            return
        self.checkpoint()
        self.styles[name] = style_values(node)
        self.remember_style(name)
        node["style"] = name
        self.inspector()
        self.draw()

    def assign_style(self, name):
        nodes = [self.scene[k] for k in self.selection if self.scene[k]["kind"] == "node"]
        if not nodes:
            return
        self.checkpoint()
        if name is not None:
            if name not in self.styles:
                self.styles[name] = self.recent_styles[name].copy()
            self.remember_style(name)
        for node in nodes:
            if name is None:
                node.pop("style", None)
            else:
                apply_style_values(node, self.styles[name])
                node["style"] = name
        self.inspector()
        self.draw()

    def propagate_style(self, node):
        name = node.get("style")
        if name in self.styles:
            values = style_values(node)
            if self.styles[name] == values:
                return
            self.styles[name] = values
            self.remember_style(name)
            for item in self.scene.values():
                if item.get("style") == name:
                    apply_style_values(item, values)

    def move_selection(self, offsets):
        before = {uid: copy.deepcopy(self.scene[uid]) for uid in offsets}
        for uid, (dx, dy) in offsets.items():
            self.translate(self.scene[uid], dx, dy)
        if not self.within_margins(offsets):
            self.scene.update(before)
            self.status.set("The selection would cross a margin.")
            return
        if all(self.scene[k] == e for k, e in before.items()):
            return
        after = {k: self.scene[k] for k in before}
        self.scene.update(before)
        self.checkpoint()
        self.scene.update(after)
        self.suggestions.clear()
        self.inspector()
        self.draw()

    def align_nodes(self, axis, position):
        boxes = {uid: self.bounds(self.scene[uid], self.scene) for uid in self.selection
                 if self.scene[uid]["kind"] == "node"}
        if len(boxes) < 2:
            self.status.set("Select at least two nodes to align.")
            return
        low = min(b[axis] for b in boxes.values())
        high = max(b[axis+2] for b in boxes.values())
        target = (low, (low+high)/2, high)[position]
        offsets = {}
        for uid, b in boxes.items():
            delta = target - (b[axis], (b[axis]+b[axis+2])/2, b[axis+2])[position]
            offsets[uid] = (0, delta) if axis else (delta, 0)
        self.move_selection(offsets)

    def matrix_dialog(self):
        if self.matrix_win is not None:
            self.matrix_win.lift()
            return
        win = self.matrix_win = tk.Toplevel(self.root)
        win.title("Transition matrix")
        win.geometry("760x400")
        frame = ttk.Frame(win, padding=8)
        frame.pack(fill="both", expand=True)
        tree = self.matrix_tree = ttk.Treeview(frame, show="tree headings", selectmode="browse")
        tree.grid(row=0, column=0, sticky="nsew")
        for orient, axis, row, col, sticky in (("horizontal","x",1,0,"ew"), ("vertical","y",0,1,"ns")):
            scroll = ttk.Scrollbar(frame, orient=orient, command=getattr(tree, axis+"view"))
            tree.configure(**{axis+"scrollcommand": scroll.set})
            scroll.grid(row=row, column=col, sticky=sticky)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        bar = ttk.Frame(win, padding=6)
        bar.pack(fill="x")
        self.matrix_note = tk.StringVar()
        ttk.Label(bar, textvariable=self.matrix_note).pack(side="left")
        for label, step in (("Move state down",1), ("Move state up",-1)):
            ttk.Button(bar, text=label, command=lambda d=step: self.reorder_state(d)).pack(side="right")
        ttk.Button(bar, text="Export transition matrix", command=self.export_matrix).pack(side="right", padx=4)
        drag = {}
        def state_at(ev, axis):
            if axis == "tree":
                return tree.identify_row(ev.y)
            col = tree.identify_column(ev.x)
            i = int(col[1:])-1 if col else -1
            return self.matrix_ids[i] if 0 <= i < len(self.matrix_ids) else None
        def start_drag(ev):
            drag.clear()
            axis = tree.identify_region(ev.x,ev.y)
            if axis in ("tree","heading"):
                uid = state_at(ev,axis)
                if uid:
                    drag.update(axis=axis, uid=uid, x=ev.x, y=ev.y)
        tree.bind("<ButtonPress-1>", start_drag)
        def choose(ev):
            if drag:
                start = drag.copy()
                drag.clear()
                if max(abs(start["x"]-ev.x),abs(start["y"]-ev.y)) >= 4:
                    target = state_at(ev,start["axis"])
                    if target in self.matrix_ids and start["uid"] in self.matrix_ids:
                        self.move_state(start["uid"], self.matrix_ids.index(target))
                    return
            row = tree.identify_row(ev.y)
            col = tree.identify_column(ev.x)
            if not row or not col or tree.identify_region(ev.x, ev.y) != "cell":
                return
            index = int(col[1:])-1
            if 0 <= index < len(self.matrix_ids):
                ids = self.matrix_cells.get((row, self.matrix_ids[index]), ())
                self.select([uid for uid, _ in ids])
                self.inspector(focus_label=bool(self.selected))
                self.draw()
        tree.bind("<ButtonRelease-1>", choose)
        def close():
            self.matrix_win = None
            win.destroy()
            self.draw()
        win.protocol("WM_DELETE_WINDOW", close)
        self.matrix_signature = None
        self.refresh_matrix()

    def export_matrix(self):
        self.refresh_matrix()
        if not self.matrix_ids:
            messagebox.showinfo("Transition matrix","Add a state first.", parent=self.matrix_win)
            return
        def term(uid, label):
            v = transition_value(label)
            if v is not None:
                return fraction(v)
            if not label:
                return "?"
            if self.scene[uid].get("syntax") == "LaTeX maths":
                return label.strip("$")
            return label if re.fullmatch(r"[A-Za-z0-9 ().+/-]+",label) else r"\text{" + tex_text(label) + "}"
        def fraction(v):
            return str(v.numerator) if v.denominator==1 else rf"\frac{{{v.numerator}}}{{{v.denominator}}}"
        rows = []
        for src in self.matrix_ids:
            row = []
            for dst in self.matrix_ids:
                labels = self.matrix_cells.get((src,dst), [])
                nums = [transition_value(label) for _,label in labels]
                row.append(fraction(sum(nums,Fraction())) if all(v is not None for v in nums)
                           else " + ".join(term(uid,label) for uid,label in labels))
            rows.append(" & ".join(row))
        code = "% Requires \\usepackage{amsmath}\n\\[\n\\begin{bmatrix}\n" + (" " + r"\\" + "\n").join(rows) + "\n\\end{bmatrix}\n\\]\n"
        win = tk.Toplevel(self.matrix_win)
        win.title("Export transition matrix")
        bar = ttk.Frame(win,padding=6)
        bar.pack(fill="x")
        def copy_code():
            win.clipboard_clear()
            win.clipboard_append(code)
        def save_code():
            path = filedialog.asksaveasfilename(parent=win,defaultextension=".tex",initialfile="matrix.tex")
            if path:
                try:
                    Path(path).write_text(code,encoding="utf-8")
                except OSError as err:
                    messagebox.showerror("Save failed",str(err),parent=win)
        ttk.Button(bar,text="Copy LaTeX",command=copy_code).pack(side="left")
        ttk.Button(bar,text="Save .tex",command=save_code).pack(side="left")
        box = tk.Text(win,width=72,height=16)
        box.pack(expand=True,fill="both")
        box.insert("1.0",code)
        box.configure(state="disabled")

    def refresh_matrix(self):
        ids = [k for k,e in self.scene.items() if e["kind"] == "node"]
        order = [k for k in self.state_order if k in self.scene and self.scene[k]["kind"] == "node"]
        used = set(order)
        order.extend(k for k in ids if k not in used)
        labels = [self.scene[k]["label"] or "State" for k in order]
        signature = (tuple(order), tuple(labels), tuple((k,e["start"].get("node"),e["end"].get("node"),e["label"])
                     for k,e in self.scene.items() if e["kind"] == "arrow"))
        if signature == self.matrix_signature:
            return
        self.matrix_signature = signature
        self.matrix_ids = order
        self.matrix_cells, rows, free = transition_table(self.scene, order)
        tree = self.matrix_tree
        previous = tree.selection()
        tree.delete(*tree.get_children())
        cols = [f"s{i}" for i in range(len(order))] + ["total","status"]
        tree.configure(columns=cols)
        headers = [f"{i+1}. {label}" for i,label in enumerate(labels)]
        for key, title in zip(["#0"]+cols, ["From / To"]+headers+["Row total","Check"]):
            tree.heading(key, text=title)
            tree.column(key, width=max(82,min(210,len(title)*9+16)), stretch=False)
        for uid, header, (values,total,status) in zip(order, headers, rows):
            tree.insert("", "end", iid=uid, text=header, values=values+[total,status])
        if previous and previous[0] in order:
            tree.selection_set(previous[0])
        self.matrix_note.set(f"{len(order)} states · {free} unattached arrows excluded")

    def reorder_state(self, step):
        selected = self.matrix_tree.selection()
        if not selected:
            return
        self.move_state(selected[0], self.matrix_ids.index(selected[0])+step)

    def move_state(self, uid, j):
        order = self.matrix_ids.copy()
        i = order.index(uid)
        if i != j and 0 <= j < len(order):
            self.checkpoint()
            order.insert(j,order.pop(i))
            self.state_order = order
            self.refresh_matrix()
            self.matrix_tree.selection_set(uid)
            self.matrix_tree.see(uid)

    def project_document(self):
        return {"version": 1, "elements": self.scene, "settings": self.settings()}

    def autosave(self):
        try:
            if not self.drag:
                payload = None
                if self.scene != self.saved or self.settings() != self.saved_settings:
                    payload = json.dumps({"project": self.project_document(),
                                          "source": str(self.path) if self.path else None})
                if payload != self.last_draft:
                    if self.recovery is None:
                        self.recovery_dir.mkdir(parents=True, exist_ok=True)
                        self.recovery = RecoveryDraft(self.recovery_dir / (uuid4().hex + ".sqlite"))
                    self.recovery.write(payload)
                    self.last_draft = payload
        except (OSError, sqlite3.Error) as err:
            self.status.set(f"Autosave unavailable · {err}")
        finally:
            self.root.after(5000, self.autosave)

    def clear_draft(self):
        if self.recovery:
            try:
                self.recovery.discard()
            except (OSError, sqlite3.Error) as err:
                self.status.set(f"Could not remove the recovery draft · {err}")
            self.recovery = None
        self.last_draft = None

    def recover_session(self):
        for path in sorted(self.recovery_dir.glob("*.sqlite"), key=lambda p: p.name):
            try:
                draft = RecoveryDraft(path)
            except (OSError, sqlite3.Error):
                continue
            try:
                payload = draft.read()
                if not payload:
                    draft.discard()
                    continue
                record = json.loads(payload)
                scene, settings = self.decode_project(record["project"])
                source = Path(record["source"]) if record.get("source") else None
                answer = messagebox.askyesnocancel("Recover diagram",
                    f"Restore {source.name if source else 'Untitled diagram'} ({len(scene)} elements)?"
                    "\nYes restores it. No discards it. Cancel keeps it for later.", parent=self.root)
                if answer is None:
                    draft.db.close()
                    break
                if not answer:
                    draft.discard()
                    continue
                self.install_project(scene, settings, source)
                self.saved = None  # A recovered document must prompt for an explicit save.
                self.recovery = draft
                self.last_draft = payload
                break
            except (ValueError, TypeError, KeyError, AttributeError, IndexError, OSError, sqlite3.Error) as err:
                draft.db.close()
                self.status.set(f"Could not restore {path.name} · {err}")
        self.root.after(5000, self.autosave)

    def shortcut_hint(self, widget, action):
        pending = tip = None
        def hide(event=None):
            nonlocal pending, tip
            if pending is not None:
                widget.after_cancel(pending)
                pending = None
            if tip is not None:
                tip.destroy()
                tip = None
        def show():
            nonlocal pending, tip
            pending = None
            tip = tk.Toplevel(widget)
            tip.withdraw()
            tip.overrideredirect(True)
            hint = display_key(self.keys.get(action, action))
            ttk.Label(tip, text=hint, padding=(7,3), relief="solid", borderwidth=1).pack()
            tip.update_idletasks()
            x = min(widget.winfo_pointerx()+10, widget.winfo_screenwidth()-tip.winfo_reqwidth())
            y = widget.winfo_rooty()+widget.winfo_height()+3
            if y + tip.winfo_reqheight() > widget.winfo_screenheight():
                y = widget.winfo_rooty()-tip.winfo_reqheight()-3
            tip.geometry(f"+{max(0,x)}+{max(0,y)}")
            tip.deiconify()
        def enter(event):
            nonlocal pending
            hide()
            pending = widget.after(450, show)
        widget.bind("<Enter>", enter, add="+")
        for event in ("<Leave>", "<ButtonPress>", "<Unmap>", "<Destroy>"):
            widget.bind(event, hide, add="+")

    def tag_keys(self, widget):
        tags = widget.bindtags()
        if "DiagramKeys" not in tags:
            widget.bindtags(("DiagramKeys",) + tags)

    def install_keys(self):
        for tag, sequence, callback in self.bound_keys:
            self.root.tk.call("bind", tag, sequence, "")
            self.root.deletecommand(callback)
        self.bound_keys.clear()
        def bind(tag, sequence, fn):
            callback = self.root.bind_class(tag, sequence, fn)
            self.bound_keys.append((tag, sequence, callback))
        self.tag_keys(self.canvas)
        for binding in set(self.keys.values()):
            actions = [a for a, k in self.keys.items() if k == binding and KEYS[a][0] not in ("Hold","Wheel")]
            if actions:
                *mods, key = binding.split("-")
                sequence = "<" + "-".join([*mods, "KeyPress", key]) + ">"
                bind("DiagramKeys", sequence, lambda ev, actions=actions: self.run_key(ev,actions))
                window = [a for a in actions if KEYS[a][0]=="Window" or a in ("Copy","Paste")]
                if window:
                    bind(str(self.root), sequence, lambda ev, actions=window: self.run_key(ev,actions))
        modifier = self.keys["Select / toggle selection"]
        for side in ("L", "R"):
            bind(str(self.root), "<KeyPress-"+modifier+"_"+side+">", lambda ev: self.shown_tool.set("select"))
            bind(str(self.root), "<KeyRelease-"+modifier+"_"+side+">", lambda ev: self.shown_tool.set(self.tool.get()))
        for event in ("MouseWheel","Button-4","Button-5"):
            bind(str(self.canvas), "<"+self.keys["Zoom with wheel"]+"-"+event+">", self.wheel)
        bind(str(self.canvas), "<"+self.keys["Pan with left drag"]+"-ButtonPress-1>", self.start_pan)
        for index, name in enumerate(("Open","Save")):
            self.file_menu.entryconfigure(index, accelerator=display_key(self.keys[name]))

    def run_key(self, ev, actions):
        widget = ev.widget
        controls = self.property_controls
        scope = "Canvas" if widget == self.canvas else "Properties" if widget in controls else ""
        for name in actions:
            context = KEYS[name][0]
            if name in ("Copy","Paste"):
                if isinstance(widget, (tk.Entry, ttk.Entry, tk.Text)):
                    if widget != self.label_entry or name == "Paste" or widget.selection_present():
                        continue
                elif widget.winfo_toplevel() != self.root:
                    continue
                if context != scope and any(KEYS[a][0] == scope for a in actions):
                    continue
                if name == "Copy":
                    self.copy()
                else:
                    self.paste()
                return "break"
            if context != "Window" and context != scope and not (context=="Label" and widget==self.label_entry):
                continue
            if name in TOOLS:
                self.choose_tool(TOOLS[name])
            elif name in NUDGES:
                self.move_selection({uid: NUDGES[name] for uid in self.selection})
            elif name in ("Next property","Previous property"):
                step = 1 if name=="Next property" else -1
                visible = [c for c in controls if c.winfo_ismapped()]
                target = visible[(visible.index(widget)+step) % len(visible)]
                target.focus_set()
                if isinstance(target,ttk.Entry):
                    target.selection_range(0,"end")
            elif name in ("Delete previous word","Delete next word"):
                self.delete_word(widget,name=="Delete previous word")
            elif name == "Finish label":
                self.clear_suggestions()
                self.canvas.focus_set()
            else:
                commands = {"Open":self.open, "Save":self.save, "Undo":lambda:self.history(False),
                            "Redo":lambda:self.history(True), "Copy":self.copy, "Paste":self.paste,
                            "Select all elements":self.select_all, "Delete selection":self.delete, "Dismiss suggestions":self.clear_suggestions,
                            "Apply properties":getattr(self,"apply_properties",None)}
                commands[name]()
            return "break"

    def keymap_dialog(self):
        if self.key_window and self.key_window.winfo_exists():
            self.key_window.lift()
            return
        win = self.key_window = tk.Toplevel(self.root)
        win.title("Keymap")
        win.transient(self.root)
        pending = self.keys.copy()
        table = ttk.Treeview(win, columns=("scope","key"), height=19, selectmode="browse")
        for col, title, width in (("#0","Action",245),("scope","Where",90),("key","Shortcut",160)):
            table.heading(col,text=title)
            table.column(col,width=width)
        table.pack(fill="both",expand=True,padx=8,pady=8)
        def refresh():
            for name, key in pending.items():
                vals = (KEYS[name][0],display_key(key))
                if table.exists(name):
                    table.item(name,values=vals)
                else:
                    table.insert("","end",iid=name,text=name,values=vals)
        refresh()
        ttk.Label(win,text="Middle-drag pans. Right-click opens the context menu.").pack(anchor="w",padx=8)
        feedback = tk.StringVar(value="Select an action and choose Change shortcut.")
        ttk.Label(win,textvariable=feedback).pack(anchor="w",padx=8,pady=4)
        def edit(event=None):
            if not table.selection():
                return
            name = table.selection()[0]
            modifier_only = KEYS[name][0] in ("Hold","Wheel")
            prompt = tk.Toplevel(win)
            prompt.title(name)
            prompt.transient(win)
            ttk.Label(prompt,text="Press Ctrl, Shift or Alt." if modifier_only else "Press the new shortcut.",
                      padding=16).pack()
            ttk.Button(prompt,text="Cancel",command=prompt.destroy).pack(pady=6)
            def capture(ev):
                symbol = ev.keysym
                modifier = symbol.split("_")[0]
                if modifier_only:
                    if modifier not in MODS:
                        return "break"
                    binding = modifier
                else:
                    if modifier in MODS or symbol in ("Super_L","Super_R","??"):
                        return "break"
                    if symbol=="ISO_Left_Tab":
                        symbol="Tab"
                    if len(symbol)==1:
                        symbol=symbol.lower() if not ev.state & 1 else symbol.upper()
                    binding = "-".join([k for k in ("Control","Alt","Shift") if ev.state & MODS[k]]+[symbol])
                proposal = pending | {name:binding}
                if valid_keymap(proposal):
                    pending.update(proposal)
                    refresh()
                    feedback.set("Choose Save to apply your changes.")
                else:
                    feedback.set("That shortcut is already assigned in this context or is unsupported.")
                prompt.destroy()
                return "break"
            prompt.bind("<KeyPress>",capture)
            prompt.grab_set()
            prompt.focus_force()
        def save():
            tmp = None
            try:
                self.key_path.parent.mkdir(parents=True,exist_ok=True)
                with NamedTemporaryFile(dir=self.key_path.parent, mode="w", encoding="utf-8",delete=False) as f:
                    tmp = Path(f.name)
                    json.dump(pending,f,indent=2)
                tmp.replace(self.key_path)
            except OSError as err:
                messagebox.showerror("Could not save keymap",str(err),parent=win)
                return
            finally:
                if tmp:
                    tmp.unlink(missing_ok=True)
            self.keys = pending
            self.install_keys()
            win.destroy()
        def reset():
            pending.update(DEFAULT_KEYS)
            refresh()
        buttons = ttk.Frame(win,padding=8)
        buttons.pack(fill="x")
        edit_button = ttk.Button(buttons,text="Change shortcut",command=edit)
        edit_button.pack(side="left")
        self.shortcut_hint(edit_button, "Return")
        ttk.Button(buttons,text="Restore defaults",command=reset).pack(side="left",padx=4)
        ttk.Button(buttons,text="Save",command=save).pack(side="right")
        table.bind("<Double-1>",edit)
        table.bind("<Return>",edit)

    def settings(self):
        return dict(page=list(self.page), margins=list(self.margins), guides=list(self.page_anchors),
                    count=self.anchor_count.get(), corners=self.corners.get(), edges=self.edges.get(),
                    exceed=self.exceed.get(), styles=copy.deepcopy(self.styles), state_order=self.state_order.copy())

    @staticmethod
    def validate_settings(raw):
        values = dict(page=list(PAGE), margins=[10]*4, guides=[3,3], count=1,
                      corners=True, edges=True, exceed=False) | raw
        for key,length in (("page",2),("margins",4),("guides",2)):
            nums = values[key]
            if len(nums)!=length or not all(isinstance(v,(float,int)) and math.isfinite(v) and v>=0 for v in nums):
                raise ValueError("Invalid "+key)
        w,h = values["page"]
        l,t,r,b = values["margins"]
        if l+r>=w or t+b>=h:
            raise ValueError("Margins must leave room inside the page.")
        if any(type(v)!=int or not 0<=v<=100 for v in values["guides"]):
            raise ValueError("Use 0 to 100 page anchors per axis.")
        if type(values["count"])!=int or not 1<=values["count"]<=100:
            raise ValueError("Use 1 to 100 anchors per edge.")
        styles = values.setdefault("styles", {})
        order = values.setdefault("state_order", [])
        if not isinstance(order, list) or any(not isinstance(k, str) for k in order) or len(set(order)) != len(order):
            raise ValueError("Invalid state order")
        if not isinstance(styles, dict):
            raise ValueError("Invalid named styles")
        for name, fields in styles.items():
            if not name.strip() or not isinstance(fields, dict) or not LEGACY_FIELDS <= set(fields) <= set(STYLE_FIELDS):
                raise ValueError("Invalid named style")
            if any(not isinstance(fields[k], (int,float)) or not 0 < fields[k] <= 1000
                   for k in ("w","h") if k in fields):
                raise ValueError("Invalid style dimensions")
            count = fields.get("edge_count")
            if count is not None and (type(count) != int or not 1 <= count <= 100):
                raise ValueError("Invalid style anchor count")
            if any(k in fields and fields[k] not in options for k, options in (
                    ("horizontal", ("Left","Centre","Right")), ("vertical", ("Top","Middle","Bottom")),
                    ("syntax", ("Plain text","LaTeX maths")))):
                raise ValueError("Invalid style text options")
            if fields["shape"] not in ("Rectangle","Circle","Triangle","Diamond"):
                raise ValueError("Invalid style shape")
            if fields["font"] not in FONT or any(not isinstance(fields[k], (float,int))
                    or not 0 < fields[k] <= 1000 for k in ("size","thick")):
                raise ValueError("Invalid style font or size")
            if any(not re.fullmatch(r"#[0-9a-fA-F]{6}", fields[k]) for k in ("line","fill","colour")):
                raise ValueError("Invalid style colour")
        return values

    def load_settings(self,values):
        self.styles = copy.deepcopy(values["styles"])
        self.state_order = values["state_order"].copy()
        self.page = tuple(values["page"])
        self.margins = tuple(values["margins"])
        self.page_anchors = tuple(values["guides"])
        self.anchor_count.set(values["count"])
        for key in ("corners","edges","exceed"):
            getattr(self,key).set(values[key])
        self.anchor_menu.entryconfigure(2,label=f"# edges: {self.anchor_count.get()}")

    def configure_page(self,name):
        key,labels = {"Canvas":("page",("Width","Height")),
                      "Margins":("margins",("Left","Top","Right","Bottom")),
                      "Page anchors":("guides",("Horizontal","Vertical"))}[name]
        win = tk.Toplevel(self.root)
        win.title(name)
        win.transient(self.root)
        fields=[]
        for row,(label,val) in enumerate(zip(labels,self.settings()[key])):
            ttk.Label(win,text=label+(" (mm)" if key!="guides" else "")).grid(row=row,column=0,padx=6,pady=4)
            entry=ttk.Entry(win,width=12)
            entry.insert(0,str(val))
            entry.grid(row=row,column=1,padx=6,pady=4)
            fields.append(entry)
        def accept(event=None):
            try:
                cast = int if key=="guides" else float
                settings = self.validate_settings(self.settings() | {key:[cast(f.get()) for f in fields]})
            except ValueError as err:
                messagebox.showerror(name,str(err),parent=win)
                return
            self.load_settings(settings)
            win.destroy()
            if key=="page":
                self.fit()
            else:
                self.draw()
        apply_button = ttk.Button(win,text="Apply",command=accept)
        apply_button.grid(row=len(fields),columnspan=2,pady=5)
        self.shortcut_hint(apply_button, "Return")
        win.bind("<Return>",accept)
        win.grab_set()
        fields[0].focus_set()

    def adjust_count(self,delta):
        count = max(1,min(100,self.anchor_count.get()+delta))
        self.anchor_count.set(count)
        self.anchor_menu.entryconfigure(2,label=f"# edges: {count}")
        self.draw()

    def ports_for(self,n):
        return available_ports(n,n.get("edge_count",self.anchor_count.get()),self.corners.get(),self.edges.get())

    def new(self):
        if not self.leave():
            return
        self.clear_draft()
        self.scene,self.saved,self.path,self.drag = {},{},None,None
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.load_settings(self.validate_settings({}))
        self.saved_settings = self.settings()
        self.choose_tool("select")
        self.reset_view()

    def select_all(self):
        self.select(self.scene)
        self.canvas.focus_set()
        self.inspector()
        self.draw()

    def content_box(self):
        l,t,r,b = self.margins
        return l,t,self.page[0]-r,self.page[1]-b

    def limit_point(self,p):
        l,t,r,b = (0,0,*self.page) if self.exceed.get() else self.content_box()
        return max(l,min(r,p[0])),max(t,min(b,p[1]))

    def selection_box(self,ids,painted=False):
        bounds = self.painted_bounds if painted else self.bounds
        boxes=[bounds(self.scene[k],self.scene) for k in ids]
        return tuple(fn(b[i] for b in boxes) for i,fn in enumerate((min,min,max,max)))

    def painted_bounds(self,e,scene):
        l,t,r,b=self.bounds(e,scene)
        pad=e["thick"]/2
        box=(l-pad,t-pad,r+pad,b+pad)
        if not e["label"]:
            return box
        angle=0
        if e["kind"]=="node":
            pos,align=node_label(e)
        else:
            curved,pts=route_points(e,scene)
            pos,a,z=arrow_label(e,curved,pts)
            angle=label_angle(e,a,z)
            align="center"
        # Measure at a fixed scale so zoom never changes project geometry.
        scale=4
        px=max(1,round(e["size"]*25.4/72.27*scale))
        w=h=None
        if e["syntax"]=="LaTeX maths":
            try:
                w,h=math_image(math_source(e),px,e["colour"],round(angle,1),e["font"]).size
            except (ValueError,ImportError,RuntimeError,OSError):
                pass
        if w is None:
            f=tkfont.Font(root=self.root,family=FONT[e["font"]][0],size=-px)
            lines=plain_text(e["label"]).split("\n")
            w=max(f.measure(line) for line in lines)
            h=len(lines)*f.metrics("linespace")
            c,s=abs(math.cos(math.radians(angle))),abs(math.sin(math.radians(angle)))
            w,h=c*w+s*h,s*w+c*h
        w,h=w/scale,h/scale
        x,y=pos
        if align=="center":
            align=""
        x-=0 if "w" in align else w if "e" in align else w/2
        y-=0 if "n" in align else h if "s" in align else h/2
        return min(box[0],x),min(box[1],y),max(box[2],x+w),max(box[3],y+h)

    def constrain(self,ids):
        if self.exceed.get() or not ids:
            return True
        l,t,r,b = self.content_box()
        x,y,u,v = self.selection_box(ids,painted=True)
        if u-x>r-l+1e-8 or v-y>b-t+1e-8:
            return False
        dx = max(l-x,min(0,r-u))
        dy = max(t-y,min(0,b-v))
        if dx or dy:
            for uid in ids:
                self.translate(self.scene[uid],dx,dy)
        return True

    def within_margins(self,ids):
        if self.exceed.get():
            return True
        affected = set(ids)
        affected.update(k for k,e in self.scene.items() if e["kind"]=="arrow" and
                        any(e[key].get("node") in ids for key in ("start","end")))
        if not affected:
            return True
        x,y,u,v = self.selection_box(affected,painted=True)
        l,t,r,b = self.content_box()
        return l-1e-7<=x and t-1e-7<=y and u<=r+1e-7 and v<=b+1e-7

    def place_node(self,p,bypass=False):
        self.checkpoint()
        self.add(self.defaults["node"] | dict(x=p[0],y=p[1]))
        self.snap(self.selection,bypass)
        if not self.constrain(self.selection):
            del self.scene[self.selected]
            self.select(())
            self.status.set("The node is too large for the margins.")
        else:
            self.suggest_incoming(self.selected)
        self.guides.clear()
        self.inspector(focus_label=bool(self.selected))
        self.draw()

    def resize_group(self,corner,data,p,proportional):
        box,originals = data
        left,top,right,bottom = box
        ox = right if corner in (0,3) else left
        oy = bottom if corner in (0,1) else top
        width,height = right-left,bottom-top
        sx = max(.01,(p[0]-ox)*(1 if ox==left else -1)/width) if width else 1.
        sy = max(.01,(p[1]-oy)*(1 if oy==top else -1)/height) if height else 1.
        if proportional:
            sx=sy=max(sx,sy)
        def transform(pt):
            return [ox+(pt[0]-ox)*sx,oy+(pt[1]-oy)*sy]
        for uid,original in originals.items():
            e=self.scene[uid]=copy.deepcopy(original)
            if e["kind"]=="node":
                e["x"],e["y"]=transform((e["x"],e["y"]))
                e["w"]*=sx
                e["h"]*=sy
            else:
                for key in ("start","end"):
                    if "xy" in e[key]:
                        e[key]["xy"]=transform(e[key]["xy"])
                if "elbows" in e:
                    e["elbows"]=[transform(pt) for pt in e["elbows"]]
                e["bend"]*=math.sqrt(sx*sy)
                if "loop_depth" in e:
                    e["loop_depth"]*=math.sqrt(sx*sy)
                if "label_offset" in e:
                    dx,dy=e["label_offset"]
                    e["label_offset"]=[dx*sx,dy*sy]

    def fit(self, event=None):
        width = event.width if event else self.canvas.winfo_width()
        height = event.height if event else self.canvas.winfo_height()
        self.scale = self.zoom*max(.1, min((width-40)/self.page[0], (height-32)/self.page[1]))
        self.origin = ((width-self.page[0]*self.scale)/2, (height-self.page[1]*self.scale)/2)
        self.draw()

    def wheel(self, ev):
        direction = 1 if getattr(ev,"num",None)==4 or getattr(ev,"delta",0)>0 else -1
        factor = min(8.,max(.4,self.zoom*1.2**direction))/self.zoom
        self.zoom *= factor
        self.scale *= factor
        self.origin = tuple(v+(o-v)*factor for v,o in zip((ev.x,ev.y),self.origin))
        self.draw()
        self.status.set(f"Zoom {self.zoom:.0%} · Middle-drag to pan.")
        return "break"

    def start_pan(self, ev):
        self.pan = ev.x, ev.y, self.origin
        self.drag = ("pan", None)
        return "break"

    def set_curve(self):
        value = simpledialog.askfloat("Markov chain", "Curve magnitude (mm)",
                                      initialvalue=self.curve_mm, minvalue=0, maxvalue=1000,
                                      parent=self.root)
        if value is not None:
            self.curve_mm = value

    def change_markov_mode(self):
        self.clear_suggestions()
        self.inspector()

    def drawing_defaults(self, kind):
        if kind == "arrow" and not self.mc_mode.get():
            return self.last_arrow
        return self.defaults.get(kind)

    def clear_suggestions(self):
        self.suggestions.clear()
        self.draw()

    def suggest_incoming(self, uid):
        self.suggestions.clear()
        if not self.mc_mode.get():
            return
        node = self.scene[uid]
        nodes = {k: n for k, n in self.scene.items() if n["kind"] == "node"}
        tolerance = 6 / self.scale
        # Use the closest neighbour on each aligned side of the placed node.
        neighbours = {}
        for k, n in nodes.items():
            if k == uid:
                continue
            dx, dy = node["x"] - n["x"], node["y"] - n["y"]
            for along, across, axis in ((dx, dy, "x"), (dy, dx, "y")):
                if abs(across) <= tolerance and abs(along) > tolerance:
                    side = axis, along > 0
                    if side not in neighbours or abs(along) < neighbours[side][0]:
                        neighbours[side] = abs(along), k
        for _, neighbour in neighbours.values():
            n = nodes[neighbour]
            dx, dy = node["x"] - n["x"], node["y"] - n["y"]
            for edge in self.scene.values():
                if edge["kind"] != "arrow" or edge["end"].get("node") != neighbour:
                    continue
                candidate = copy.deepcopy(edge)
                candidate["end"]["node"] = uid
                start = candidate["start"]
                if start.get("node") == neighbour:
                    start["node"] = uid
                elif "node" in start:
                    source = nodes[start["node"]]
                    target = source["x"] + dx, source["y"] + dy
                    nearest = min(nodes, key=lambda k: math.dist(target, (nodes[k]["x"], nodes[k]["y"])))
                    if math.dist(target, (nodes[nearest]["x"], nodes[nearest]["y"])) <= tolerance:
                        start["node"] = nearest
                    else:
                        # Continue the chain even when the new spacing changes.
                        start["node"] = neighbour
                else:
                    x, y = start["xy"]
                    start["xy"] = [x + dx, y + dy]
                if candidate not in self.suggestions.values():
                    self.suggestions["preview:" + uuid4().hex] = candidate
        if self.suggestions:
            self.status.set("Click a faded arrow to accept it. Esc dismisses suggestions.")

    def reset_view(self):
        self.zoom = 1.
        self.fit()

    def pan_view(self,ev):
        x,y,origin = self.pan
        self.origin = origin[0]+ev.x-x,origin[1]+ev.y-y
        self.draw()

    def select(self, ids):
        self.selection = set(ids)
        self.selected = next(iter(self.selection)) if len(self.selection)==1 else None

    def screen(self, p):
        return tuple(v*self.scale+o for v, o in zip(p, self.origin))

    def model(self, x, y):
        return tuple((v-o)/self.scale for v, o in zip((x,y), self.origin))

    def inside(self, p):
        return all(0 <= v <= bound for v, bound in zip(p, self.page))

    def checkpoint(self):
        self.undo_stack.append(copy.deepcopy((self.scene, self.styles, self.state_order)))
        del self.undo_stack[:-100]
        self.redo_stack.clear()

    def history(self, redo):
        src, dst = (self.redo_stack,self.undo_stack) if redo else (self.undo_stack,self.redo_stack)
        if src:
            self.suggestions.clear()
            dst.append((self.scene, self.styles, self.state_order))
            self.scene, self.styles, self.state_order = src.pop()
            self.drag = None
            self.select(())
            self.inspector()
            self.draw()

    def choose_tool(self, value):
        self.tool.set(value)
        self.change_tool()

    def change_tool(self):
        self.arrow_origin = None
        self.suggestions.clear()
        self.select(())
        self.inspector()
        self.draw()
        self.canvas.focus_set()
        self.status.set({"select":"Drag a box to select. Use Help → Keymap for selection and snapping shortcuts.",
                         "node":"Click to place a node. Drag its body to move or a corner to resize.",
                         "arrow":"Drag to draw an arrow. Drag its handles to adjust the endpoints."}[self.tool.get()])

    def inspector(self, focus_label=False):
        self.apply_button.configure(state="disabled", command="")
        self.property_controls = []
        self.label_entry = None
        for child in self.props.winfo_children():
            child.destroy()
        if len(self.selection)>1:
            ttk.Label(self.props,text=f"{len(self.selection)} elements selected").pack(anchor="w")
            for axis, names in enumerate((("Left", "Centre X", "Right"), ("Top", "Centre Y", "Bottom"))):
                bar = ttk.Frame(self.props)
                bar.pack(fill="x", pady=2)
                for position, title in enumerate(names):
                    ttk.Button(bar, text=title, width=6, command=lambda a=axis,p=position:
                               self.align_nodes(a,p)).pack(side="left", expand=True, fill="x")
            for axis,title in enumerate(("Horizontal gaps","Vertical gaps")):
                ttk.Button(self.props,text="Distribute · "+title,command=lambda i=axis:self.distribute(i)).pack(fill="x",pady=3)
            return
        e = self.scene.get(self.selected) or self.drawing_defaults(self.tool.get())
        if not e:
            ttk.Label(self.props, text="Select an element to edit its properties.", wraplength=210).pack(anchor="w")
            return
        kind = e["kind"]
        self.props.columnconfigure(0, weight=1)
        fields, values, controls = [], {}, []
        text_row = ttk.Frame(self.props)
        text_row.grid(sticky="ew")
        ttk.Label(text_row, text="Text").pack(anchor="w")
        label = tk.StringVar(value=e["label"])
        entry = self.label_entry = ttk.Entry(text_row, textvariable=label)
        entry.pack(fill="x", pady=(2, 4))
        initial = True
        def label_changed(*_):
            nonlocal initial
            if self.selected and initial:
                self.checkpoint()
                initial = False
            e["label"] = label.get()
            self.draw()
        label.trace_add("write", label_changed)
        controls.append(entry)
        maths = tk.BooleanVar(value=e["syntax"] == "LaTeX maths")
        def toggle_maths():
            if self.selected:
                self.checkpoint()
            e["syntax"] = "LaTeX maths" if maths.get() else "Plain text"
            if kind == "node":
                self.propagate_style(e)
            self.draw()
        toggle = ttk.Checkbutton(text_row, text="LaTeX maths", variable=maths, command=toggle_maths)
        toggle.pack(anchor="w", pady=(0, 4))
        controls.append(toggle)
        if e.get("style"):
            ttk.Label(text_row, text="Style · " + e["style"], wraplength=220).pack(anchor="w")

        def section(parent, title, path, expanded=False):
            key = (kind, path)
            opened = self.folds.setdefault(key, expanded)
            group = ttk.Frame(parent)
            group.grid(sticky="ew")
            group.columnconfigure(0, weight=1)
            header = ttk.Button(group, takefocus=True)
            header.grid(row=0, column=0, sticky="ew", pady=(3, 0))
            body = ttk.Frame(group, padding=(8, 2, 0, 2))
            body.grid(row=1, column=0, sticky="ew")
            body.columnconfigure(0, weight=1)
            def show(opened):
                self.folds[key] = opened
                header.configure(text=("▾  " if opened else "▸  ") + title)
                if opened:
                    body.grid()
                else:
                    body.grid_remove()
            header.configure(command=lambda: show(not self.folds[key]))
            show(opened)
            return body

        def field(parent, key, title, typ):
            row = ttk.Frame(parent)
            row.grid(sticky="ew", pady=2)
            row.columnconfigure(1, weight=1)
            ttk.Label(row, text=title).grid(row=0,column=0,sticky="w",padx=(0,6))
            var = values[key] = tk.StringVar(value=e[key])
            fields.append((key, title, typ))
            if isinstance(typ, list):
                w = ttk.Combobox(row,textvariable=var,values=typ,state="readonly",width=11)
            elif typ == "colour":
                w = tk.Button(row,textvariable=var,width=9,bg=var.get())
                def choose():
                    colour = colorchooser.askcolor(var.get(), parent=self.root)[1]
                    if colour:
                        var.set(colour)
                        w.configure(bg=colour)
                w.configure(command=choose)
            else:
                w = ttk.Entry(row,textvariable=var,width=10)
            w.grid(row=0,column=1,sticky="ew")
            controls.append(w)
            return row

        if kind == "node":
            shape = section(self.props, "Shape", "shape", True)
            field(shape,"shape","Shape",["Circle","Triangle","Rectangle","Diamond"])
            field(shape,"w","Width (mm)",float)
            field(shape,"h","Height (mm)",float)
            design = section(self.props,"Design","design")
            paint = section(design,"Shape","design/shape",True)
            field(paint,"fill","Fill","colour")
            field(paint,"line","Line colour","colour")
            field(paint,"thick","Stroke (mm)",float)
            text = section(design,"Text","design/text",True)
            field(text,"font","Font",list(FONT))
            field(text,"size","Font size (pt)",float)
            field(text,"colour","Text colour","colour")
            field(text,"horizontal","Position",["Left","Centre","Right"])
            field(text,"vertical","Height",["Top","Middle","Bottom"])
        else:
            connector = section(self.props,"Connector","connector",True)
            routes = ["Direct","Elbow H-V","Elbow V-H","Custom"]
            if e.get("route")=="Self-loop" or any("node" in e.get(k,{}) for k in ("start","end")):
                routes.append("Self-loop")
            field(connector,"route","Connector",routes)
            curve = field(connector,"bend","Curve (mm)",float)
            def show_curve(*_):
                if values["route"].get()=="Direct":
                    curve.grid()
                else:
                    curve.grid_remove()
            values["route"].trace_add("write",show_curve)
            show_curve()
            text = section(self.props,"Label","label")
            field(text,"align","Angle",["Along arrow","Vertical","Horizontal"])
            field(text,"font","Font",list(FONT))
            field(text,"size","Font size (pt)",float)
            field(text,"colour","Text colour","colour")
            line = section(self.props,"Line","line")
            field(line,"line","Colour","colour")
            field(line,"thick","Stroke (mm)",float)
        def apply(event=None):
            edits = {"label": label.get(), "syntax": e["syntax"]}
            try:
                for key,_,typ in fields:
                    if key=="bend" and values["route"].get()!="Direct":
                        continue
                    val = values[key].get()
                    if typ is float:
                        val = float(val)
                        if not math.isfinite(val) or abs(val)>1000 or (key!="bend" and val<=0):
                            raise ValueError
                    edits[key] = val
            except ValueError:
                messagebox.showerror("Invalid size","Enter positive sizes up to 1000. Curve may also be negative or zero.")
                return
            if edits.get("shape")=="Circle" and e.get("shape")!="Circle" and edits["h"]==e["h"]:
                edits["h"] = edits["w"]
            if edits.get("shape")=="Triangle" and e.get("shape")!="Triangle" and edits["h"]==e["h"]:
                edits["h"] = edits["w"]*math.sqrt(3)/2
            if self.selected:
                self.checkpoint()
            if edits.get("route")=="Self-loop" and e.get("route")!="Self-loop":
                make_loop(e,next(end for end in (e["start"],e["end"]) if "node" in end))
            e.update(edits)
            if e["kind"] == "node":
                self.propagate_style(e)
                self.defaults["node"].update(edits)
            elif not self.mc_mode.get():
                style = edits.copy()
                if style["route"] == "Self-loop":
                    del style["route"]
                self.last_arrow.update(style)
                if not self.selected:
                    self.defaults["arrow"].update(style)
            self.canvas.focus_set()
            self.inspector()
            self.draw()
        self.apply_button.configure(command=apply, state="normal")
        controls.append(self.apply_button)
        self.property_controls = controls
        self.apply_properties = apply
        for widget in controls:
            widget.configure(takefocus=True)
            self.tag_keys(widget)
        if focus_label:
            self.inspector_view.yview_moveto(0)
            entry.focus_set()
            entry.selection_range(0, "end")
            entry.icursor("end")

    @staticmethod
    def delete_word(entry, backwards):
        if entry.selection_present():
            entry.delete("sel.first", "sel.last")
        else:
            cursor = entry.index("insert")
            value = entry.get()
            fragment = value[:cursor][::-1] if backwards else value[cursor:]
            match = re.match(r"\s*(?:\w+|[^\w\s]+)?", fragment)
            length = len(match.group())
            if backwards:
                entry.delete(cursor - length, cursor)
            else:
                entry.delete(cursor, cursor + length)
        return "break"

    def draw(self):
        cv = self.canvas
        cv.delete("all")
        self.images.clear()
        dark = self.dark_page.get()
        paper = self.dark_page_colour("white") if dark else "white"
        selection_ink = "#76b9ff" if dark else BLUE
        cv.create_rectangle(*self.screen((0,0)), *self.screen(self.page), fill=paper,
                            outline="#697079" if dark else "#afbac1")
        left,top,right,bottom = self.content_box()
        cv.create_rectangle(*self.screen((left,top)),*self.screen((right,bottom)),
                            outline="#77ae89" if dark else "#419458", dash=(5,3))
        for uid,e in sorted((self.scene | self.suggestions).items(),key=lambda item:item[1]["kind"]=="node"):
            if dark:
                e = e | {k: self.dark_page_colour(e[k]) for k in ("fill", "line", "colour") if k in e}
            if uid in self.suggestions:
                def faded(colour):
                    channels = zip(self.root.winfo_rgb(colour), self.root.winfo_rgb(paper))
                    return "#" + "".join(f"{round((a + b) / 514):02x}" for a, b in channels)
                e = e | {"line": faded(e["line"]), "colour": faded(e["colour"])}
            width = max(1,e["thick"]*self.scale)
            angle = 0
            if e["kind"]=="node":
                poly = outline(e)
                pos = (e["x"],e["y"])
                if e["shape"]=="Circle":
                    cv.create_oval(*self.screen(poly[0]),*self.screen(poly[2]),fill=e["fill"],
                                   outline=e["line"],width=width,tags=(uid,))
                else:
                    cv.create_polygon(*[self.screen(p) for p in poly],fill=e["fill"],outline=e["line"],
                                      width=width,tags=(uid,))
                pos,text_anchor = node_label(e)
            else:
                curved,pts = route_points(e,self.scene)
                samples = [bezier(pts,t/40) for t in range(41)] if curved else pts
                dash, head, _ = ARROW_STYLES.get(e.get("arrow_style"), ARROW_STYLES["Solid"])
                cv.create_line(*[self.screen(p) for p in samples],fill=e["line"],width=width,arrow=head,dash=dash,tags=(uid,))
                pos,a,b = arrow_label(e,curved,pts)
                angle = label_angle(e,a,b)
                text_anchor = "center"
            if e["label"]:
                pixels = max(1,round(e["size"]*25.4/72.27*self.scale))
                txt = None
                if e.get("syntax")=="LaTeX maths":
                    try:
                        from PIL import ImageTk
                        img = ImageTk.PhotoImage(math_image(math_source(e),pixels,e["colour"],round(angle,1),e["font"]))
                        self.images.append(img)
                        txt = cv.create_image(*self.screen(pos),image=img,anchor=text_anchor,tags=(uid,))
                    except (ImportError, ValueError, RuntimeError, OSError):
                        self.status.set("Maths source shown. Preview needs Matplotlib, Pillow and a supported expression.")
                if txt is None:
                    txt = cv.create_text(*self.screen(pos),text=(plain_text(e["label"]) if e["syntax"]=="Plain text" else e["label"]),angle=angle,anchor=text_anchor,fill=e["colour"],
                                         font=(FONT[e["font"]][0],-pixels),tags=(uid,))
                if e["kind"]=="arrow":
                    bg = cv.create_rectangle(*cv.bbox(txt),fill=paper,outline="",tags=(uid,),
                                             stipple="gray50" if uid in self.suggestions else "")
                    cv.tag_lower(bg,txt)
                    if uid==self.selected:
                        cv.itemconfigure(txt,tags=("handle:offset",uid))
        for i,v in self.guides:
            a,b = ((v,0),(v,self.page[1])) if i==0 else ((0,v),(self.page[0],v))
            cv.create_line(*self.screen(a),*self.screen(b),fill="#3784ba",dash=(4,4))
        if len(self.selection)>1:
            l,t,r,b=self.selection_box(self.selection)
            cv.create_rectangle(*self.screen((l,t)),*self.screen((r,b)),outline=selection_ink,dash=(4,3))
            for i,p in enumerate(((l,t),(r,t),(r,b),(l,b))):
                x,y=self.screen(p)
                cv.create_rectangle(x-5,y-5,x+5,y+5,fill=selection_ink,tags=(f"handle:group{i}","group_handles"))
            for uid in self.selection:
                box=cv.bbox(uid)
                if box:
                    cv.create_rectangle(*box,outline=selection_ink,dash=(3,2))
        e = self.scene.get(self.selected)
        loop_node = (e["start"].get("node") if e and e.get("route") == "Self-loop" else None)
        for uid, node in self.scene.items():
            if node["kind"] == "node" and (self.tool.get() == "arrow" or uid in self.selection or uid == loop_node):
                for port in self.ports_for(node):
                    location = anchor(node,port)
                    x, y = self.screen(location)
                    cv.create_oval(x-2,y-2,x+2,y+2,fill=paper,outline=selection_ink,tags=(uid,))
        if e:
            if e["kind"]=="node":
                x,y,w,h=(e[k] for k in ("x","y","w","h"))
                handles=[(str(i),(x+sx*w/2,y+sy*h/2)) for i,(sx,sy) in enumerate(
                    [(-1,-1),(1,-1),(1,1),(-1,1)])]
            elif loop_node:
                _, pts = route_points(e,self.scene)
                handles = [("rotate", bezier(pts,.5))]
            else:
                handles=[(key,point(e[key],self.scene)) for key in ("start","end")]
            if e["kind"]=="arrow":
                curved,pts=route_points(e,self.scene)
                if e.get("route")=="Custom":
                    handles.extend((f"elbow{i}",pt) for i,pt in enumerate(e.get("elbows",[])))
                if e["label"]:
                    location=path_label(curved,pts,e.get("label_t",.5))[0]
                    # Use a distinct handle just below the path, clear of the loop rotation handle.
                    handles.append(("label",(location[0],location[1]+10/self.scale)))
            for key,p in handles:
                x,y=self.screen(p)
                cv.create_rectangle(x-4,y-4,x+4,y+4,fill="#ffdf8a" if key=="label" else paper,outline=selection_ink,width=2,tags=("handle:"+key,))

        cv.tag_raise("group_handles")
        if self.matrix_win is not None:
            for uid in self.selection:
                if self.scene[uid]["kind"] == "arrow":
                    for item in cv.find_withtag(uid):
                        if cv.type(item) == "line":
                            cv.itemconfigure(item, fill="#ec872b", width=max(3, self.scene[uid]["thick"]*self.scale))
            self.refresh_matrix()

    def hit(self,x,y):
        for item in reversed(self.canvas.find_overlapping(x-3,y-3,x+3,y+3)):
            for tag in self.canvas.gettags(item):
                if tag in self.scene or tag in self.suggestions or tag.startswith("handle:"):
                    return tag
        return None

    def endpoint(self,p,shift):
        if not shift:
            for uid,n in reversed(self.scene.items()):
                if n["kind"]!="node":
                    continue
                options = self.ports_for(n)
                if not options:
                    continue
                port = min(options,key=lambda port:math.dist(p,anchor(n,port)))
                if (abs(p[0]-n["x"])<=n["w"]/2 and abs(p[1]-n["y"])<=n["h"]/2
                    or math.dist(p,anchor(n,port))*self.scale<=10):
                    return {"node":uid,"port":port}
        return {"xy":list(p)}

    def add(self,e):
        self.selected=uuid4().hex
        self.scene[self.selected]=e
        self.select([self.selected])

    @staticmethod
    def bounds(e, scene):
        if e["kind"]=="node":
            x,y,w,h = (e[k] for k in ("x","y","w","h"))
            return x-w/2,y-h/2,x+w/2,y+h/2
        curved,pts = route_points(e,scene)
        if curved:
            pts = [bezier(pts,t/40) for t in range(41)]
        xs,ys = zip(*pts)
        return min(xs),min(ys),max(xs),max(ys)

    @staticmethod
    def translate(e,dx,dy):
        if e["kind"]=="node":
            e["x"]+=dx
            e["y"]+=dy
        else:
            if "elbows" in e:
                e["elbows"]=[[x+dx,y+dy] for x,y in e["elbows"]]
            for key in ("start","end"):
                if "xy" in e[key]:
                    x,y=e[key]["xy"]
                    e[key]["xy"]=[x+dx,y+dy]

    def snap(self, ids, bypass):
        self.guides.clear()
        if bypass or not ids:
            return
        # Anchored arrows follow their nodes. Their changing bounds are not alignment targets.
        def independent(e):
            return e["kind"]=="node" or not any("node" in e[k] for k in ("start","end"))
        bounds=[self.bounds(self.scene[k],self.scene) for k in ids if independent(self.scene[k])]
        if not bounds:
            return
        others=[self.bounds(e,self.scene) for k,e in self.scene.items() if k not in ids and
                (e["kind"]=="node" or not any(e[q].get("node") in ids for q in ("start","end")))]
        offsets=[]
        for axis,length in enumerate(self.page):
            lo=min(b[axis] for b in bounds)
            hi=max(b[axis+2] for b in bounds)
            mid=(lo+hi)/2
            count = self.page_anchors[axis]
            targets = [length*j/(count+1) for j in range(1,count+1)]
            region = self.content_box()
            pairs = [(region[axis]-lo,region[axis]),(region[axis+2]-hi,region[axis+2])]
            pairs.extend((v-mid,v) for v in targets)
            if len(ids)==1 and self.scene[next(iter(ids))]["kind"]=="node":
                other_axis = 1-axis
                cross = (bounds[0][other_axis]+bounds[0][other_axis+2])/2
                aligned = sorted((self.bounds(n,self.scene) for k,n in self.scene.items()
                                  if k not in ids and n["kind"]=="node" and
                                  abs(n[("x","y")[other_axis]]-cross)*self.scale<=6),key=lambda b:b[axis])
                for first,second in zip(aligned,aligned[1:]):
                    gap = second[axis]-first[axis+2]
                    if gap >= 0:
                        for delta in (first[axis]-gap-hi,second[axis+2]+gap-lo,
                                      (first[axis+2]+second[axis])/2-mid):
                            pairs.append((delta,mid+delta))
            for box in others:
                low,high=box[axis],box[axis+2]
                for a,b in [(mid,(low+high)/2),(lo,low),(hi,high),(lo,high),(hi,low)]:
                    pairs.append((b-a,b))
            delta,target=min(pairs,key=lambda pair:abs(pair[0]))
            if abs(delta)*self.scale<=6:
                self.guides.append((axis,target))
                offsets.append(delta)
            else:
                offsets.append(0.)
        for k in ids:
            self.translate(self.scene[k],*offsets)

    def distribute(self,axis):
        entries=[]
        for uid in self.selection:
            e=self.scene[uid]
            if e["kind"]=="arrow" and any("node" in e[k] for k in ("start","end")):
                continue
            b=self.bounds(e,self.scene)
            entries.append((b[axis],b[axis+2],uid))
        if len(entries)<3:
            self.status.set("Select at least three nodes or free arrows to distribute.")
            return
        entries.sort()
        gap=(entries[-1][1]-entries[0][0]-sum(b-a for a,b,k in entries))/(len(entries)-1)
        self.checkpoint()
        cursor=entries[0][1]+gap
        for a,b,uid in entries[1:-1]:
            delta=cursor-a
            self.translate(self.scene[uid],delta if axis==0 else 0,delta if axis==1 else 0)
            cursor+=b-a+gap
        self.draw()

    def press(self,ev):
        self.canvas.focus_set()
        p=self.model(ev.x,ev.y)
        mode=self.tool.get()
        select_modifier = ev.state & MODS[self.keys["Select / toggle selection"]]
        temporary_select = bool(select_modifier) and mode != "select"
        if temporary_select:
            mode = "select"
        hit=self.hit(ev.x,ev.y)
        if hit and (hit in self.selection or hit.startswith("handle:")):
            mode = "select"
        if mode!="select" and not self.inside(p):
            return
        if hit in self.suggestions and temporary_select:
            hit = None
        if hit in self.suggestions:
            self.checkpoint()
            self.add(self.suggestions.pop(hit))
            if not self.within_margins(self.selection):
                del self.scene[self.selected]
                self.select(())
                self.status.set("The suggested arrow would cross a margin.")
            self.inspector(focus_label=bool(self.selected))
            self.draw()
            return
        self.suggestions.clear()
        if mode=="node":
            self.drag=("nodeclick",(ev.x,ev.y))
            return
        elif mode=="arrow":
            self.checkpoint()
            start = getattr(self,"arrow_origin",None)
            self.arrow_origin = None
            end=self.endpoint(self.limit_point(start if start is not None else p),ev.state & MODS[self.keys["Bypass snap / resize proportionally"]])
            self.add(self.drawing_defaults("arrow") | dict(start=end,end=end))
            self.drag=("newarrow",p)
        elif hit and hit.startswith("handle:group"):
            self.checkpoint()
            originals={k:copy.deepcopy(self.scene[k]) for k in self.selection}
            self.drag=(hit.split(":")[1],(self.selection_box(self.selection),originals))
        elif select_modifier and not temporary_select and hit:
            uid=self.selected if hit.startswith("handle:") else hit
            self.select(self.selection ^ {uid})
            self.drag=None
        elif hit and hit.startswith("handle:"):
            self.checkpoint()
            self.drag=(hit.split(":")[1],copy.deepcopy(self.scene[self.selected]))
        else:
            if hit:
                if hit not in self.selection:
                    self.select([hit])
                self.drag=("pending",p)
            else:
                baseline=self.selection.copy() if select_modifier and not temporary_select else set()
                self.select(baseline)
                self.drag=("marquee",(ev.x,ev.y,baseline))
        focus = self.drag is None and self.selected
        self.inspector(focus_label=focus)
        self.draw()

    def motion(self,ev):
        if not self.drag:
            return
        if self.drag[0]=="nodeclick":
            if math.dist((ev.x,ev.y),self.drag[1]) >= 4:
                self.drag=None
            return
        if self.drag[0]=="pan":
            self.pan_view(ev)
            return
        if self.drag[0]=="marquee":
            x,y,baseline=self.drag[1]
            left,right=sorted((x,ev.x))
            top,bottom=sorted((y,ev.y))
            enclosed=self.canvas.find_enclosed(left,top,right,bottom)
            candidates={tag for item in enclosed for tag in self.canvas.gettags(item) if tag in self.scene}
            ids=set()
            for uid in candidates:
                l,t,r,b=self.canvas.bbox(uid)
                if left<=l and t>=top and r<=right and b<=bottom:
                    ids.add(uid)
            self.select(baseline | ids)
            self.draw()
            self.canvas.create_rectangle(left,top,right,bottom,outline=BLUE,dash=(4,3))
            return
        e=self.scene.get(self.selected)
        p=self.limit_point(self.model(ev.x,ev.y))
        key,data=self.drag
        if key=="pending":
            if math.dist(p,data)*self.scale<3:
                return
            self.checkpoint()
            key="move"
            data=(data,{uid:copy.deepcopy(self.scene[uid]) for uid in self.selection})
            self.drag=(key,data)
        previous={k:copy.deepcopy(self.scene[k]) for k in self.selection}
        if key.startswith("group"):
            self.resize_group(int(key[5:]),data,p,ev.state & MODS[self.keys["Bypass snap / resize proportionally"]])
        elif key=="label":
            curved,pts=route_points(e,self.scene)
            e["label_t"]=nearest_path((p[0],p[1]-10/self.scale),curved,pts)[0]
        elif key=="offset":
            curved,pts=route_points(e,self.scene)
            base=path_label(curved,pts,e.get("label_t",.5))[0]
            e["label_offset"]=[p[0]-base[0],p[1]-base[1]]
        elif key.startswith("elbow"):
            e["elbows"][int(key[5:])]=list(p)
        elif key == "rotate":
            uid = e["start"]["node"]
            n = self.scene[uid]
            dx, dy = (p[0]-n["x"])/n["w"], (p[1]-n["y"])/n["h"]
            if dx or dy:
                options = self.ports_for(n)
                if not options:
                    return
                port = min(options,key=lambda v:math.dist(p,anchor(n,v)))
                a, _, b = geometry(data,self.scene)
                e.setdefault("loop_depth", max(10, math.dist(a,b)*.9))
                make_loop(e, {"node":uid, "port":port})
        elif key in ("newarrow","start","end"):
            if key!="newarrow" and e.get("route")=="Self-loop":
                e["route"]="Direct"
            e["end" if key=="newarrow" else key]=self.endpoint(p,ev.state & MODS[self.keys["Bypass snap / resize proportionally"]])
            if key=="newarrow" and self.mc_mode.get() and self.auto_curve.get():
                connected = all("node" in e[k] for k in ("start","end")) and e["start"]["node"] != e["end"]["node"]
                e["bend"] = self.curve_mm if connected else self.defaults["arrow"]["bend"]
                e["route"] = "Direct" if connected else self.defaults["arrow"]["route"]
        elif key=="move":
            initial,originals=data
            for uid,original in originals.items():
                self.scene[uid]=copy.deepcopy(original)
                self.translate(self.scene[uid],p[0]-initial[0],p[1]-initial[1])
            self.snap(self.selection,ev.state & MODS[self.keys["Bypass snap / resize proportionally"]])
        else:
            sx,sy=[(-1,-1),(1,-1),(1,1),(-1,1)][int(key)]
            ox,oy=data["x"]-sx*data["w"]/2,data["y"]-sy*data["h"]/2
            w,h=max(2,sx*(p[0]-ox)),max(2,sy*(p[1]-oy))
            if ev.state & MODS[self.keys["Bypass snap / resize proportionally"]]:
                factor=max(w/data["w"],h/data["h"])
                w,h=data["w"]*factor,data["h"]*factor
            e.update(x=ox+sx*w/2,y=oy+sy*h/2,w=w,h=h)
        if key=="move":
            self.constrain(self.selection)
        if key!="newarrow" and not self.within_margins(self.selection):
            self.scene.update(previous)
        self.draw()

    def release(self,ev):
        if self.drag:
            if self.drag[0] == "pan":
                self.pan_view(ev)
                self.drag = None
                return
            new_node = self.drag[0] == "nodeclick"
            if new_node:
                start = self.drag[1]
                p = self.model(ev.x,ev.y)
                if math.dist(start,(ev.x,ev.y)) >= 4 or not self.inside(p):
                    self.drag = None
                    return
                self.drag=None
                self.place_node(p,ev.state & MODS[self.keys["Bypass snap / resize proportionally"]])
                return
            elif self.drag[0]=="newarrow":
                self.motion(ev)
                edge=self.scene[self.selected]
                if edge["start"].get("node") and edge["start"].get("node")==edge["end"].get("node"):
                    make_loop(edge,edge["start"])
                elif math.dist(point(edge["start"],self.scene),point(edge["end"],self.scene))<.1:
                    self.scene.pop(self.selected)
                    self.select(())
            elif self.drag[0]=="marquee":
                self.motion(ev)
            if self.drag[0]=="newarrow" and self.selected and not self.within_margins(self.selection):
                self.scene.pop(self.selected)
                self.select(())
                self.status.set("The arrow would cross a margin.")
            focus = bool(self.selected and self.drag[0] in ("pending", "marquee", "newarrow", "offset"))
            self.guides.clear()
            self.drag=None
            self.inspector(focus_label=focus)
            self.draw()

    def context(self,ev):
        uid=self.hit(ev.x,ev.y)
        p=self.model(ev.x,ev.y)
        if uid and uid.startswith("handle:"):
            uid=self.selected
        if uid not in self.scene:
            if self.shown_tool.get()=="select" and self.inside(p):
                menu=tk.Menu(self.root,tearoff=False)
                menu.add_command(label="Paste",state="normal" if self.clip else "disabled",command=lambda:self.paste(p))
                sub=tk.Menu(menu,tearoff=False)
                sub.add_command(label="Node",command=lambda:self.place_node(p))
                def begin_arrow():
                    self.choose_tool("arrow")
                    self.arrow_origin = p
                    self.status.set("Click the arrow’s destination.")
                sub.add_command(label="Arrow",command=begin_arrow)
                menu.add_cascade(label="Add element",menu=sub)
                try:
                    menu.tk_popup(ev.x_root,ev.y_root)
                finally:
                    menu.grab_release()
            return
        self.suggestions.clear()
        self.select([uid])
        self.canvas.focus_set()
        self.inspector(focus_label=self.scene[uid]["kind"] == "arrow")
        self.draw()
        menu=tk.Menu(self.root,tearoff=False)
        def edit():
            if self.label_entry:
                self.label_entry.focus_set()
                self.label_entry.selection_range(0,"end")
        menu.add_command(label="Edit properties…",command=edit)
        e = self.scene[uid]
        def update(key, value):
            self.checkpoint()
            e[key] = value
            if key in STYLE_FIELDS:
                self.propagate_style(e)
            self.inspector()
            self.draw()
        if e["kind"]=="node":
            styles = tk.Menu(menu, tearoff=False)
            styles.add_command(label="Make style…", command=self.create_style)
            recent = tk.Menu(styles, tearoff=False)
            names = self.style_names()
            for name in names:
                recent.add_command(label=name, command=lambda n=name:self.assign_style(n))
            styles.add_cascade(label="Apply style", menu=recent, state="normal" if names else "disabled")
            menu.add_cascade(label="Styles", menu=styles)
            def copy_style():
                self.style_clip=style_values(e)
            def paste_style():
                self.checkpoint()
                original=e.copy()
                apply_style_values(e, self.style_clip)
                if not self.within_margins(self.selection):
                    e.clear()
                    e.update(original)
                    self.status.set("This style would cross a margin.")
                self.propagate_style(e)
                self.inspector(focus_label=True)
                self.draw()
            menu.add_command(label="Copy styling",command=copy_style)
            menu.add_command(label="Paste styling",state="normal" if self.style_clip else "disabled",command=paste_style)
            anchors=tk.Menu(menu,tearoff=False)
            def override():
                count=simpledialog.askinteger("Node anchors","Anchors per edge",initialvalue=e.get("edge_count",self.anchor_count.get()),
                                              minvalue=1,maxvalue=100,parent=self.root)
                if count is not None:
                    update("edge_count",count)
            def inherit():
                self.checkpoint()
                e.pop("edge_count",None)
                self.draw()
            anchors.add_command(label="Set anchors per edge…",command=override)
            anchors.add_command(label="Use global count",command=inherit)
            menu.add_cascade(label="Anchors",menu=anchors)
        def choices(title, key, options):
            sub = tk.Menu(menu, tearoff=False)
            for label, value in options:
                sub.add_command(label=label, command=lambda v=value: update(key, v))
            menu.add_cascade(label=title, menu=sub)
        def loop():
            self.checkpoint()
            if e["kind"]=="node":
                edge=self.drawing_defaults("arrow").copy()
                make_loop(edge,{"node":uid,"port":0})
                self.add(edge)
                if not self.within_margins(self.selection):
                    del self.scene[self.selected]
                    self.select([uid])
                    self.status.set("The loop would cross a margin.")
            else:
                make_loop(e,next(end for end in (e["start"],e["end"]) if "node" in end))
            self.inspector()
            self.draw()
        if e["kind"]=="node" or any("node" in e.get(k,{}) for k in ("start","end")):
            menu.add_command(label="Add self-loop" if e["kind"]=="node" else "Convert to self-loop",command=loop)
        if e["kind"] == "arrow":
            def insert_elbow():
                curved,pts=route_points(e,self.scene)
                if curved:
                    pts=[pts[0],pts[-1]]
                _,index=nearest_path(p,False,pts)
                elbows=list(pts[1:-1])
                elbows.insert(index,list(p))
                self.checkpoint()
                e.update(route="Custom",elbows=elbows)
                self.inspector()
                self.draw()
            menu.add_command(label="Add elbow",command=insert_elbow)
            choices("Label position","label_offset",[(name,offset) for name,offset in
                    (("On anchor",(0,0)),("Above",(0,-4)),("Below",(0,4)),("Left",(-4,0)),("Right",(4,0)))])
            choices("Connector","route",[(v,v) for v in ("Direct","Elbow H-V","Elbow V-H","Custom")])
            choices("Curve", "bend", [("Left (15 mm)", -15), ("Straight", 0), ("Right (15 mm)", 15)])
            choices("Label alignment", "align", [(v,v) for v in ("Along arrow","Horizontal","Vertical")])
        choices("Line thickness", "thick", [(f"{v} mm",v) for v in (0.25,0.5,1,2)])
        def line_colour():
            result = colorchooser.askcolor(e["line"],parent=self.root)[1]
            if result:
                update("line",result)
        menu.add_command(label="Line colour…", command=line_colour)
        menu.add_separator()
        menu.add_command(label="Copy",command=self.copy)
        menu.add_command(label="Delete",command=self.delete)
        try:
            menu.tk_popup(ev.x_root,ev.y_root)
        finally:
            menu.grab_release()

    def delete(self):
        self.suggestions.clear()
        if not self.selection:
            return
        self.checkpoint()
        for e in self.scene.values():
            if e["kind"]=="arrow":
                for key in ("start","end"):
                    if e[key].get("node") in self.selection:
                        e[key]={"xy":point(e[key],self.scene)}
        for uid in self.selection:
            del self.scene[uid]
        self.select(())
        self.inspector()
        self.draw()

    def copy(self):
        if not self.selection:
            return
        self.clip={uid:copy.deepcopy(e) for uid,e in self.scene.items() if uid in self.selection}
        for e in self.clip.values():
            if e["kind"]=="arrow":
                for key in ("start","end"):
                    if e[key].get("node") not in self.clip:
                        e[key]={"xy":point(e[key],self.scene)}
        self.canvas.focus_set()
        self.status.set(f"Copied {len(self.clip)} diagram element(s).")

    def paste(self,p=None):
        self.suggestions.clear()
        if not self.clip:
            return
        cv=self.canvas
        if p is None:
            p=self.model(cv.winfo_pointerx()-cv.winfo_rootx(),cv.winfo_pointery()-cv.winfo_rooty())
        self.checkpoint()
        boxes=[self.bounds(e,self.clip) for e in self.clip.values()]
        center=[(min(b[i] for b in boxes)+max(b[i+2] for b in boxes))/2 for i in (0,1)]
        if not self.inside(p) or math.dist(p,center)*self.scale < 4:
            p = tuple(c+5 if c+5 <= limit else c-5 for c,limit in zip(center,self.page))
        ids={uid:uuid4().hex for uid in self.clip}
        for uid,original in self.clip.items():
            e=copy.deepcopy(original)
            if "style" in e and self.styles.get(e["style"]) != style_values(e):
                e.pop("style")
            self.translate(e,p[0]-center[0],p[1]-center[1])
            if e["kind"]=="arrow":
                for key in ("start","end"):
                    if "node" in e[key]:
                        e[key]["node"]=ids[e[key]["node"]]
            self.scene[ids[uid]]=e
        if not self.constrain(ids.values()) or not self.within_margins(set(ids.values())):
            for uid in ids.values():
                del self.scene[uid]
            self.status.set("Selection does not fit inside the margins.")
            return
        self.select(ids.values())
        self.canvas.focus_set()
        self.inspector()
        self.draw()

    def save(self):
        name=filedialog.asksaveasfilename(defaultextension=".json",initialfile=self.path.name if self.path else "diagram.json",
                                         filetypes=[("Diagram project","*.json")])
        if not name:
            return False
        try:
            Path(name).write_text(json.dumps(self.project_document(),indent=2),encoding="utf-8")
        except OSError as err:
            messagebox.showerror("Save failed",str(err))
            return False
        self.path=Path(name)
        self.saved=copy.deepcopy(self.scene)
        self.saved_settings=self.settings()
        self.clear_draft()
        self.status.set("Saved "+self.path.name)
        return True

    def leave(self):
        if self.scene==self.saved and self.settings()==self.saved_settings:
            return True
        answer=messagebox.askyesnocancel("Unsaved diagram","Save your edits before continuing?")
        return answer is False or (answer is True and self.save())

    def close(self):
        if self.leave():
            self.clear_draft()
            self.root.destroy()

    def open(self):
        name=filedialog.askopenfilename(filetypes=[("Diagram project","*.json")])
        if not name or not self.leave():
            return
        try:
            doc=json.loads(Path(name).read_text(encoding="utf-8"))
            scene, settings = self.decode_project(doc)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError) as err:
            messagebox.showerror("Open failed",str(err))
            return
        self.clear_draft()
        self.install_project(scene, settings, Path(name))

    def decode_project(self, doc):
        if doc["version"] != 1:
            raise ValueError("Unsupported project version")
        scene = {uid: DEFAULTS[e["kind"]] | e for uid,e in doc["elements"].items()}
        settings = self.validate_settings(doc.get("settings", {}))
        for e in scene.values():
            if "style" in e:
                if e["kind"] != "node" or e["style"] not in settings["styles"]:
                    raise ValueError("Unknown node style")
                # The stored element includes its appearance and any individual resize.
        tikz(scene, settings["page"])
        return scene, settings

    def install_project(self, scene, settings, path):
        self.scene=scene
        self.select(())
        self.drag=None
        self.suggestions.clear()
        self.load_settings(settings)
        self.saved_settings=self.settings()
        self.reset_view()
        self.path=path
        self.saved=copy.deepcopy(scene)
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.tool.set("select")
        self.change_tool()

    def export(self):
        picture = tikz(self.scene, self.page)
        win = tk.Toplevel(self.root)
        win.title("Export TikZ")
        bar = ttk.Frame(win, padding=6)
        bar.pack(fill="x")
        make_figure = tk.BooleanVar(win)
        centre = tk.BooleanVar(win, value=True)
        raw_caption = tk.BooleanVar(win)
        name = tk.StringVar(win)
        caption = tk.StringVar(win)
        placement = tk.StringVar(win, value="htbp")
        options = ttk.Frame(win, padding=(8, 2, 8, 8))
        options.columnconfigure(1, weight=1)
        ttk.Label(options, text="Figure name (label)").grid(row=0, column=0, sticky="w", padx=(0, 8))
        name_field = ttk.Entry(options, textvariable=name)
        name_field.grid(row=0, column=1, sticky="ew")
        ttk.Label(options, text="Caption").grid(row=1, column=0, sticky="w")
        ttk.Entry(options, textvariable=caption).grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Checkbutton(options, text="LaTeX caption", variable=raw_caption).grid(row=1, column=2)
        ttk.Label(options, text="Placement").grid(row=2, column=0, sticky="w")
        ttk.Combobox(options, textvariable=placement, values=("", "htbp", "!htbp", "ht", "t", "b", "p", "H"),
                     state="readonly", width=10).grid(row=2, column=1, sticky="w")
        ttk.Checkbutton(options, text="Centre figure", variable=centre).grid(row=2, column=2)

        box = tk.Text(win, width=94, height=25, wrap="none", font=("Consolas", 10))
        scroll = ttk.Scrollbar(win, orient="horizontal", command=box.xview)
        scroll.pack(side="bottom", fill="x")
        box.configure(xscrollcommand=scroll.set)
        box.pack(fill="both", expand=True)
        code = picture

        def refresh(*_):
            nonlocal code
            try:
                code = (figure_export(picture, name.get(), caption.get(), placement.get(), centre.get(),
                                      raw_caption.get()) if make_figure.get() else picture)
                preview = code
            except ValueError as err:
                code = None
                preview = str(err)
            for button in (copy_button, save_button):
                button.configure(state="disabled" if code is None else "normal")
            box.configure(state="normal")
            box.delete("1.0", "end")
            box.insert("1.0", preview)
            box.configure(state="disabled")

        def toggle():
            if make_figure.get():
                options.pack(before=box, fill="x")
                name_field.focus_set()
            else:
                options.pack_forget()
            refresh()

        def copy_code():
            win.clipboard_clear()
            win.clipboard_append(code)

        def save_code():
            path = filedialog.asksaveasfilename(parent=win, defaultextension=".tex", filetypes=[("LaTeX", "*.tex")])
            if path:
                try:
                    Path(path).write_text(code, encoding="utf-8")
                except OSError as err:
                    messagebox.showerror("Export failed", str(err), parent=win)

        copy_button = ttk.Button(bar, text="Copy TikZ", command=copy_code)
        copy_button.pack(side="left")
        save_button = ttk.Button(bar, text="Save .tex", command=save_code)
        save_button.pack(side="left", padx=4)
        ttk.Checkbutton(bar, text="Make figure", variable=make_figure, command=toggle).pack(side="left", padx=8)
        for var in (name, caption, placement, centre, raw_caption):
            var.trace_add("write", refresh)
        refresh()


if __name__=="__main__":
    root=tk.Tk()
    Editor(root)
    root.mainloop()
