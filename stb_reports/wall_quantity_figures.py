"""Plan figures for the wall-quantity report (耐力壁配置図・四分割線, 柱接合部図).

A figure is built once as a ``Scene`` of drawing primitives in pixel units
(origin at top left, y down) and rendered either to SVG (HTML report) or onto a
ReportLab canvas (PDF calculation book).
"""

from dataclasses import dataclass
import html
import dataclasses
from typing import List, Optional, Tuple

WIDTH_PX = 680.0
MARGIN_PX = 56.0
COLOR_X = "#1f6feb"      # X方向の壁
COLOR_Y = "#d1242f"      # Y方向の壁
COLOR_QUASI = "#8c959f"
COLOR_OUTLINE = "#24292f"
COLOR_GRID = "#afb8c1"
COLOR_TEXT = "#24292f"
BLACK = "#000000"
WHITE = "#ffffff"


# ---------------------------------------------------------------------------
# Scene primitives


@dataclass(frozen=True)
class Line:
    x1: float
    y1: float
    x2: float
    y2: float
    color: str
    width: float
    dash: Tuple[float, ...] = ()
    opacity: float = 1.0


@dataclass(frozen=True)
class Polygon:
    points: Tuple[Tuple[float, float], ...]
    stroke: str
    width: float
    fill: Optional[str] = None
    dash: Tuple[float, ...] = ()


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float
    stroke: str
    width: float
    fill: Optional[str] = None


@dataclass(frozen=True)
class Circle:
    cx: float
    cy: float
    r: float
    stroke: str
    width: float
    fill: Optional[str] = None


@dataclass(frozen=True)
class Label:
    x: float
    y: float
    text: str
    size: float = 11.0
    anchor: str = "middle"
    color: str = COLOR_TEXT
    bold: bool = False


@dataclass(frozen=True)
class Scene:
    width: float
    height: float
    title: str
    items: Tuple[object, ...]


# ---------------------------------------------------------------------------
# Geometry


class _Frame:
    def __init__(self, bounds):
        minx, miny, maxx, maxy = bounds
        span_x = max(maxx - minx, 1.0)
        span_y = max(maxy - miny, 1.0)
        self.scale = (WIDTH_PX - 2 * MARGIN_PX) / span_x
        self.minx, self.maxy = minx, maxy
        self.width = WIDTH_PX
        self.height = span_y * self.scale + 2 * MARGIN_PX

    def pt(self, x, y):
        return (MARGIN_PX + (x - self.minx) * self.scale, MARGIN_PX + (self.maxy - y) * self.scale)


def _story_polygons(project, story) -> Tuple[Tuple[Tuple[float, float], ...], ...]:
    for st in project.wall_quantity.stories:
        if st.story == story:
            return st.plan_polygons
    return ()


def _bounds(project, summary, story):
    xs, ys = [], []
    for st in project.wall_quantity.stories:
        for poly in st.plan_polygons:
            xs.extend(p[0] for p in poly)
            ys.extend(p[1] for p in poly)
    for w in summary.walls:
        if w.end_a is not None:
            xs.extend([w.end_a[0], w.end_b[0]])
            ys.extend([w.end_a[1], w.end_b[1]])
    if not xs:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _poly(frame, poly):
    return tuple(frame.pt(x, y) for x, y in poly)


