"""
Thư viện nhỏ sinh sơ đồ draw.io (class D: hộp, khung, mũi tên, chữ) dùng cho report/figures_v3.py.
"""
import os
from xml.sax.saxutils import escape

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "figures")
FONT = "fontFamily=Times New Roman;"
C = {"io": ("#F2F2F2", "#7F7F7F"), "prep": ("#DAE8FC", "#6C8EBF"), "graph": ("#E1D5E7", "#9673A6"), "score": ("#D5E8D4", "#82B366"),
     "level": ("#FFE6CC", "#D79B00"), "rank": ("#F8CECC", "#B85450"), "label": ("#FFF2CC", "#D6B656")}


class D:
    def __init__(self, name, w, h):
        self.name, self.w, self.h, self.cells, self.n = name, w, h, [], 0

    def _id(self):
        self.n += 1
        return f"c{self.n}"

    def box(self, x, y, w, h, title, body="", kind="prep", dashed=False, size=13, shape="rounded=1;arcSize=8;"):
        f, s = C[kind]
        v = f"<b>{escape(title)}</b>" + (f"<br>{body}" if body else "")
        st = f"{shape}whiteSpace=wrap;html=1;fillColor={f};strokeColor={s};strokeWidth=1.5;{FONT}fontSize={size};" + ("dashed=1;" if dashed else "")
        return self._v(v, st, x, y, w, h)

    def diamond(self, x, y, w, h, title, body="", kind="label"):
        return self.box(x, y, w, h, title, body, kind, shape="rhombus;")

    def frame(self, x, y, w, h, title="", color="#777777", align="center"):
        st = f"rounded=1;arcSize=3;dashed=1;fillColor=none;strokeColor={color};strokeWidth=1.5;verticalAlign=top;align={align};html=1;{FONT}fontSize=14;spacingTop=6;spacingRight=10;fontColor={color};"
        return self._v(f"<b>{escape(title)}</b>" if title else "", st, x, y, w, h)

    def text(self, x, y, w, h, t, size=12, italic=True, align="center", color="#333333"):
        st = f"text;html=1;align={align};verticalAlign=middle;{FONT}fontSize={size};fontColor={color};" + ("fontStyle=2;" if italic else "")
        return self._v(t, st, x, y, w, h)

    def _v(self, v, st, x, y, w, h):
        i = self._id()
        self.cells.append(f'<mxCell id="{i}" value="{escape(v, {chr(34): "&quot;"})}" style="{st}" vertex="1" parent="1">'
                          f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
        return i

    def edge(self, a, b, label="", dashed=False, pts=(), ex=None, ey=None, nx=None, ny=None):
        i = self._id()
        st = f"edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;endArrow=block;endFill=1;strokeColor=#333333;strokeWidth=1.5;{FONT}fontSize=12;fontStyle=2;labelBackgroundColor=#FFFFFF;"
        st += "dashed=1;" if dashed else ""
        for k, v in (("exitX", ex), ("exitY", ey), ("entryX", nx), ("entryY", ny)):
            if v is not None:
                st += f"{k}={v};"
        geo = '<mxGeometry relative="1" as="geometry">' + (
            "<Array as=\"points\">" + "".join(f'<mxPoint x="{x}" y="{y}"/>' for x, y in pts) + "</Array>" if pts else "") + "</mxGeometry>"
        self.cells.append(f'<mxCell id="{i}" value="{escape(label)}" style="{st}" edge="1" parent="1" source="{a}" target="{b}">{geo}</mxCell>')

    def legend(self, y, items, x0=20, step=None):
        self.text(x0, y, 110, 30, "<b>Chú giải màu:</b>", 13, italic=False, align="left", color="#000000")
        step = step or (self.w - 150) // len(items)
        for k, (kind, t) in enumerate(items):
            x = x0 + 120 + k * step
            f, s = C[kind]
            self._v("", f"rounded=1;html=1;fillColor={f};strokeColor={s};strokeWidth=1.5;" + ("dashed=1;" if kind == "label" else ""), x, y + 5, 22, 20)
            self.text(x + 28, y, step - 32, 30, t, 13, italic=False, align="left", color="#000000")

    def save(self):
        xml = (f'<mxfile host="app.diagrams.net"><diagram name="{self.name}" id="{self.name}"><mxGraphModel dx="1200" dy="800" grid="1" gridSize="10" '
               f'guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="{self.w}" pageHeight="{self.h}" math="0" shadow="0">'
               '<root><mxCell id="0"/><mxCell id="1" parent="0"/>' + "".join(self.cells) + "</root></mxGraphModel></diagram></mxfile>")
        p = os.path.join(OUT, self.name + ".drawio")
        open(p, "w", encoding="utf-8").write(xml)
        return p
