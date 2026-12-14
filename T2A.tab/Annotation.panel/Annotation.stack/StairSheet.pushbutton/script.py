# -*- coding: utf-8 -*-
"""Tạo mặt bằng + 4 mặt cắt cho thang bộ và dàn vào sheet.

Quy trình:
 1. Chọn 1 hoặc nhiều Stairs chồng nhau theo phương đứng.
 2. Mặt bằng A tại Base Level của thang thấp nhất, crop = mép thang + 500,
    annotation crop = crop + 500.
 3. 4 mặt cắt: 2 dọc theo bản thang, 2 ngang qua chiếu tới / chiếu nghỉ,
    chiều cao từ (đáy thang - 500) đến (sàn mái che thang + 500).
 4. Mỗi cao độ xuất phát / kết thúc / chiếu nghỉ -> 1 mặt bằng (cùng loại,
    cùng crop như mặt bằng A) trên level gần nhất phía dưới, View Range
    Top +2000 / Cut +1200 / Bottom -2000 / Depth -2000 so với chiếu nghỉ.
 5. Đặt tên: <Tên thang> - <Level>  (+ MID LANDING LEVEL nếu > 500 mm).
 6. Dàn view vào khoảng trống lớn nhất của Title Block, chia lưới đều,
    kẻ đường Thin Lines, view ở giữa ô; mặt bằng và mặt cắt ở các sheet riêng.
"""
__title__ = "Stair\nSheet"
__author__ = "T2A"

import math
import os
import tempfile
import traceback

from pyrevit import revit, forms, script
from Autodesk.Revit.DB import (
    BuiltInCategory, BuiltInParameter, BoundingBoxIntersectsFilter,
    BoundingBoxXYZ, Element, ElementId, ElementMulticategoryFilter, ElementType,
    FamilySymbol, FilteredElementCollector, GeometryInstance, GraphicsStyleType,
    Level, Line, Options, Outline, PlanViewPlane, PolyLine, Solid, Transaction,
    Transform, View, ViewDetailLevel, ViewFamily, ViewFamilyType, ViewPlan,
    ViewSection, ViewSheet, ViewType, Viewport, XYZ,
)
from Autodesk.Revit.DB.Architecture import Stairs
from Autodesk.Revit.UI import TaskDialog
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType
from System.Collections.Generic import List

try:
    from Autodesk.Revit.DB.Architecture import MultistoryStairs
except Exception:
    MultistoryStairs = None

doc = revit.doc
uidoc = revit.uidoc
LOG_PATH = os.path.join(tempfile.gettempdir(), "StairSheet_log.txt")

# ---------------------------------------------------------------- hằng số
MM = 1.0 / 304.8
CROP_OFFSET = 500 * MM        # crop region kéo ra từ mép thang
ANNO_OFFSET = 500 * MM        # annotation crop kéo ra từ crop region
SEC_BELOW = 500 * MM          # mặt cắt: dưới điểm thấp nhất của thang
SEC_ABOVE = 500 * MM          # mặt cắt: trên sàn mái che thang
SEC_OUTSIDE = 250 * MM        # mặt cắt ngang đặt ra ngoài mép thang để cắt qua bản chiếu tới (sàn)
VR_TOP, VR_CUT, VR_BOTTOM = 2000 * MM, 1200 * MM, -2000 * MM
NAME_NEAR = 500 * MM          # <= 500 mm so với level -> tên tầng
MERGE_TOL = 50 * MM           # gộp các cao độ chiếu nghỉ trùng nhau (thang chồng)
POS_TOL = 300 * MM            # gộp vị trí bản thang / chiếu nghỉ trên mặt bằng
CELL_PAD = 6 * MM             # khoảng hở tối thiểu giữa view và đường lưới
AREA_PAD = 2 * MM             # lùi vào trong khung vẽ của title block
MIN_SEG = 15 * MM             # bỏ qua nét ngắn (chữ, logo) khi dò khung vẽ

DEFAULT_VP_TYPE = "A_LAYOUT PLAN VIEW TITLE"
NO_LEGEND = u"<Không đặt legend>"


# ---------------------------------------------------------------- tiện ích
def name_of(e):
    try:
        return e.Name
    except Exception:
        return Element.Name.__get__(e)


def eid_int(eid):
    try:
        return eid.Value
    except Exception:
        return eid.IntegerValue


def symbol_label(sym):
    return u"{} : {}".format(sym.Family.Name, name_of(sym))


def unique_view_name(name, used):
    base, n, cand = name, 2, name
    while cand.upper() in used:
        cand = u"{} ({})".format(base, n)
        n += 1
    used.add(cand.upper())
    return cand


def merge_values(values, tol):
    out = []
    for v in sorted(values):
        if not out or v - out[-1] > tol:
            out.append(v)
    return out


def geo_points(elem):
    """Lấy các điểm trên cạnh solid (mức Fine) để xác định đường bao thang."""
    opt = Options()
    opt.DetailLevel = ViewDetailLevel.Fine
    pts = []

    def walk(geo):
        if geo is None:
            return
        for g in geo:
            if isinstance(g, Solid):
                if g.Volume <= 0:
                    continue
                for edge in g.Edges:
                    for p in edge.Tessellate():
                        pts.append(p)
            elif isinstance(g, GeometryInstance):
                walk(g.GetInstanceGeometry())

    try:
        walk(elem.get_Geometry(opt))
    except Exception:
        pass
    if not pts:
        bb = elem.get_BoundingBox(None)
        if bb:
            for x in (bb.Min.X, bb.Max.X):
                for y in (bb.Min.Y, bb.Max.Y):
                    for z in (bb.Min.Z, bb.Max.Z):
                        pts.append(XYZ(x, y, z))
    return pts