def _base(project, summary, story, frame) -> List[object]:
    out = []
    # grid lines
    for g in project.grids:
        if g.direction == "x":
            x0, _y0 = frame.pt(g.coordinate, frame.maxy)
            out.append(Line(x0, MARGIN_PX - 18, x0, frame.height - MARGIN_PX + 18, COLOR_GRID, 0.8, (6, 3, 1, 3)))
            out.append(Label(x0, frame.height - MARGIN_PX + 32, g.name, 10, color="#57606a"))
        else:
            _x, y0 = frame.pt(frame.minx, g.coordinate)
            out.append(Line(MARGIN_PX - 18, y0, frame.width - MARGIN_PX + 18, y0, COLOR_GRID, 0.8, (6, 3, 1, 3)))
            out.append(Label(MARGIN_PX - 24, y0 + 4, g.name, 10, anchor="end", color="#57606a"))
    # outlines: this story solid; the story above dashed (on 1F of a two-story building)
    for poly in _story_polygons(project, story):
        out.append(Polygon(_poly(frame, poly), COLOR_OUTLINE, 1.4, fill="#f6f8fa"))
    names = [d.story for d in summary.seismic.stories]
    if len(names) == 2 and story == names[0]:
        for poly in _story_polygons(project, names[1]):
            out.append(Polygon(_poly(frame, poly), "#57606a", 1.0, dash=(5, 4)))
    return out


def _wall_lines(frame, walls, thin=False) -> List[object]:
    out = []
    for w in walls:
        if w.end_a is None:
            continue
        (x1, y1), (x2, y2) = frame.pt(*w.end_a), frame.pt(*w.end_b)
        if w.source == "QUASI":
            color, dash = COLOR_QUASI, (4, 3)
        else:
            color, dash = (COLOR_X if w.direction == "x" else COLOR_Y), ()
        if thin:
            color = "#6e7781"
        out.append(Line(x1, y1, x2, y2, color, 2.0 if thin else 5.0, dash))
        if not thin:
            mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
            label = "{0:g}".format(round(w.multiplier, 2))
            if w.direction == "x":
                out.append(Label(mx, my - 7, label, 9, color=color))
            else:
                out.append(Label(mx + 7, my + 3, label, 9, anchor="start", color=color))
    return out


def _legend(frame, items, note=""):
    out = []
    y = frame.height + 10
    x = MARGIN_PX
    for color, dash, label in items:
        out.append(Line(x, y - 4, x + 18, y - 4, color, 4.0, dash))
        out.append(Label(x + 24, y, label, 9, anchor="start"))
        x += 24 + 10.5 * len(label) + 18
    if note:
        out.append(Label(x, y, note, 9, anchor="start", color="#57606a"))
    return out


# ---------------------------------------------------------------------------
# Scenes


def wall_plan_scene(project, summary, story) -> Optional[Scene]:
    bounds = _bounds(project, summary, story)
    if bounds is None:
        return None
    frame = _Frame(bounds)
    parts = _base(project, summary, story, frame)
    # quarter lines from the 四分割法 result
    if summary.balance is not None:
        for c in summary.balance.checks:
            if c.story != story:
                continue
            color = COLOR_X if c.direction == "x" else COLOR_Y
            for strip, inner in ((c.strips[0], c.strips[0].band[1]), (c.strips[1], c.strips[1].band[0])):
                label = "1/4 ({0})".format(strip.side)
                if c.direction == "x":
                    _x0, py = frame.pt(frame.minx, inner)
                    parts.append(Line(MARGIN_PX - 6, py, frame.width - MARGIN_PX + 6, py, color, 1.0, (3, 3), 0.8))
                    parts.append(Label(frame.width - MARGIN_PX + 10, py + 4, label, 9, anchor="start", color=color))
                else:
                    px, _y0 = frame.pt(inner, frame.maxy)
                    parts.append(Line(px, MARGIN_PX - 6, px, frame.height - MARGIN_PX + 6, color, 1.0, (3, 3), 0.8))
                    parts.append(Label(px, MARGIN_PX - 10, label, 9, color=color))
    walls = [w for w in summary.walls if w.story == story]
    parts.extend(_wall_lines(frame, walls))
    # column marks at wall ends
    seen = set()
    for w in walls:
        if w.end_a is None or w.source != "WWLL":
            continue
        for p in (w.end_a, w.end_b):
            key = (round(p[0], 3), round(p[1], 3))
            if key in seen:
                continue
            seen.add(key)
            px, py = frame.pt(*p)
            parts.append(Rect(px - 3, py - 3, 6, 6, COLOR_OUTLINE, 1.0, fill="#ffffff"))
    parts.extend(_legend(frame, [
        (COLOR_X, (), "X方向 耐力壁（数値は採用倍率）"),
        (COLOR_Y, (), "Y方向 耐力壁"),
        (COLOR_QUASI, (4, 3), "準耐力壁等"),
    ]))
    return Scene(frame.width, frame.height + 20, "{0}階 耐力壁配置図".format(story), tuple(parts))


