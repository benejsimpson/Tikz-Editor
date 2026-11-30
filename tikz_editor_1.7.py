"""A4 diagram editor. Run with: py tikz_editor.py"""
from functools import lru_cache
import copy
import json
import os
from tempfile import NamedTemporaryFile
import math
import re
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
DEFAULT_KEYS = {name: binding for name, (_, binding) in KEYS.items()}

def display_key(key):
    return key.replace("Control", "Ctrl").replace("-", "+")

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
            rows.append(r"\draw[->," + opts + "] " + path + ";")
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


class Editor:
    def __init__(self, root):
        self.root = root
        root.title("Diagram Studio · TikZ")
        root.geometry("1040x820")
        root.minsize(720, 640)
        self.scene = {}
        self.defaults = copy.deepcopy(DEFAULTS)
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
        self.saved_settings = self.settings()
        self.status = tk.StringVar(value="Choose Node to place a shape, or Arrow to connect two points.")
        self.scale, self.origin = 2., (20, 20)
        bar = ttk.Frame(root, padding=8)
        bar.pack(fill="x")
        ttk.Label(bar, text="Diagram Studio", font=("Segoe UI", 16, "bold")).pack(side="left", padx=8)
        self.mc_mode = tk.BooleanVar(value=False)
        self.auto_curve = tk.BooleanVar(value=True)
        self.curve_mm = 15.
        self.suggestions = {}
        self.key_path = Path(os.getenv("APPDATA") or Path.home()) / "DiagramStudio" / "keymap.json"
        self.keys = DEFAULT_KEYS.copy()
        try:
            saved = self.keys | json.loads(self.key_path.read_text(encoding="utf-8"))
            if valid_keymap(saved):
                self.keys = saved
        except (ValueError, TypeError, OSError):
            pass
        self.bound_keys = []
        self.key_window = None
        for title in ("File", "View", "Anchors", "Markov chain", "Help"):
            button = ttk.Menubutton(bar, text=title)
            button.pack(side="left", padx=3)
            menu = tk.Menu(button, tearoff=False)
            button.configure(menu=menu)
            if title == "Help":
                menu.add_command(label="Keymap…", command=self.keymap_dialog)
            elif title == "File":
                self.file_menu = menu
                menu.add_command(label="Open…", accelerator="Ctrl+O", command=self.open)
                menu.add_command(label="Save…", accelerator="Ctrl+S", command=self.save)
                menu.add_command(label="New",command=self.new)
            elif title == "View":
                for name in ("Margins","Canvas","Page anchors"):
                    menu.add_command(label=name+"…",command=lambda name=name:self.configure_page(name))
                menu.add_checkbutton(label="Exceed margins",variable=self.exceed,command=self.draw)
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
        ttk.Button(bar, text="Compile TikZ", command=self.export).pack(side="right")
        ttk.Label(root, textvariable=self.status, padding=6).pack(side="bottom", fill="x")
        panel = ttk.Frame(root, padding=12, width=230)
        panel.pack(side="left", fill="y")
        ttk.Label(panel, text="Drawing tools", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        for value, title in [("select","Select"), ("node","Node"), ("arrow","Arrow")]:
            btn = ttk.Radiobutton(panel, text=title, value=value, variable=self.shown_tool,
                                  command=lambda v=value: self.choose_tool(v))
            btn.pack(anchor="w", pady=2)
        ttk.Button(panel,text="Fit page",command=self.reset_view).pack(fill="x",pady=(4,0))
        ttk.Separator(panel).pack(fill="x", pady=10)
        self.props = ttk.Frame(panel)
        self.props.pack(fill="x")
        self.canvas = tk.Canvas(root, bg="#d8dfe4", highlightthickness=0, takefocus=True)
        self.canvas.pack(expand=True, fill="both")
        for event, fn in [("<Configure>", self.fit), ("<Button-1>", self.press),
                          ("<B1-Motion>", self.motion), ("<ButtonRelease-1>", self.release),
                          ("<Button-3>", self.context)]:
            self.canvas.bind(event, fn)
        self.canvas.bind("<ButtonPress-2>",lambda ev: setattr(self,"pan",(ev.x,ev.y,self.origin)))
        self.canvas.bind("<B2-Motion>",self.pan_view)
        root.bind("<FocusOut>", lambda ev: self.shown_tool.set(self.tool.get()) if ev.widget == root else None)
        self.install_keys()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.inspector()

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
                bind("DiagramKeys", "<"+binding+">", lambda ev, actions=actions: self.run_key(ev,actions))
                window = [a for a in actions if KEYS[a][0]=="Window" or a in ("Copy","Paste")]
                if window:
                    bind(str(self.root), "<"+binding+">", lambda ev, actions=window: self.run_key(ev,actions))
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
            if name in ("Next property","Previous property"):
                step = 1 if name=="Next property" else -1
                target = controls[(controls.index(widget)+step) % len(controls)]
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
        ttk.Button(buttons,text="Change shortcut",command=edit).pack(side="left")
        ttk.Button(buttons,text="Restore defaults",command=reset).pack(side="left",padx=4)
        ttk.Button(buttons,text="Save",command=save).pack(side="right")
        table.bind("<Double-1>",edit)
        table.bind("<Return>",edit)

    def settings(self):
        return dict(page=list(self.page), margins=list(self.margins), guides=list(self.page_anchors),
                    count=self.anchor_count.get(), corners=self.corners.get(), edges=self.edges.get(),
                    exceed=self.exceed.get())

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
        return values

    def load_settings(self,values):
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
        ttk.Button(win,text="Apply",command=accept).grid(row=len(fields),columnspan=2,pady=5)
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
        self.undo_stack.append(copy.deepcopy(self.scene))
        del self.undo_stack[:-100]
        self.redo_stack.clear()

    def history(self, redo):
        src, dst = (self.redo_stack,self.undo_stack) if redo else (self.undo_stack,self.redo_stack)
        if src:
            self.suggestions.clear()
            dst.append(self.scene)
            self.scene = src.pop()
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
                         "node":"Click the page to place a node.",
                         "arrow":"Drag from start to end. See Help → Keymap for the snap override."}[self.tool.get()])

    def inspector(self, focus_label=False):
        self.property_controls = []
        self.label_entry = None
        for child in self.props.winfo_children():
            child.destroy()
        if len(self.selection)>1:
            ttk.Label(self.props,text=f"{len(self.selection)} elements selected").pack(anchor="w")
            for axis,title in enumerate(("Horizontal gaps","Vertical gaps")):
                ttk.Button(self.props,text="Distribute · "+title,command=lambda i=axis:self.distribute(i)).pack(fill="x",pady=3)
            return
        e = self.scene.get(self.selected) or self.drawing_defaults(self.tool.get())
        if not e:
            return
        ttk.Label(self.props, text=e["kind"].title()+" properties", font=("Segoe UI",11,"bold")).grid(
            row=0,columnspan=2,sticky="w",pady=(0,8))
        fields = ([("shape","Shape",["Circle","Triangle","Rectangle","Diamond"]),("w","Width (mm)",float),
                   ("h","Height (mm)",float),("fill","Fill","colour"),
                   ("horizontal","Text position",["Left","Centre","Right"]),
                   ("vertical","Text height",["Top","Middle","Bottom"])] if e["kind"]=="node" else
                  [("route","Connector",["Direct","Elbow H-V","Elbow V-H","Custom"] +
                    (["Self-loop"] if e.get("route")=="Self-loop" or any("node" in e.get(k,{}) for k in ("start","end")) else [])),
                   ("bend","Curve (mm)",float),("align","Label angle",["Along arrow","Vertical","Horizontal"])])
        fields += [("line","Line colour","colour"),("thick","Stroke (mm)",float),
                   ("syntax","Label mode",["Plain text","LaTeX maths"]),("label","Text",str),("font","Font",list(FONT)),("size","Text (pt)",float),
                   ("colour","Text colour","colour")]
        values = {}
        controls = []
        for row,(key,title,typ) in enumerate(fields,1):
            ttk.Label(self.props,text=title).grid(row=row,column=0,sticky="w",padx=(0,5),pady=3)
            var = tk.StringVar(value=e[key])
            values[key] = var
            if isinstance(typ,list):
                widget = ttk.Combobox(self.props,textvariable=var,values=typ,state="readonly",width=12)
            elif typ=="colour":
                widget = tk.Button(self.props,textvariable=var,bg=var.get(),width=10)
                def choose(v=var,w=widget):
                    result = colorchooser.askcolor(v.get(),parent=self.root)[1]
                    if result:
                        v.set(result)
                        w.config(bg=result)
                widget.config(command=choose)
            else:
                widget = ttk.Entry(self.props,textvariable=var,width=14)
            if key == "label":
                # Commit text as it is typed, including when the next click places a node.
                initial = [True]
                def label_changed(*args, label=var):
                    if self.selected and initial[0]:
                        self.checkpoint()
                        initial[0] = False
                    e["label"] = label.get()
                    self.draw()
                var.trace_add("write", label_changed)
                self.label_entry = widget
                if focus_label:
                    widget.focus_set()
                    widget.selection_range(0, "end")
                    widget.icursor("end")
            controls.append(widget)
            widget.grid(row=row,column=1,sticky="ew",pady=2)
        def apply(event=None):
            edits = {}
            try:
                for key,_,typ in fields:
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
        button = ttk.Button(self.props,text="Apply properties",command=apply)
        button.grid(row=len(fields)+1,columnspan=2,pady=8)
        controls.append(button)
        self.property_controls = controls
        self.apply_properties = apply
        for widget in controls:
            widget.configure(takefocus=True)
            self.tag_keys(widget)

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
        cv.create_rectangle(*self.screen((0,0)),*self.screen(self.page),fill="white",outline="#afbac1")
        left,top,right,bottom = self.content_box()
        cv.create_rectangle(*self.screen((left,top)),*self.screen((right,bottom)),outline="#419458",dash=(5,3))
        for uid,e in sorted((self.scene | self.suggestions).items(),key=lambda item:item[1]["kind"]=="node"):
            if uid in self.suggestions:
                # Composite preview colours at half opacity over the white page.
                def faded(colour):
                    rgb = self.root.winfo_rgb(colour)
                    return "#" + "".join(f"{round((channel / 257 + 255) / 2):02x}" for channel in rgb)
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
                cv.create_line(*[self.screen(p) for p in samples],fill=e["line"],width=width,arrow="last",tags=(uid,))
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
                    bg = cv.create_rectangle(*cv.bbox(txt),fill="white",outline="",tags=(uid,),
                                             stipple="gray50" if uid in self.suggestions else "")
                    cv.tag_lower(bg,txt)
                    if uid==self.selected:
                        cv.itemconfigure(txt,tags=("handle:offset",uid))
        for i,v in self.guides:
            a,b = ((v,0),(v,self.page[1])) if i==0 else ((0,v),(self.page[0],v))
            cv.create_line(*self.screen(a),*self.screen(b),fill="#3784ba",dash=(4,4))
        if len(self.selection)>1:
            l,t,r,b=self.selection_box(self.selection)
            cv.create_rectangle(*self.screen((l,t)),*self.screen((r,b)),outline=BLUE,dash=(4,3))
            for i,p in enumerate(((l,t),(r,t),(r,b),(l,b))):
                x,y=self.screen(p)
                cv.create_rectangle(x-5,y-5,x+5,y+5,fill=BLUE,tags=(f"handle:group{i}","group_handles"))
            for uid in self.selection:
                box=cv.bbox(uid)
                if box:
                    cv.create_rectangle(*box,outline=BLUE,dash=(3,2))
        e = self.scene.get(self.selected)
        loop_node = (e["start"].get("node") if e and e.get("route") == "Self-loop" else None)
        for uid, node in self.scene.items():
            if node["kind"] == "node" and (self.tool.get() == "arrow" or uid in self.selection or uid == loop_node):
                for port in self.ports_for(node):
                    location = anchor(node,port)
                    x, y = self.screen(location)
                    cv.create_oval(x-2,y-2,x+2,y+2,fill="white",outline=BLUE,tags=(uid,))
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
                cv.create_rectangle(x-4,y-4,x+4,y+4,fill="#ffdf8a" if key=="label" else "white",outline=BLUE,width=2,tags=("handle:"+key,))

        cv.tag_raise("group_handles")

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
        if mode!="select" and not self.inside(p):
            return
        hit=self.hit(ev.x,ev.y)
        if hit in self.suggestions and temporary_select:
            hit = None
        if hit in self.suggestions:
            self.checkpoint()
            self.add(self.suggestions.pop(hit))
            if not self.within_margins(self.selection):
                del self.scene[self.selected]
                self.select(())
                self.status.set("The suggested arrow would cross a margin.")
            self.inspector()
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
        focus = self.drag is None and self.selected and self.scene[self.selected]["kind"]=="node"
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
            focus = bool(self.selected and self.scene[self.selected]["kind"]=="node" and self.drag[0] in ("pending","marquee"))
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
        self.inspector()
        self.draw()
        menu=tk.Menu(self.root,tearoff=False)
        def edit():
            for child in self.props.winfo_children():
                if isinstance(child,ttk.Entry):
                    child.focus_set()
                    break
        menu.add_command(label="Edit properties…",command=edit)
        e = self.scene[uid]
        def update(key, value):
            self.checkpoint()
            e[key] = value
            self.inspector()
            self.draw()
        if e["kind"]=="node":
            def copy_style():
                self.style_clip={k:e[k] for k in DEFAULTS["node"] if k not in ("label","kind")}
            def paste_style():
                self.checkpoint()
                original=e.copy()
                e.update(self.style_clip)
                if not self.within_margins(self.selection):
                    e.update(original)
                    self.status.set("This style would cross a margin.")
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
            Path(name).write_text(json.dumps({"version":1,"elements":self.scene,
                                              "settings":self.settings()},indent=2),encoding="utf-8")
        except OSError as err:
            messagebox.showerror("Save failed",str(err))
            return False
        self.path=Path(name)
        self.saved=copy.deepcopy(self.scene)
        self.saved_settings=self.settings()
        self.status.set("Saved "+self.path.name)
        return True

    def leave(self):
        if self.scene==self.saved and self.settings()==self.saved_settings:
            return True
        answer=messagebox.askyesnocancel("Unsaved diagram","Save your edits before continuing?")
        return answer is False or (answer is True and self.save())

    def close(self):
        if self.leave():
            self.root.destroy()

    def open(self):
        name=filedialog.askopenfilename(filetypes=[("Diagram project","*.json")])
        if not name or not self.leave():
            return
        try:
            doc=json.loads(Path(name).read_text(encoding="utf-8"))
            if doc["version"]!=1:
                raise ValueError("Unsupported project version")
            scene={uid:DEFAULTS[e["kind"]] | e for uid,e in doc["elements"].items()}
            settings = self.validate_settings(doc.get("settings",{}))
            tikz(scene,settings["page"])
        except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError) as err:
            messagebox.showerror("Open failed",str(err))
            return
        self.scene=scene
        self.select(())
        self.drag=None
        self.suggestions.clear()
        self.load_settings(settings)
        self.saved_settings=self.settings()
        self.reset_view()
        self.path=Path(name)
        self.saved=copy.deepcopy(scene)
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.tool.set("select")
        self.change_tool()

    def export(self):
        code=tikz(self.scene,self.page)
        win=tk.Toplevel(self.root)
        win.title("Compiled TikZ")
        bar=ttk.Frame(win,padding=6)
        bar.pack(fill="x")
        def copy_code():
            win.clipboard_clear()
            win.clipboard_append(code)
        def save_code():
            name=filedialog.asksaveasfilename(parent=win,defaultextension=".tex",filetypes=[("LaTeX","*.tex")])
            if name:
                try:
                    Path(name).write_text(code,encoding="utf-8")
                except OSError as err:
                    messagebox.showerror("Export failed",str(err),parent=win)
        ttk.Button(bar,text="Copy TikZ",command=copy_code).pack(side="left")
        ttk.Button(bar,text="Save .tex",command=save_code).pack(side="left",padx=4)
        box=tk.Text(win,width=94,height=25,wrap="none",font=("Consolas",10))
        scroll=ttk.Scrollbar(win,orient="horizontal",command=box.xview)
        scroll.pack(side="bottom",fill="x")
        box.configure(xscrollcommand=scroll.set)
        box.pack(fill="both",expand=True)
        box.insert("1.0",code)
        box.configure(state="disabled")


if __name__=="__main__":
    root=tk.Tk()
    Editor(root)
    root.mainloop()
