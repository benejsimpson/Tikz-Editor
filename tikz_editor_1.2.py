"""A4 diagram editor. Run with: py tikz_editor.py"""
from functools import lru_cache
from io import BytesIO
import copy
import json
import math
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk
from uuid import uuid4


PAGE = (210, 297)  # All model coordinates are in millimetres, measured from top left.
INK = "#23324a"
BLUE = "#1669a7"
FONT = {"Sans": ("Arial", r"\sffamily"), "Serif": ("Times New Roman", r"\rmfamily"),
        "Mono": ("Courier New", r"\ttfamily")}
NODE = dict(kind="node", shape="Rectangle", w=36., h=18., fill="#e1eff6", horizontal="Centre", vertical="Middle")
ARROW = dict(kind="arrow", bend=0., align="Horizontal", route="Direct")
COMMON = dict(line=INK, thick=0.5, label="", font="Sans", size=11., colour=INK, syntax="Plain text")
DEFAULTS = {"node": NODE | COMMON, "arrow": ARROW | COMMON}


def ports(n):
    x, y, w, h = (n[k] for k in ("x", "y", "w", "h"))
    side = w / (4 if n["shape"] == "Triangle" else 2)
    return [(x, y-h/2), (x+side, y), (x, y+h/2), (x-side, y)]


def point(end, scene):
    if "node" not in end:
        return tuple(end["xy"])
    n = scene[end["node"]]
    side = end["port"]
    if "spread" not in end:
        return ports(n)[side]
    # Intersect a ray with the actual node boundary, in normalised coordinates.
    dx, dy = [(0,-1),(1,0),(0,1),(-1,0)][side]
    dx, dy = dx-dy*end["spread"], dy+dx*end["spread"]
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
        dx, dy = [(0,-1),(1,0),(0,1),(-1,0)][side]
        length = max(10, math.dist(a,b)*.9) + abs(e["bend"])
        def control(p, sign):
            return (p[0]+length*(dx-sign*.6*dy),p[1]+length*(dy+sign*.6*dx))
        return True, [a,control(a,-1),control(b,1),b]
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


def path_label(curved,pts):
    if curved:
        return bezier(pts,.5),bezier(pts,.49),bezier(pts,.51)
    remain = sum(math.dist(a,b) for a,b in zip(pts,pts[1:]))/2
    for a,b in zip(pts,pts[1:]):
        length = math.dist(a,b)
        if length and remain <= length:
            return mix(a,b,remain/length),a,b
        remain -= length
    return pts[-1],pts[0],pts[-1]


def make_loop(edge, end):
    side = end["port"]
    edge.update(route="Self-loop",loop_side=side)
    for key,spread in (("start",-.5),("end",.5)):
        edge[key] = {"node":end["node"],"port":side,"spread":spread}


@lru_cache(maxsize=128)
def math_image(label, pixels, colour, angle, family):
    from matplotlib.mathtext import math_to_image
    from matplotlib.font_manager import FontProperties
    from PIL import Image
    buf = BytesIO()
    prop = FontProperties(size=pixels, family={"Sans":"sans-serif","Mono":"monospace","Serif":"serif"}[family])
    math_to_image(label,buf,prop=prop,dpi=72,format="png",color="black")
    im = Image.open(buf).convert("RGBA")
    # math_to_image has a white page. Recover glyph coverage for coloured nodes.
    from PIL import ImageColor
    rgb = ImageColor.getrgb(colour)
    alpha = im.getchannel("R").point(lambda v: 255-v)
    result = Image.new("RGBA",im.size,rgb)
    result.putalpha(alpha)
    return result.rotate(angle,resample=Image.Resampling.BICUBIC,expand=True)


def math_source(e):
    s = e["label"]
    return s if "$" in s else "$" + s + "$"


def tex_text(s):
    escape = {c: "\\" + c for c in "#$%&_{}"}
    escape.update({"\\": r"\textbackslash{}", "^": r"\textasciicircum{}",
                   "~": r"\textasciitilde{}"})
    return "".join(escape.get(c, c) for c in s)