# ---------------------------------------------------------------- chọn thang
class StairFilter(ISelectionFilter):
    def AllowElement(self, e):
        if isinstance(e, Stairs):
            return True
        return MultistoryStairs is not None and isinstance(e, MultistoryStairs)

    def AllowReference(self, ref, pt):
        return False


def expand_stairs(elems):
    out, seen = [], set()
    for e in elems:
        items = []
        if isinstance(e, Stairs):
            items = [e]
        elif MultistoryStairs is not None and isinstance(e, MultistoryStairs):
            items = [doc.GetElement(i) for i in e.GetAllStairsIds()]
        for s in items:
            k = eid_int(s.Id)
            if s is not None and k not in seen:
                seen.add(k)
                out.append(s)
    return out


def pick_stairs():
    try:
        refs = uidoc.Selection.PickObjects(
            ObjectType.Element, StairFilter(),
            u"Chọn thang bộ (có thể chọn nhiều thang chồng nhau), bấm Finish")
    except Exception:
        return None
    return expand_stairs([doc.GetElement(r) for r in refs])


# ---------------------------------------------------------------- dữ liệu thang
def levels_sorted():
    lv = [l for l in FilteredElementCollector(doc).OfClass(Level)]
    return sorted(lv, key=lambda l: l.ProjectElevation)


def level_at_or_below(levels, z):
    best = None
    for l in levels:
        if l.ProjectElevation <= z + 10 * MM:
            best = l
    return best or levels[0]


def stair_base_top(st):
    """Cao độ (toạ độ nội bộ) chân và đỉnh thang."""
    bb = st.get_BoundingBox(None)
    base = top = None
    try:
        lvl = doc.GetElement(st.get_Parameter(BuiltInParameter.STAIRS_BASE_LEVEL_PARAM).AsElementId())
        off = st.get_Parameter(BuiltInParameter.STAIRS_BASE_OFFSET).AsDouble()
        base = lvl.ProjectElevation + off
    except Exception:
        base = bb.Min.Z if bb else 0.0
    try:
        top = base + st.Height
    except Exception:
        top = bb.Max.Z if bb else base
    return base, top


class StairSet(object):
    def __init__(self, stairs):
        self.stairs = stairs
        self.points = []
        self.runs = []        # (length, dir XYZ, mid XYZ)
        self.landings = []    # (center XYZ, top z)
        self.bases, self.tops = [], []
        for st in stairs:
            b, t = stair_base_top(st)
            self.bases.append(b)
            self.tops.append(t)
            self.points.extend(geo_points(st))
            for rid in st.GetStairsRuns():
                run = doc.GetElement(rid)
                self.points.extend(geo_points(run))
                self._add_run(run)
            for lid in st.GetStairsLandings():
                ld = doc.GetElement(lid)
                self.points.extend(geo_points(ld))
                bb = ld.get_BoundingBox(None)
                if bb:
                    self.landings.append(((bb.Min + bb.Max) * 0.5, bb.Max.Z))
        self.z_min = min(self.bases)
        self.z_top = max(self.tops)
        self._frame()

    def _add_run(self, run):
        try:
            loop = run.GetStairsPath()
        except Exception:
            return
        length, first_dir, ends = 0.0, None, []
        for c in loop:
            p0, p1 = c.GetEndPoint(0), c.GetEndPoint(1)
            ends.extend([p0, p1])
            length += c.Length
            if first_dir is None and isinstance(c, Line):
                d = XYZ(p1.X - p0.X, p1.Y - p0.Y, 0)
                if d.GetLength() > 1e-6:
                    first_dir = d.Normalize()
        if not ends:
            return
        mid = XYZ(sum(p.X for p in ends) / len(ends), sum(p.Y for p in ends) / len(ends), 0)
        self.runs.append((length, first_dir, mid))

    def _frame(self):
        """u = phương bản thang dài nhất, v = phương vuông góc."""
        dirs = [r for r in self.runs if r[1] is not None]
        if dirs:
            u = max(dirs, key=lambda r: r[0])[1]
        else:
            xs = [p.X for p in self.points]
            ys = [p.Y for p in self.points]
            u = XYZ.BasisX if (max(xs) - min(xs)) >= (max(ys) - min(ys)) else XYZ.BasisY
        self.u = u
        self.v = XYZ(-u.Y, u.X, 0)
        us = [self.pu(p) for p in self.points]
        vs = [self.pv(p) for p in self.points]
        self.umin, self.umax = min(us), max(us)
        self.vmin, self.vmax = min(vs), max(vs)

    def pu(self, p):
        return p.X * self.u.X + p.Y * self.u.Y

    def pv(self, p):
        return p.X * self.v.X + p.Y * self.v.Y

    def uv_to_xy(self, uu, vv):
        return XYZ(self.u.X * uu + self.v.X * vv, self.u.Y * uu + self.v.Y * vv, 0)

    # cao độ các bản chiếu tới / chiếu nghỉ
    def reference_elevations(self):
        vals = list(self.bases) + list(self.tops) + [lt for _, lt in self.landings]
        return merge_values(vals, MERGE_TOL)

    # vị trí 2 mặt cắt dọc (theo v)
    def long_positions(self):
        vpos = merge_values([self.pv(m) for _, _, m in self.runs], POS_TOL)
        if len(vpos) >= 2:
            return [vpos[0], vpos[-1]]
        vc = (self.vmin + self.vmax) / 2.0
        w = self.vmax - self.vmin
        return [vc - w / 4.0, vc + w / 4.0]

    # vị trí 2 mặt cắt ngang (theo u)
    def cross_positions(self):
        uc = (self.umin + self.umax) / 2.0
        lus = merge_values([self.pu(c) for c, _ in self.landings], POS_TOL)
        hi = [x for x in lus if x >= uc]
        lo = [x for x in lus if x < uc]
        p_lo = min(lo) if lo else self.umin - SEC_OUTSIDE
        p_hi = max(hi) if hi else self.umax + SEC_OUTSIDE
        return [p_lo, p_hi]

    def roof_top(self, levels):
        """Mặt trên sàn/mái che phía trên thang cao nhất."""
        z_from = self.z_top + 500 * MM
        pts = [self.uv_to_xy(a, b) for a in (self.umin, self.umax) for b in (self.vmin, self.vmax)]
        xs, ys = [p.X for p in pts], [p.Y for p in pts]
        shrink = 100 * MM
        outline = Outline(XYZ(min(xs) + shrink, min(ys) + shrink, z_from),
                          XYZ(max(xs) - shrink, max(ys) - shrink, z_from + 30000 * MM))
        cats = List[BuiltInCategory]([BuiltInCategory.OST_Floors, BuiltInCategory.OST_Roofs])
        col = (FilteredElementCollector(doc)
               .WherePasses(ElementMulticategoryFilter(cats))
               .WhereElementIsNotElementType()
               .WherePasses(BoundingBoxIntersectsFilter(outline)))
        best = None
        for e in col:
            bb = e.get_BoundingBox(None)
            if bb and bb.Min.Z >= z_from - 1 * MM:
                if best is None or bb.Min.Z < best.Min.Z:
                    best = bb
        if best:
            return best.Max.Z, True
        for l in levels:
            if l.ProjectElevation > z_from:
                return l.ProjectElevation, False
        return self.z_top + 3000 * MM, False