def _black_and_white(item):
    """The item drawn in black, with nothing filled in grey."""

    if isinstance(item, (Line, Label)):
        return dataclasses.replace(item, color=BLACK)
    if isinstance(item, Polygon):
        return dataclasses.replace(item, stroke=BLACK, fill=None)
    return item


def n_value_plan_scene(project, summary, story) -> Optional[Scene]:
    """The joint of each column, in black and white (the joint is read from its mark, not a colour)."""

    if summary.n_values is None:
        return None
    bounds = _bounds(project, summary, story)
    if bounds is None:
        return None
    frame = _Frame(bounds)
    parts = _base(project, summary, story, frame)
    parts.extend(_wall_lines(frame, [w for w in summary.walls if w.story == story], thin=True))
    parts = [_black_and_white(item) for item in parts]
    for c in summary.n_values.columns:
        if c.story != story:
            continue
        px, py = frame.pt(c.x, c.y)
        parts.append(Circle(px, py, 5, BLACK, 1.5, fill=BLACK if c.corner else WHITE))
        label = c.joint if c.joint == "要検討" else "({0})".format(c.joint)
        parts.append(Label(px + 7, py - 6, label, 10, anchor="start", color=BLACK, bold=True))
        # N <= 0: no uplift, joint (い). The value is left out; "N=-1.60" reads as 1.6 at this size.
        if c.n > 0.0:
            parts.append(Label(px + 7, py + 12, "N={0:.2f}".format(c.n), 8, anchor="start", color=BLACK))
    parts.extend(_black_and_white(item) for item in _legend(
        frame, [],
        note="○：柱　●：出隅の柱　（い）〜（ぬ）：接合部の仕様（表3-16）　N：N値（0 以下の柱は記入を省く）",
    ))
    return Scene(frame.width, frame.height + 20, "{0}階 柱頭・柱脚の接合部".format(story), tuple(parts))


# ---------------------------------------------------------------------------
# SVG


def render_wall_plan_svg(project, summary, story) -> Optional[str]:
    scene = wall_plan_scene(project, summary, story)
    return scene_to_svg(scene) if scene is not None else None


def render_n_value_plan_svg(project, summary, story) -> Optional[str]:
    scene = n_value_plan_scene(project, summary, story)
    return scene_to_svg(scene) if scene is not None else None


def _dash_attr(dash):
    return ' stroke-dasharray="{0}"'.format(" ".join("{0:g}".format(d) for d in dash)) if dash else ""


def _svg_item(item) -> str:
    if isinstance(item, Line):
        opacity = ' opacity="{0:g}"'.format(item.opacity) if item.opacity != 1.0 else ""
        return ('<line x1="{0:.1f}" y1="{1:.1f}" x2="{2:.1f}" y2="{3:.1f}" stroke="{4}" stroke-width="{5:g}"'
                ' stroke-linecap="butt"{6}{7}/>').format(item.x1, item.y1, item.x2, item.y2, item.color, item.width,
                                                         _dash_attr(item.dash), opacity)
    if isinstance(item, Polygon):
        d = "M" + " L".join("{0:.1f},{1:.1f}".format(x, y) for x, y in item.points) + " Z"
        return '<path d="{0}" fill="{1}" stroke="{2}" stroke-width="{3:g}"{4}/>'.format(
            d, item.fill or "none", item.stroke, item.width, _dash_attr(item.dash))
    if isinstance(item, Rect):
        return '<rect x="{0:.1f}" y="{1:.1f}" width="{2:g}" height="{3:g}" fill="{4}" stroke="{5}" stroke-width="{6:g}"/>'.format(
            item.x, item.y, item.w, item.h, item.fill or "none", item.stroke, item.width)
    if isinstance(item, Circle):
        return '<circle cx="{0:.1f}" cy="{1:.1f}" r="{2:g}" fill="{3}" stroke="{4}" stroke-width="{5:g}"/>'.format(
            item.cx, item.cy, item.r, item.fill or "none", item.stroke, item.width)
    if isinstance(item, Label):
        return ('<text x="{0:.1f}" y="{1:.1f}" font-size="{2:g}" text-anchor="{3}" fill="{4}" font-weight="{5}">{6}</text>'
                .format(item.x, item.y, item.size, item.anchor, item.color, "bold" if item.bold else "normal",
                        html.escape(item.text)))
    raise TypeError("Unknown scene item: " + repr(item))