def tikz(scene):
    def coord(p):
        return f"({p[0]:.4f},{PAGE[1]-p[1]:.4f})"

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
            pos,a,b = path_label(curved,pts)
            angle = label_angle(e,a,b)
        if e["label"]:
            size = e["size"]
            font = FONT[e["font"]][1] + rf"\fontsize{{{size:g}pt}}{{{1.2*size:g}pt}}\selectfont"
            bg = ",fill=white,inner sep=1pt" if e["kind"] == "arrow" else ",inner sep=0pt"
            anchors = {"n":"north","nw":"north west","ne":"north east","s":"south",
                       "se":"south east","sw":"south west","w":"west","e":"east","center":"center"}
            bg += ",anchor="+anchors[anchor]
            label = math_source(e) if e.get("syntax")=="LaTeX maths" else tex_text(e["label"])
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
        self.selected = self.drag = self.clip = self.path = None
        self.selection = set()
        self.guides = []
        self.zoom = 1.
        self.images = []
        self.saved = {}
        self.undo_stack, self.redo_stack = [], []
        self.tool = tk.StringVar(value="select")
        self.status = tk.StringVar(value="Choose Node to place a shape, or Arrow to connect two points.")
        self.scale, self.origin = 2., (20, 20)
        bar = ttk.Frame(root, padding=8)
        bar.pack(fill="x")
        ttk.Label(bar, text="Diagram Studio", font=("Segoe UI", 16, "bold")).pack(side="left", padx=8)
        for name, fn in [("Compile TikZ", self.export), ("Save", self.save), ("Open", self.open),
                         ("Redo", lambda: self.history(True)), ("Undo", lambda: self.history(False))]:
            ttk.Button(bar, text=name, command=fn).pack(side="right", padx=2)
        ttk.Label(root, textvariable=self.status, padding=6).pack(side="bottom", fill="x")
        panel = ttk.Frame(root, padding=12, width=230)
        panel.pack(side="left", fill="y")
        ttk.Label(panel, text="Drawing tools", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        for value, title in [("select","Select"), ("node","Node"), ("arrow","Arrow")]:
            btn = ttk.Radiobutton(panel, text=title, value=value, variable=self.tool,
                                  command=self.change_tool)
            btn.pack(anchor="w", pady=2)
            if value == "node":
                btn.bind("<ButtonRelease-1>", self.drop_from_sidebar, add="+")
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
        self.canvas.bind("<Control-MouseWheel>",self.wheel)
        self.canvas.bind("<Control-Button-4>",self.wheel)
        self.canvas.bind("<Control-Button-5>",self.wheel)
        self.canvas.bind("<ButtonPress-2>",lambda ev: setattr(self,"pan",(ev.x,ev.y,self.origin)))
        self.canvas.bind("<B2-Motion>",self.pan_view)
        for key, fn in [("<Delete>", self.delete), ("<Control-c>", self.copy),
                        ("<Control-v>", self.paste), ("<Control-z>", lambda: self.history(False)),
                        ("<Control-y>", lambda: self.history(True))]:
            self.canvas.bind(key, lambda ev, fn=fn: fn())
        root.bind("<Control-s>", lambda ev: self.save())
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.inspector()

    def fit(self, event=None):
        width = event.width if event else self.canvas.winfo_width()
        height = event.height if event else self.canvas.winfo_height()
        self.scale = self.zoom*max(.1, min((width-40)/210, (height-32)/297))
        self.origin = ((width-210*self.scale)/2, (height-297*self.scale)/2)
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
        return all(0 <= v <= bound for v, bound in zip(p, PAGE))

    def checkpoint(self):
        self.undo_stack.append(copy.deepcopy(self.scene))
        del self.undo_stack[:-100]
        self.redo_stack.clear()

    def history(self, redo):
        src, dst = (self.redo_stack,self.undo_stack) if redo else (self.undo_stack,self.redo_stack)
        if src:
            dst.append(self.scene)
            self.scene = src.pop()
            self.drag = None
            self.select(())
            self.inspector()
            self.draw()

    def change_tool(self):
        self.select(())
        self.inspector()
        self.draw()
        self.canvas.focus_set()
        self.status.set({"select":"Drag a box to select. Ctrl-click toggles an element. Shift-drag bypasses snapping.",
                         "node":"Click or drag on the page to place a node.",
                         "arrow":"Drag from start to end. Hold Shift for an unsnapped endpoint."}[self.tool.get()])

    def inspector(self):
        for child in self.props.winfo_children():
            child.destroy()
        if len(self.selection)>1:
            ttk.Label(self.props,text=f"{len(self.selection)} elements selected").pack(anchor="w")
            for axis,title in enumerate(("Horizontal gaps","Vertical gaps")):
                ttk.Button(self.props,text="Distribute · "+title,command=lambda i=axis:self.distribute(i)).pack(fill="x",pady=3)
            return
        e = self.scene.get(self.selected) or self.defaults.get(self.tool.get())
        if not e:
            return
        ttk.Label(self.props, text=e["kind"].title()+" properties", font=("Segoe UI",11,"bold")).grid(
            row=0,columnspan=2,sticky="w",pady=(0,8))
        fields = ([("shape","Shape",["Circle","Triangle","Rectangle","Diamond"]),("w","Width (mm)",float),
                   ("h","Height (mm)",float),("fill","Fill","colour"),
                   ("horizontal","Text position",["Left","Centre","Right"]),
                   ("vertical","Text height",["Top","Middle","Bottom"])] if e["kind"]=="node" else
                  [("route","Connector",["Direct","Elbow H-V","Elbow V-H"] +
                    (["Self-loop"] if e.get("route")=="Self-loop" or any("node" in e.get(k,{}) for k in ("start","end")) else [])),
                   ("bend","Curve (mm)",float),("align","Label angle",["Along arrow","Vertical","Horizontal"])])
        fields += [("line","Line colour","colour"),("thick","Stroke (mm)",float),
                   ("syntax","Label mode",["Plain text","LaTeX maths"]),("label","Text",str),("font","Font",list(FONT)),("size","Text (pt)",float),
                   ("colour","Text colour","colour")]
        values = {}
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
            self.canvas.focus_set()
            self.inspector()
            self.draw()
        ttk.Button(self.props,text="Apply properties",command=apply).grid(row=len(fields)+1,columnspan=2,pady=8)
        for child in self.props.winfo_children():
            child.bind("<Return>", apply)

    def draw(self):
        cv = self.canvas
        cv.delete("all")
        self.images.clear()
        cv.create_rectangle(*self.screen((0,0)),*self.screen(PAGE),fill="white",outline="#afbac1")
        for uid,e in sorted(self.scene.items(),key=lambda item:item[1]["kind"]=="node"):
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
                pos,anchor = node_label(e)
            else:
                curved,pts = route_points(e,self.scene)
                samples = [bezier(pts,t/40) for t in range(41)] if curved else pts
                cv.create_line(*[self.screen(p) for p in samples],fill=e["line"],width=width,arrow="last",tags=(uid,))
                pos,a,b = path_label(curved,pts)
                angle = label_angle(e,a,b)
                anchor = "center"
            if e["label"]:
                pixels = max(1,round(e["size"]*25.4/72.27*self.scale))
                txt = None
                if e.get("syntax")=="LaTeX maths":
                    try:
                        from PIL import ImageTk
                        img = ImageTk.PhotoImage(math_image(math_source(e),pixels,e["colour"],round(angle,1),e["font"]))
                        self.images.append(img)
                        txt = cv.create_image(*self.screen(pos),image=img,anchor=anchor,tags=(uid,))
                    except (ImportError, ValueError, RuntimeError, OSError):
                        self.status.set("Maths source shown. Preview needs Matplotlib, Pillow and a supported expression.")
                if txt is None:
                    txt = cv.create_text(*self.screen(pos),text=e["label"],angle=angle,anchor=anchor,fill=e["colour"],
                                         font=(FONT[e["font"]][0],-pixels),tags=(uid,))
                if e["kind"]=="arrow":
                    bg = cv.create_rectangle(*cv.bbox(txt),fill="white",outline="",tags=(uid,))
                    cv.tag_lower(bg,txt)
        for i,v in self.guides:
            a,b = ((v,0),(v,PAGE[1])) if i==0 else ((0,v),(PAGE[0],v))
            cv.create_line(*self.screen(a),*self.screen(b),fill="#3784ba",dash=(4,4))
        if len(self.selection)>1:
            for uid in self.selection:
                box=cv.bbox(uid)
                if box:
                    cv.create_rectangle(*box,outline=BLUE,dash=(3,2))
        e = self.scene.get(self.selected)
        if e:
            if e["kind"]=="node":
                x,y,w,h=(e[k] for k in ("x","y","w","h"))
                handles=[(str(i),(x+sx*w/2,y+sy*h/2)) for i,(sx,sy) in enumerate(
                    [(-1,-1),(1,-1),(1,1),(-1,1)])]
            else:
                handles=[(key,point(e[key],self.scene)) for key in ("start","end")]
            for key,p in handles:
                x,y=self.screen(p)
                cv.create_rectangle(x-4,y-4,x+4,y+4,fill="white",outline=BLUE,width=2,tags=("handle:"+key,))

    def hit(self,x,y):
        for item in reversed(self.canvas.find_overlapping(x-3,y-3,x+3,y+3)):
            for tag in self.canvas.gettags(item):
                if tag in self.scene or tag.startswith("handle:"):
                    return tag
        return None

    def endpoint(self,p,shift):
        if not shift:
            for uid,n in reversed(self.scene.items()):
                if n["kind"]!="node":
                    continue
                anchors=ports(n)
                i=min(range(4),key=lambda i: math.dist(p,anchors[i]))
                if (abs(p[0]-n["x"])<=n["w"]/2 and abs(p[1]-n["y"])<=n["h"]/2
                    or math.dist(p,anchors[i])*self.scale<=10):
                    return {"node":uid,"port":i}
        return {"xy":list(p)}

    def add(self,e):
        self.selected=uuid4().hex
        self.scene[self.selected]=e
        self.select([self.selected])
        self.tool.set("select")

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
        for axis,length in enumerate(PAGE):
            lo=min(b[axis] for b in bounds)
            hi=max(b[axis+2] for b in bounds)
            mid=(lo+hi)/2
            pairs=[(length*f-mid,length*f) for f in (.25,1/3,.5,2/3,.75)]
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

    def drop_from_sidebar(self,ev):
        x=ev.x_root-self.canvas.winfo_rootx()
        y=ev.y_root-self.canvas.winfo_rooty()
        p=self.model(x,y)
        if self.inside(p):
            self.checkpoint()
            self.add(self.defaults["node"] | dict(x=p[0],y=p[1]))
            self.snap(self.selection,ev.state & 1)
            self.guides.clear()
            self.inspector()
            self.draw()
            self.canvas.focus_set()
            return "break"

    def press(self,ev):
        self.canvas.focus_set()
        p=self.model(ev.x,ev.y)
        mode=self.tool.get()
        if mode!="select" and not self.inside(p):
            return
        hit=self.hit(ev.x,ev.y)
        if mode=="node":
            self.checkpoint()
            self.add(self.defaults["node"] | dict(x=p[0],y=p[1]))
            self.snap(self.selection,ev.state & 1)
            self.drag=("newnode",p)
        elif mode=="arrow":
            self.checkpoint()
            end=self.endpoint(p,ev.state & 1)
            self.add(self.defaults["arrow"] | dict(start=end,end=end))
            self.drag=("newarrow",p)
        elif ev.state & 4 and hit:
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
                baseline=self.selection.copy() if ev.state & 4 else set()
                self.select(baseline)
                self.drag=("marquee",(ev.x,ev.y,baseline))
        self.inspector()
        self.draw()

    def motion(self,ev):
        if not self.drag:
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
        p=tuple(max(0,min(v,b)) for v,b in zip(self.model(ev.x,ev.y),PAGE))
        key,data=self.drag
        if key=="pending":
            if math.dist(p,data)*self.scale<3:
                return
            self.checkpoint()
            key="move"
            data=(data,{uid:copy.deepcopy(self.scene[uid]) for uid in self.selection})
            self.drag=(key,data)
        if key=="newnode":
            e.update(x=p[0],y=p[1])
            self.snap(self.selection,ev.state & 1)
        elif key in ("newarrow","start","end"):
            if key!="newarrow" and e.get("route")=="Self-loop":
                e["route"]="Direct"
            e["end" if key=="newarrow" else key]=self.endpoint(p,ev.state & 1)
        elif key=="move":
            initial,originals=data
            for uid,original in originals.items():
                self.scene[uid]=copy.deepcopy(original)
                self.translate(self.scene[uid],p[0]-initial[0],p[1]-initial[1])
            self.snap(self.selection,ev.state & 1)
        else:
            sx,sy=[(-1,-1),(1,-1),(1,1),(-1,1)][int(key)]
            ox,oy=data["x"]-sx*data["w"]/2,data["y"]-sy*data["h"]/2
            w,h=max(2,sx*(p[0]-ox)),max(2,sy*(p[1]-oy))
            if ev.state & 1:
                factor=max(w/data["w"],h/data["h"])
                w,h=data["w"]*factor,data["h"]*factor
            e.update(x=ox+sx*w/2,y=oy+sy*h/2,w=w,h=h)
        self.draw()

    def release(self,ev):
        if self.drag:
            if self.drag[0]=="newarrow":
                self.motion(ev)
                edge=self.scene[self.selected]
                if edge["start"].get("node") and edge["start"].get("node")==edge["end"].get("node"):
                    make_loop(edge,edge["start"])
                elif math.dist(point(edge["start"],self.scene),point(edge["end"],self.scene))<.1:
                    self.scene.pop(self.selected)
                    self.select(())
            elif self.drag[0]=="marquee":
                self.motion(ev)
            self.guides.clear()
            self.drag=None
            self.inspector()
            self.draw()

    def context(self,ev):
        uid=self.hit(ev.x,ev.y)
        if uid not in self.scene:
            return
        self.select([uid])
        self.tool.set("select")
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
        def choices(title, key, options):
            sub = tk.Menu(menu, tearoff=False)
            for label, value in options:
                sub.add_command(label=label, command=lambda v=value: update(key, v))
            menu.add_cascade(label=title, menu=sub)
        def loop():
            self.checkpoint()
            if e["kind"]=="node":
                edge=self.defaults["arrow"].copy()
                make_loop(edge,{"node":uid,"port":0})
                self.add(edge)
            else:
                make_loop(e,next(end for end in (e["start"],e["end"]) if "node" in end))
            self.inspector()
            self.draw()
        if e["kind"]=="node" or any("node" in e.get(k,{}) for k in ("start","end")):
            menu.add_command(label="Add self-loop" if e["kind"]=="node" else "Convert to self-loop",command=loop)
        if e["kind"] == "arrow":
            choices("Connector","route",[(v,v) for v in ("Direct","Elbow H-V","Elbow V-H")])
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

    def paste(self):
        if not self.clip:
            return
        cv=self.canvas
        p=self.model(cv.winfo_pointerx()-cv.winfo_rootx(),cv.winfo_pointery()-cv.winfo_rooty())
        if not self.inside(p):
            return
        self.checkpoint()
        boxes=[self.bounds(e,self.clip) for e in self.clip.values()]
        center=[(min(b[i] for b in boxes)+max(b[i+2] for b in boxes))/2 for i in (0,1)]
        ids={uid:uuid4().hex for uid in self.clip}
        for uid,original in self.clip.items():
            e=copy.deepcopy(original)
            self.translate(e,p[0]-center[0],p[1]-center[1])
            if e["kind"]=="arrow":
                for key in ("start","end"):
                    if "node" in e[key]:
                        e[key]["node"]=ids[e[key]["node"]]
            self.scene[ids[uid]]=e
        self.select(ids.values())
        self.tool.set("select")
        self.inspector()
        self.draw()

    def save(self):
        name=filedialog.asksaveasfilename(defaultextension=".json",initialfile=self.path.name if self.path else "diagram.json",
                                         filetypes=[("Diagram project","*.json")])
        if not name:
            return False
        try:
            Path(name).write_text(json.dumps({"version":1,"elements":self.scene},indent=2),encoding="utf-8")
        except OSError as err:
            messagebox.showerror("Save failed",str(err))
            return False
        self.path=Path(name)
        self.saved=copy.deepcopy(self.scene)
        self.status.set("Saved "+self.path.name)
        return True

    def leave(self):
        if self.scene==self.saved:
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
            tikz(scene)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError) as err:
            messagebox.showerror("Open failed",str(err))
            return
        self.scene=scene
        self.path=Path(name)
        self.saved=copy.deepcopy(scene)
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.tool.set("select")
        self.change_tool()

    def export(self):
        code=tikz(self.scene)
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