# ---------------------------------------------------------------- thiết lập view
def try_set(fn, warn, msg):
    try:
        fn()
        return True
    except Exception as ex:
        warn.append(u"{}: {}".format(msg, ex))
        return False


def prep_view(view, opts, warn):
    if opts["no_template"]:
        try_set(lambda: setattr(view, "ViewTemplateId", ElementId.InvalidElementId), warn,
                u"Không gỡ được template " + view.Name)
    try_set(lambda: setattr(view, "Scale", opts["scale"]), warn, u"Không đặt được tỉ lệ " + view.Name)


def set_annotation_crop(view, warn):
    def _do():
        p = view.get_Parameter(BuiltInParameter.VIEWER_ANNOTATION_CROP_ACTIVE)
        if p and not p.IsReadOnly:
            p.Set(1)
        mgr = view.GetCropRegionShapeManager()
        mgr.LeftAnnotationCropOffset = ANNO_OFFSET
        mgr.RightAnnotationCropOffset = ANNO_OFFSET
        mgr.TopAnnotationCropOffset = ANNO_OFFSET
        mgr.BottomAnnotationCropOffset = ANNO_OFFSET
    try_set(_do, warn, u"Annotation crop " + view.Name)


def set_plan_crop(view, sset, warn):
    view.CropBoxActive = True
    bb = view.CropBox
    inv = bb.Transform.Inverse
    loc = [inv.OfPoint(XYZ(p.X, p.Y, 0)) for p in sset.points]
    xs, ys = [p.X for p in loc], [p.Y for p in loc]
    bb.Min = XYZ(min(xs) - CROP_OFFSET, min(ys) - CROP_OFFSET, bb.Min.Z)
    bb.Max = XYZ(max(xs) + CROP_OFFSET, max(ys) + CROP_OFFSET, bb.Max.Z)
    view.CropBox = bb
    view.CropBoxVisible = True
    set_annotation_crop(view, warn)


def set_view_range(view, level, landing_z, warn):
    def _do():
        vr = view.GetViewRange()
        d = landing_z - level.ProjectElevation
        for plane, off in ((PlanViewPlane.TopClipPlane, d + VR_TOP),
                           (PlanViewPlane.CutPlane, d + VR_CUT),
                           (PlanViewPlane.BottomClipPlane, d + VR_BOTTOM),
                           (PlanViewPlane.ViewDepthPlane, d + VR_BOTTOM)):
            vr.SetLevelId(plane, level.Id)
            vr.SetOffset(plane, off)
        view.SetViewRange(vr)
    try_set(_do, warn, u"View Range {} (view template đang khoá View Range?)".format(view.Name))


def create_plans(sset, opts, levels, used, warn):
    plans = []
    for z in sset.reference_elevations():
        lvl = level_at_or_below(levels, z)
        v = ViewPlan.Create(doc, opts["plan_type"].Id, lvl.Id)
        prep_view(v, opts, warn)
        set_plan_crop(v, sset, warn)
        set_view_range(v, lvl, z, warn)
        name = u"{} - {}".format(opts["stair_name"], name_of(lvl))
        if z - lvl.ProjectElevation > NAME_NEAR:
            name += u" MID LANDING LEVEL"
        v.Name = unique_view_name(name.upper(), used)
        plans.append(v)
    return plans


def create_section(sset, opts, origin, look, z_bot, z_top, name, used, warn):
    bz = look.Negate()               # camera nhìn theo -BasisZ
    by = XYZ.BasisZ
    bx = by.CrossProduct(bz)
    t = Transform.CreateTranslation(XYZ(origin.X, origin.Y, 0))
    t.BasisX = bx
    t.BasisY = by
    t.BasisZ = bz
    xs, depth = [], 0.0
    for p in sset.points:
        d = XYZ(p.X - origin.X, p.Y - origin.Y, 0)
        xs.append(d.DotProduct(bx))
        depth = max(depth, d.DotProduct(look))
    box = BoundingBoxXYZ()
    box.Transform = t
    box.Min = XYZ(min(xs) - CROP_OFFSET, z_bot, -(max(depth, 0) + CROP_OFFSET))
    box.Max = XYZ(max(xs) + CROP_OFFSET, z_top, 0)
    v = ViewSection.CreateSection(doc, opts["section_type"].Id, box)
    prep_view(v, opts, warn)
    v.CropBoxActive = True
    v.CropBoxVisible = True
    set_annotation_crop(v, warn)
    v.Name = unique_view_name(name.upper(), used)
    return v