def scene_to_svg(scene: Scene) -> str:
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {0:.0f} {1:.0f}" width="{0:.0f}" height="{1:.0f}" '
            'role="img" aria-label="{2}" font-family="sans-serif">'
            '<rect width="100%" height="100%" fill="#fff"/>{3}</svg>').format(
        scene.width, scene.height, html.escape(scene.title), "".join(_svg_item(i) for i in scene.items))


# ---------------------------------------------------------------------------
# ReportLab canvas


def draw_scene(c, scene: Scene, width, height, font="Helvetica", font_bold="Helvetica-Bold"):
    """Paint ``scene`` scaled to fit ``width`` x ``height`` points (origin bottom left), centred."""

    from reportlab.lib.colors import HexColor

    scale = min(width / scene.width, height / scene.height)
    ox = (width - scene.width * scale) / 2.0
    oy = (height - scene.height * scale) / 2.0

    def pt(x, y):
        return ox + x * scale, oy + (scene.height - y) * scale

    def stroke(color, line_width, dash=(), opacity=1.0):
        c.setStrokeColor(HexColor(color), alpha=opacity)
        c.setLineWidth(line_width * scale)
        if dash:
            c.setDash([d * scale for d in dash])
        else:
            c.setDash()

    c.saveState()
    c.setLineCap(0)
    for item in scene.items:
        if isinstance(item, Line):
            stroke(item.color, item.width, item.dash, item.opacity)
            x1, y1 = pt(item.x1, item.y1)
            x2, y2 = pt(item.x2, item.y2)
            c.line(x1, y1, x2, y2)
        elif isinstance(item, Polygon):
            stroke(item.stroke, item.width, item.dash)
            path = c.beginPath()
            for i, (x, y) in enumerate(item.points):
                px, py = pt(x, y)
                if i == 0:
                    path.moveTo(px, py)
                else:
                    path.lineTo(px, py)
            path.close()
            if item.fill:
                c.setFillColor(HexColor(item.fill))
            c.drawPath(path, stroke=1, fill=1 if item.fill else 0)
        elif isinstance(item, Rect):
            stroke(item.stroke, item.width)
            if item.fill:
                c.setFillColor(HexColor(item.fill))
            x, y = pt(item.x, item.y + item.h)
            c.rect(x, y, item.w * scale, item.h * scale, stroke=1, fill=1 if item.fill else 0)
        elif isinstance(item, Circle):
            stroke(item.stroke, item.width)
            if item.fill:
                c.setFillColor(HexColor(item.fill))
            x, y = pt(item.cx, item.cy)
            c.circle(x, y, item.r * scale, stroke=1, fill=1 if item.fill else 0)
        elif isinstance(item, Label):
            c.setFillColor(HexColor(item.color))
            c.setFont(font_bold if item.bold else font, item.size * scale)
            x, y = pt(item.x, item.y)
            if item.anchor == "start":
                c.drawString(x, y, item.text)
            elif item.anchor == "end":
                c.drawRightString(x, y, item.text)
            else:
                c.drawCentredString(x, y, item.text)
    c.restoreState()