def create_sections(sset, opts, levels, used, warn):
    z_bot = sset.z_min - SEC_BELOW
    roof, found = sset.roof_top(levels)
    if not found:
        warn.append(u"Không tìm thấy sàn/mái che phía trên thang - dùng level kế trên để giới hạn mặt cắt.")
    z_top = roof + SEC_ABOVE
    uc = (sset.umin + sset.umax) / 2.0
    vc = (sset.vmin + sset.vmax) / 2.0
    secs, k = [], 1
    for vp in sset.long_positions():                     # mặt cắt dọc
        origin = sset.uv_to_xy(uc, vp)
        look = sset.v if vp <= vc else sset.v.Negate()
        secs.append(create_section(sset, opts, origin, look, z_bot, z_top,
                                   u"{} - SECTION {}".format(opts["stair_name"], k), used, warn))
        k += 1
    for up in sset.cross_positions():                    # mặt cắt ngang
        origin = sset.uv_to_xy(up, vc)
        look = sset.u if up <= uc else sset.u.Negate()
        secs.append(create_section(sset, opts, origin, look, z_bot, z_top,
                                   u"{} - SECTION {}".format(opts["stair_name"], k), used, warn))
        k += 1
    return secs


# ---------------------------------------------------------------- title block
def tb_segments(tb, sheet):
    opt = Options()
    opt.View = sheet
    segs = []

    def add(p0, p1):
        segs.append((p0.X, p0.Y, p1.X, p1.Y))

    def walk(geo):
        if geo is None:
            return
        for g in geo:
            if isinstance(g, Line):
                add(g.GetEndPoint(0), g.GetEndPoint(1))
            elif isinstance(g, PolyLine):
                c = g.GetCoordinates()
                for i in range(c.Count - 1):
                    add(c[i], c[i + 1])
            elif isinstance(g, GeometryInstance):
                walk(g.GetInstanceGeometry())

    walk(tb.get_Geometry(opt))
    return segs


def drawing_area(tb, sheet):
    """Hình chữ nhật trống lớn nhất được bao kín bởi các nét của title block."""
    tol = 0.2 * MM
    rnd = lambda a: round(a / tol) * tol
    vert, hori = {}, {}
    xs, ys = set(), set()
    for x0, y0, x1, y1 in tb_segments(tb, sheet):
        if abs(x0 - x1) < tol and abs(y1 - y0) > MIN_SEG:
            x = rnd(x0)
            vert.setdefault(x, []).append((min(y0, y1) - tol, max(y0, y1) + tol))
            xs.add(x); ys.add(rnd(y0)); ys.add(rnd(y1))
        elif abs(y0 - y1) < tol and abs(x1 - x0) > MIN_SEG:
            y = rnd(y0)
            hori.setdefault(y, []).append((min(x0, x1) - tol, max(x0, x1) + tol))
            ys.add(y); xs.add(rnd(x0)); xs.add(rnd(x1))
    xs, ys = sorted(xs), sorted(ys)
    nx, ny = len(xs) - 1, len(ys) - 1
    if nx < 1 or ny < 1:
        return None

    def covered(d, key, mid):
        return any(a <= mid <= b for a, b in d.get(key, ()))

    def wall_x(i, j):  # nét đứng tại xs[i], hàng ô j
        return covered(vert, xs[i], (ys[j] + ys[j + 1]) / 2.0)

    def wall_y(j, i):  # nét ngang tại ys[j], cột ô i
        return covered(hori, ys[j], (xs[i] + xs[i + 1]) / 2.0)

    comp = {}
    best = None
    next_id = 0
    for si in range(nx):
        for sj in range(ny):
            if (si, sj) in comp:
                continue
            next_id += 1
            cid = next_id
            stack, cells, is_open, area = [(si, sj)], [], False, 0.0
            comp[(si, sj)] = cid
            while stack:
                i, j = stack.pop()
                cells.append((i, j))
                area += (xs[i + 1] - xs[i]) * (ys[j + 1] - ys[j])
                for di, dj in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    ni, nj = i + di, j + dj
                    if di:
                        blocked = wall_x(max(i, ni), j)
                    else:
                        blocked = wall_y(max(j, nj), i)
                    if blocked:
                        continue
                    if ni < 0 or nj < 0 or ni >= nx or nj >= ny:
                        is_open = True
                        continue
                    if (ni, nj) not in comp:
                        comp[(ni, nj)] = cid
                        stack.append((ni, nj))
            if not is_open and (best is None or area > best[0]):
                best = (area, set(cells))
    if best is None:
        return None
    cells = best[1]
    # hình chữ nhật lớn nhất nằm trong vùng đó
    rect, rect_area = None, 0.0
    for i1 in range(nx):
        ok = [True] * ny
        for i2 in range(i1, nx):
            for j in range(ny):
                ok[j] = ok[j] and (i2, j) in cells
            w = xs[i2 + 1] - xs[i1]
            j = 0
            while j < ny:
                if not ok[j]:
                    j += 1
                    continue
                j0 = j
                while j < ny and ok[j]:
                    j += 1
                h = ys[j] - ys[j0]
                if w * h > rect_area:
                    rect_area = w * h
                    rect = (xs[i1], ys[j0], xs[i2 + 1], ys[j])
    return rect


# ---------------------------------------------------------------- dàn sheet
def vp_extent(vp):
    """(minx, miny, maxx, maxy) gồm cả khung view và tên view."""
    o = vp.GetBoxOutline()
    xs, ys = [o.MinimumPoint.X, o.MaximumPoint.X], [o.MinimumPoint.Y, o.MaximumPoint.Y]
    try:
        lo = vp.GetLabelOutline()
        if lo and not lo.IsEmpty:
            xs += [lo.MinimumPoint.X, lo.MaximumPoint.X]
            ys += [lo.MinimumPoint.Y, lo.MaximumPoint.Y]
    except Exception:
        pass
    return min(xs), min(ys), max(xs), max(ys)


def move_vp(vp, target_cx, target_cy, align="center"):
    """Dời viewport để tâm (hoặc góc dưới-phải) của phần bao ngoài trùng điểm đích."""
    x0, y0, x1, y1 = vp_extent(vp)
    c = vp.GetBoxCenter()
    if align == "br":
        dx, dy = target_cx - x1, target_cy - y0
    else:
        dx, dy = target_cx - (x0 + x1) / 2.0, target_cy - (y0 + y1) / 2.0
    vp.SetBoxCenter(XYZ(c.X + dx, c.Y + dy, c.Z))


def best_grid(sizes, W, H):
    best = None
    n = len(sizes)
    for cols in range(1, n + 1):
        rows = int(math.ceil(float(n) / cols))
        cw, ch = W / cols, H / rows
        fit = min(min((cw - 2 * CELL_PAD) / max(w, 1e-6), (ch - 2 * CELL_PAD) / max(h, 1e-6))
                  for w, h in sizes)
        if best is None or fit > best[0] + 1e-9:
            best = (fit, cols, rows)
    return best


def paginate(sizes, W, H):
    pages, i = [], 0
    while i < len(sizes):
        for k in range(len(sizes) - i, 0, -1):
            g = best_grid(sizes[i:i + k], W, H)
            if g[0] >= 1.0 or k == 1:
                pages.append((i, k, g))
                i += k
                break
    return pages


def thin_line_style():
    cat = doc.Settings.Categories.get_Item(BuiltInCategory.OST_Lines)
    fallback = None
    for sub in cat.SubCategories:
        n = sub.Name.lower()
        if n == "thin lines":
            return sub.GetGraphicsStyle(GraphicsStyleType.Projection)
        if "thin" in n and fallback is None:
            fallback = sub.GetGraphicsStyle(GraphicsStyleType.Projection)
    return fallback


def draw_line(sheet, p0, p1, style):
    if p0.DistanceTo(p1) < 1 * MM:
        return
    dc = doc.Create.NewDetailCurve(sheet, Line.CreateBound(p0, p1))
    if style is not None:
        dc.LineStyle = style


def new_sheet(opts, name):
    sh = ViewSheet.Create(doc, opts["titleblock"].Id)
    try:
        sh.Name = name
    except Exception:
        pass
    return sh


def sheet_area(sheet, warn):
    doc.Regenerate()
    tbs = [e for e in FilteredElementCollector(doc, sheet.Id)
           .OfCategory(BuiltInCategory.OST_TitleBlocks).WhereElementIsNotElementType()]
    if not tbs:
        return None
    tb = tbs[0]
    rect = None
    try:
        rect = drawing_area(tb, sheet)
    except Exception as ex:
        warn.append(u"Lỗi đọc nét title block: {}".format(ex))
    if rect is None or (rect[2] - rect[0]) < 50 * MM or (rect[3] - rect[1]) < 50 * MM:
        bb = tb.get_BoundingBox(sheet)
        warn.append(u"Không xác định được khung vẽ trong title block - dùng toàn bộ title block lùi 20 mm.")
        rect = (bb.Min.X + 20 * MM, bb.Min.Y + 20 * MM, bb.Max.X - 20 * MM, bb.Max.Y - 20 * MM)
    return (rect[0] + AREA_PAD, rect[1] + AREA_PAD, rect[2] - AREA_PAD, rect[3] - AREA_PAD)


def place_group(views, sheet_name, opts, line_style, warn):
    """Đặt nhóm view lên 1 hoặc nhiều sheet. Trả về danh sách sheet."""
    if not views:
        return []
    sheets = [new_sheet(opts, sheet_name)]
    area = sheet_area(sheets[0], warn)
    x0, y0, x1, y1 = area

    legend = opts["legend"]
    legend_br = opts["legend_br"] and legend is not None

    # đặt tạm toàn bộ view lên sheet đầu để đo kích thước
    vps = []
    for v in views:
        vp = Viewport.Create(doc, sheets[0].Id, v.Id, XYZ((x0 + x1) / 2, (y0 + y1) / 2, 0))
        try_set(lambda: vp.ChangeTypeId(opts["vp_type"].Id), warn, u"Viewport type " + v.Name)
        vps.append(vp)
    leg_vp = None
    if legend is not None:
        leg_vp = Viewport.Create(doc, sheets[0].Id, legend.Id, XYZ((x0 + x1) / 2, (y0 + y1) / 2, 0))
        if not legend_br:
            vps.append(leg_vp)            # legend là ô cuối của lưới
    doc.Regenerate()

    sizes = []
    for vp in vps:
        a, b, c, d = vp_extent(vp)
        sizes.append((c - a, d - b))

    # dải legend ở đáy khung vẽ
    gy0 = y0
    leg_h = 0.0
    if legend_br:
        a, b, c, d = vp_extent(leg_vp)
        leg_h = (d - b) + 2 * CELL_PAD
        gy0 = y0 + leg_h
    W, H = x1 - x0, y1 - gy0

    pages = paginate(sizes, W, H)
    for pi, (start, count, (fit, cols, rows)) in enumerate(pages):
        if pi == 0:
            sheet = sheets[0]
        else:
            sheet = new_sheet(opts, u"{} ({})".format(sheet_name, pi + 1))
            sheets.append(sheet)
        if fit < 1.0:
            warn.append(u"Sheet '{}': view lớn hơn ô lưới - cân nhắc đổi tỉ lệ hoặc khổ giấy.".format(sheet.Name))
        cw, ch = W / cols, H / rows
        for k in range(count):
            idx = start + k
            vp = vps[idx]
            if pi > 0:  # chuyển viewport sang sheet mới
                vid, tid = vp.ViewId, vp.GetTypeId()
                doc.Delete(vp.Id)
                vp = Viewport.Create(doc, sheet.Id, vid, XYZ((x0 + x1) / 2, (gy0 + y1) / 2, 0))
                try_set(lambda: vp.ChangeTypeId(tid), warn, u"Viewport type")
                doc.Regenerate()
                vps[idx] = vp
            r, c = divmod(k, cols)
            cx = x0 + (c + 0.5) * cw
            cy = y1 - (r + 0.5) * ch
            move_vp(vp, cx, cy)
        # đường Thin Lines chia lưới
        for c in range(1, cols):
            x = x0 + c * cw
            draw_line(sheet, XYZ(x, gy0, 0), XYZ(x, y1, 0), line_style)
        for r in range(1, rows):
            y = y1 - r * ch
            draw_line(sheet, XYZ(x0, y, 0), XYZ(x1, y, 0), line_style)
        # legend dưới cùng, căn góc dưới-phải
        if legend_br:
            if pi == 0:
                lvp = leg_vp
            else:
                lvp = Viewport.Create(doc, sheet.Id, legend.Id, XYZ(x1, y0, 0))
                doc.Regenerate()
            move_vp(lvp, x1 - CELL_PAD, y0 + CELL_PAD, align="br")
            draw_line(sheet, XYZ(x0, gy0, 0), XYZ(x1, gy0, 0), line_style)
    return sheets


# ---------------------------------------------------------------- giao diện
XAML = u'''<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Stair Sheet - Tạo view và dàn sheet thang bộ"
        Width="560" SizeToContent="Height" WindowStartupLocation="CenterScreen"
        ResizeMode="NoResize" Background="#F3F6F9" FontFamily="Segoe UI" FontSize="12">
    <Window.Resources>
        <Style TargetType="TextBlock" x:Key="Lbl">
            <Setter Property="Foreground" Value="#2B4A66"/>
            <Setter Property="FontWeight" Value="SemiBold"/>
            <Setter Property="VerticalAlignment" Value="Center"/>
            <Setter Property="Margin" Value="0,6,8,6"/>
        </Style>
        <Style TargetType="ComboBox">
            <Setter Property="Height" Value="26"/>
            <Setter Property="Margin" Value="0,4"/>
        </Style>
        <Style TargetType="TextBox">
            <Setter Property="Height" Value="26"/>
            <Setter Property="Margin" Value="0,4"/>
            <Setter Property="VerticalContentAlignment" Value="Center"/>
        </Style>
        <Style TargetType="Button">
            <Setter Property="Background" Value="#46708F"/>
            <Setter Property="Foreground" Value="White"/>
            <Setter Property="BorderBrush" Value="#2B4A66"/>
            <Setter Property="Padding" Value="14,5"/>
            <Setter Property="Margin" Value="6,0,0,0"/>
        </Style>
    </Window.Resources>

    <StackPanel Margin="16">
        <Border Background="#46708F" CornerRadius="3" Padding="10,8" Margin="0,0,0,10">
            <TextBlock Text="STAIR VIEWS &amp; SHEET" Foreground="White" FontSize="15" FontWeight="Bold"/>
        </Border>

        <Grid>
            <Grid.ColumnDefinitions>
                <ColumnDefinition Width="150"/>
                <ColumnDefinition Width="*"/>
            </Grid.ColumnDefinitions>
            <Grid.RowDefinitions>
                <RowDefinition/><RowDefinition/><RowDefinition/><RowDefinition/>
                <RowDefinition/><RowDefinition/><RowDefinition/><RowDefinition/>
                <RowDefinition/><RowDefinition/><RowDefinition/><RowDefinition/>
            </Grid.RowDefinitions>

            <TextBlock Grid.Row="0" Style="{StaticResource Lbl}" Text="1. Thang (Stairs)"/>
            <DockPanel Grid.Row="0" Grid.Column="1">
                <Button DockPanel.Dock="Right" Content="Chọn lại..." Click="repick_click"/>
                <TextBlock x:Name="tbStairs" VerticalAlignment="Center" TextWrapping="Wrap" Foreground="#333"/>
            </DockPanel>

            <TextBlock Grid.Row="1" Style="{StaticResource Lbl}" Text="Tên thang"/>
            <TextBox Grid.Row="1" Grid.Column="1" x:Name="txtStairName"/>

            <TextBlock Grid.Row="2" Style="{StaticResource Lbl}" Text="2. Loại Floor Plan"/>
            <ComboBox Grid.Row="2" Grid.Column="1" x:Name="cbPlan"/>

            <TextBlock Grid.Row="3" Style="{StaticResource Lbl}" Text="3. Loại Section"/>
            <ComboBox Grid.Row="3" Grid.Column="1" x:Name="cbSection"/>

            <TextBlock Grid.Row="4" Style="{StaticResource Lbl}" Text="4. Loại Viewport"/>
            <ComboBox Grid.Row="4" Grid.Column="1" x:Name="cbViewport"/>

            <TextBlock Grid.Row="5" Style="{StaticResource Lbl}" Text="5. Legend"/>
            <ComboBox Grid.Row="5" Grid.Column="1" x:Name="cbLegend"/>
            <CheckBox Grid.Row="6" Grid.Column="1" x:Name="chkLegendBR" Margin="0,2,0,6" IsChecked="True"
                      Content="Đặt dưới cùng, căn theo góc dưới-phải của legend"/>

            <TextBlock Grid.Row="7" Style="{StaticResource Lbl}" Text="6. Title Block"/>
            <ComboBox Grid.Row="7" Grid.Column="1" x:Name="cbTitle"/>

            <TextBlock Grid.Row="8" Style="{StaticResource Lbl}" Text="Tỉ lệ view 1 :"/>
            <TextBox Grid.Row="8" Grid.Column="1" x:Name="txtScale" Text="50" Width="80" HorizontalAlignment="Left"/>

            <TextBlock Grid.Row="9" Style="{StaticResource Lbl}" Text="Tên sheet mặt bằng"/>
            <TextBox Grid.Row="9" Grid.Column="1" x:Name="txtSheetPlan"/>

            <TextBlock Grid.Row="10" Style="{StaticResource Lbl}" Text="Tên sheet mặt cắt"/>
            <TextBox Grid.Row="10" Grid.Column="1" x:Name="txtSheetSec"/>

            <CheckBox Grid.Row="11" Grid.Column="1" x:Name="chkNoTemplate" Margin="0,6"
                      Content="Gỡ View Template trên view mới (để set được View Range / Scale)"/>
        </Grid>

        <StackPanel Orientation="Horizontal" HorizontalAlignment="Right" Margin="0,14,0,0">
            <Button Content="Tạo view &amp; sheet" Click="ok_click" IsDefault="True"/>
            <Button Content="Hủy" Click="cancel_click" IsCancel="True" Background="#8A9BA8"/>
        </StackPanel>
    </StackPanel>
</Window>'''


class MainForm(forms.WPFWindow):
    def __init__(self, state, data):
        forms.WPFWindow.__init__(self, XAML, literal_string=True)
        self.state, self.data, self.result = state, data, None
        stairs = state["stairs"]
        self.tbStairs.Text = u"{} thang  (Id: {})".format(
            len(stairs), ", ".join(str(eid_int(s.Id)) for s in stairs[:6]) + (" ..." if len(stairs) > 6 else ""))
        self.txtStairName.Text = state["stair_name"]
        self._fill(self.cbPlan, data["plan_types"], state.get("plan_idx"), "Floor Plan")
        self._fill(self.cbSection, data["section_types"], state.get("section_idx"), "Building Section")
        self._fill(self.cbViewport, data["vp_types"], state.get("vp_idx"), DEFAULT_VP_TYPE)
        self._fill(self.cbLegend, data["legends"], state.get("legend_idx"), None, first=NO_LEGEND)
        self._fill(self.cbTitle, data["titleblocks"], state.get("tb_idx"), None)
        self.txtScale.Text = str(state.get("scale", 50))
        self.txtSheetPlan.Text = state.get("sheet_plan") or (state["stair_name"] + u" LAYOUT PLAN")
        self.txtSheetSec.Text = state.get("sheet_sec") or (state["stair_name"] + u" SECTION")
        self.chkLegendBR.IsChecked = state.get("legend_br", True)
        self.chkNoTemplate.IsChecked = state.get("no_template", False)

    def _fill(self, cb, items, idx, prefer, first=None):
        labels = ([first] if first else []) + [lbl for lbl, _ in items]
        cb.ItemsSource = labels
        if idx is None:
            idx = 0
            if prefer:
                for i, lbl in enumerate(labels):
                    if lbl.upper() == prefer.upper():
                        idx = i
                        break
                else:
                    for i, lbl in enumerate(labels):
                        if prefer.upper() in lbl.upper():
                            idx = i
                            break
        cb.SelectedIndex = idx if labels else -1

    def _save(self):
        s = self.state
        s["stair_name"] = self.txtStairName.Text.strip()
        s["plan_idx"] = self.cbPlan.SelectedIndex
        s["section_idx"] = self.cbSection.SelectedIndex
        s["vp_idx"] = self.cbViewport.SelectedIndex
        s["legend_idx"] = self.cbLegend.SelectedIndex
        s["tb_idx"] = self.cbTitle.SelectedIndex
        s["sheet_plan"] = self.txtSheetPlan.Text.strip()
        s["sheet_sec"] = self.txtSheetSec.Text.strip()
        s["legend_br"] = bool(self.chkLegendBR.IsChecked)
        s["no_template"] = bool(self.chkNoTemplate.IsChecked)
        try:
            s["scale"] = int(self.txtScale.Text.strip())
        except Exception:
            s["scale"] = None

    def repick_click(self, sender, args):
        self._save()
        self.result = "repick"
        self.Close()

    def ok_click(self, sender, args):
        self._save()
        s = self.state
        missing = []
        if not s["stair_name"]:
            missing.append(u"Tên thang")
        for key, lbl in (("plan_idx", u"Loại Floor Plan"), ("section_idx", u"Loại Section"),
                         ("vp_idx", u"Loại Viewport"), ("tb_idx", u"Title Block")):
            if s[key] is None or s[key] < 0:
                missing.append(lbl)
        if not s["scale"] or s["scale"] <= 0:
            missing.append(u"Tỉ lệ")
        if missing:
            forms.alert(u"Thiếu / sai: " + u", ".join(missing))
            return
        self.result = "ok"
        self.Close()

    def cancel_click(self, sender, args):
        self.result = None
        self.Close()


def collect_data():
    vfts = list(FilteredElementCollector(doc).OfClass(ViewFamilyType))
    plan_types = sorted([(name_of(t), t) for t in vfts if t.ViewFamily == ViewFamily.FloorPlan], key=lambda x: x[0])
    section_types = sorted([(name_of(t), t) for t in vfts if t.ViewFamily == ViewFamily.Section], key=lambda x: x[0])
    vp_types = sorted([(name_of(t), t) for t in FilteredElementCollector(doc).OfClass(ElementType)
                       if t.FamilyName == "Viewport"], key=lambda x: x[0])
    legends = sorted([(v.Name, v) for v in FilteredElementCollector(doc).OfClass(View)
                      if v.ViewType == ViewType.Legend and not v.IsTemplate], key=lambda x: x[0])
    tbs = sorted([(symbol_label(s), s) for s in FilteredElementCollector(doc)
                  .OfCategory(BuiltInCategory.OST_TitleBlocks).OfClass(FamilySymbol)], key=lambda x: x[0])
    return {"plan_types": plan_types, "section_types": section_types, "vp_types": vp_types,
            "legends": legends, "titleblocks": tbs}


def default_stair_name(stairs):
    for s in stairs:
        p = s.get_Parameter(BuiltInParameter.ALL_MODEL_MARK)
        if p and p.AsString():
            return p.AsString()
    return u"STAIR"


# ---------------------------------------------------------------- main
def main():
    data = collect_data()
    if not data["plan_types"] or not data["section_types"] or not data["titleblocks"] or not data["vp_types"]:
        forms.alert(u"Project thiếu loại Floor Plan / Section / Viewport hoặc Title Block.", exitscript=True)

    stairs = expand_stairs([doc.GetElement(i) for i in uidoc.Selection.GetElementIds()])
    if not stairs:
        stairs = pick_stairs()
    if not stairs:
        script.exit()

    state = {"stairs": stairs, "stair_name": default_stair_name(stairs)}
    while True:
        form = MainForm(state, data)
        form.ShowDialog()
        if form.result == "repick":
            picked = pick_stairs()
            if picked:
                state["stairs"] = picked
            continue
        if form.result != "ok":
            script.exit()
        break

    legend = None
    if state["legend_idx"] and state["legend_idx"] > 0:
        legend = data["legends"][state["legend_idx"] - 1][1]
    opts = {
        "stair_name": state["stair_name"],
        "plan_type": data["plan_types"][state["plan_idx"]][1],
        "section_type": data["section_types"][state["section_idx"]][1],
        "vp_type": data["vp_types"][state["vp_idx"]][1],
        "legend": legend,
        "legend_br": state["legend_br"],
        "titleblock": data["titleblocks"][state["tb_idx"]][1],
        "scale": state["scale"],
        "no_template": state["no_template"],
    }

    warn = []
    used = set(v.Name.upper() for v in FilteredElementCollector(doc).OfClass(View))
    levels = levels_sorted()
    sset = StairSet(state["stairs"])

    t = Transaction(doc, "Stair views & sheets")
    t.Start()
    try:
        if not opts["titleblock"].IsActive:
            opts["titleblock"].Activate()
        plans = create_plans(sset, opts, levels, used, warn)
        sections = create_sections(sset, opts, levels, used, warn)
        doc.Regenerate()
        style = thin_line_style()
        if style is None:
            warn.append(u"Không tìm thấy line style 'Thin Lines' - dùng line style mặc định.")
        sheets = place_group(plans, state["sheet_plan"], opts, style, warn)
        sheets += place_group(sections, state["sheet_sec"], opts, style, warn)
        t.Commit()
    except Exception:
        if t.HasStarted() and not t.HasEnded():
            t.RollBack()
        raise

    lines = [u"Mặt bằng ({}):".format(len(plans))]
    lines += [u"  - " + v.Name for v in plans]
    lines += [u"Mặt cắt ({}):".format(len(sections))]
    lines += [u"  - " + v.Name for v in sections]
    lines += [u"Sheet ({}):".format(len(sheets))]
    lines += [u"  - {} - {}".format(s.SheetNumber, s.Name) for s in sheets]
    if warn:
        lines += [u"", u"Lưu ý:"] + [u"  - " + w for w in warn]
    text = u"\n".join(lines)
    write_log(text)
    td = TaskDialog("Stair Sheet")
    td.MainInstruction = u"Đã tạo {} mặt bằng, {} mặt cắt, {} sheet.".format(
        len(plans), len(sections), len(sheets))
    td.MainContent = (u"Có {} lưu ý, xem chi tiết bên dưới.".format(len(warn)) if warn
                      else u"Hoàn tất, không có lưu ý.")
    td.ExpandedContent = text
    td.Show()
    if sheets:
        uidoc.ActiveView = sheets[0]


def write_log(text):
    try:
        import io
        with io.open(LOG_PATH, "w", encoding="utf-8") as f:
            f.write(text)
    except Exception:
        pass


def run():
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        tb = traceback.format_exc()
        try:
            tb = tb.decode("utf-8")
        except Exception:
            pass
        write_log(tb)
        td = TaskDialog("Stair Sheet - Lỗi")
        td.MainInstruction = u"Tool gặp lỗi, mọi thay đổi đã được huỷ."
        td.MainContent = u"Chụp màn hình phần chi tiết bên dưới gửi lại.\nLog: " + LOG_PATH
        td.ExpandedContent = tb[-3000:]
        td.Show()


run()
