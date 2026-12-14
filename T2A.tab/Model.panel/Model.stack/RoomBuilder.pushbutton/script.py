# -*- coding: utf-8 -*-
"""Room Builder - create Walls / Floors / Ceilings from the Room boundary (pyRevit).

Modeless window with 3 tabs (Wall / Floor / Ceiling). Pick a tab, set the parameters,
then select Rooms and create the elements.
"""
from __future__ import unicode_literals

__persistentengine__ = True

import os
import sys

import clr
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")
clr.AddReference("WindowsBase")

from System.Collections.Generic import List
from System.Windows import WindowState
from System.Windows.Controls import ComboBoxItem
from System.Windows.Media import Color, SolidColorBrush

from Autodesk.Revit import DB, UI
from Autodesk.Revit.Exceptions import OperationCanceledException

from pyrevit import forms, script


# ----------------------------------------------------------------------------
# Constants
# ----------------------------------------------------------------------------
MM = 304.8                 # 1 ft = 304.8 mm
MIN_LEN = 0.003            # ft, shorter curves are skipped (Revit short curve limit)
TAG_UNCONNECTED = "UNCONNECTED"
TAG_NEXT = "NEXT"

KIND_INFO = {
    "wall": (u"wall(s)", u"Wall"),
    "floor": (u"floor(s)", u"Floor"),
    "ceiling": (u"ceiling(s)", u"Ceiling"),
}

# Wall position relative to the Room boundary (after normalizing, the Room is always on the RIGHT of the curve)
LOC_OUTSIDE = "OUTSIDE"    # wall interior face on the boundary -> wall lies OUTSIDE the Room
LOC_CENTER = "CENTER"      # wall centerline on the boundary
LOC_INSIDE = "INSIDE"      # wall exterior face on the boundary -> wall lies INSIDE the Room
LOCLINE_CENTER = 0         # WALL_KEY_REF_PARAM: Wall Centerline


# ----------------------------------------------------------------------------
# Utilities
# ----------------------------------------------------------------------------
class UserError(Exception):
    """User input error - shown verbatim in the status bar."""
    def __init__(self, text):
        Exception.__init__(self)
        self.text = text


def doc_key(doc):
    return doc.PathName or doc.Title


def err_text(ex):
    if isinstance(ex, UserError):
        return ex.text
    for attr in ("Message", "message"):
        try:
            val = getattr(ex, attr)
            if val:
                return val
        except Exception:
            pass
    try:
        return repr(ex)
    except Exception:
        return u"Unknown error"


def el_name(el):
    try:
        return DB.Element.Name.GetValue(el)     # IronPython
    except Exception:
        try:
            return el.Name                      # CPython / pythonnet
        except Exception:
            return u"?"


def type_text(t):
    try:
        fam = t.FamilyName
    except Exception:
        fam = u""
    nm = el_name(t)
    return u"{} : {}".format(fam, nm) if fam else nm


def level_text(lvl):
    return u"{}   (+{:.0f} mm)".format(el_name(lvl), lvl.Elevation * MM)


def room_label(room):
    try:
        nm = room.get_Parameter(DB.BuiltInParameter.ROOM_NAME).AsString() or u""
    except Exception:
        nm = u""
    return (u"{} {}".format(room.Number, nm)).strip()


def get_levels(doc):
    lv = list(DB.FilteredElementCollector(doc).OfClass(DB.Level))
    lv.sort(key=lambda l: l.Elevation)
    return lv


def get_wall_types(doc):
    res = []
    for wt in DB.FilteredElementCollector(doc).OfClass(DB.WallType):
        try:
            if wt.Kind == DB.WallKind.Basic:
                res.append(wt)
        except Exception:
            pass
    res.sort(key=type_text)
    return res


def get_floor_types(doc):
    res = []
    for ft in DB.FilteredElementCollector(doc).OfClass(DB.FloorType):
        try:
            if getattr(ft, "IsFoundationSlab", False):
                continue
        except Exception:
            pass
        res.append(ft)
    res.sort(key=type_text)
    return res


def get_ceiling_types(doc):
    res = list(DB.FilteredElementCollector(doc).OfClass(DB.CeilingType))
    res.sort(key=type_text)
    return res


def fill_combo(cb, items, default_index=0):
    """items: list[(text, tag)]. Keeps the previous selection (by text) if it still exists."""
    prev = None
    try:
        if cb.SelectedItem is not None:
            prev = cb.SelectedItem.Content
    except Exception:
        prev = None
    cb.Items.Clear()
    for text, tag in items:
        it = ComboBoxItem()
        it.Content = text
        it.Tag = tag
        cb.Items.Add(it)
    if cb.Items.Count == 0:
        return
    sel = default_index if default_index < cb.Items.Count else 0
    if prev is not None:
        for i in range(cb.Items.Count):
            if cb.Items[i].Content == prev:
                sel = i
                break
    cb.SelectedIndex = sel


def select_text(cb, text):
    if not text:
        return
    for i in range(cb.Items.Count):
        if cb.Items[i].Content == text:
            cb.SelectedIndex = i
            return


def tag_of(cb):
    it = cb.SelectedItem
    return it.Tag if it is not None else None


def parse_mm(textbox, label, default_ft):
    """Read a mm value from a TextBox and return ft. Empty -> default_ft."""
    txt = (textbox.Text or u"").strip().replace(u",", u".")
    if not txt:
        return default_ft
    try:
        return float(txt) / MM
    except ValueError:
        raise UserError(u"{} is not a valid number: '{}'".format(label, txt))


# ----------------------------------------------------------------------------
# Geometry
# ----------------------------------------------------------------------------
def get_room_loops(room):
    opts = DB.SpatialElementBoundaryOptions()
    opts.SpatialElementBoundaryLocation = DB.SpatialElementBoundaryLocation.Finish
    return room.GetBoundarySegments(opts)


def flatten(curve, z):
    dz = z - curve.GetEndPoint(0).Z
    if abs(dz) < 1e-9:
        return curve
    return curve.CreateTransformed(DB.Transform.CreateTranslation(DB.XYZ(0, 0, dz)))


def room_on_left(room, curve, z):
    """True if the Room interior is to the left of the curve direction; None if undetermined."""
    try:
        p = curve.Evaluate(0.5, True)
        d = curve.ComputeDerivatives(0.5, True).BasisX.Normalize()
        left = DB.XYZ.BasisZ.CrossProduct(d)
        eps = 0.05
        pl = DB.XYZ(p.X + left.X * eps, p.Y + left.Y * eps, z)
        pr = DB.XYZ(p.X - left.X * eps, p.Y - left.Y * eps, z)
        in_l = room.IsPointInRoom(pl)
        in_r = room.IsPointInRoom(pr)
        if in_l and not in_r:
            return True
        if in_r and not in_l:
            return False
    except Exception:
        pass
    return None


def loop_signed_area(loop):
    pts = []
    for seg in loop:
        pts.append(seg.GetCurve().GetEndPoint(0))
    n = len(pts)
    a = 0.0
    for i in range(n):
        p, q = pts[i], pts[(i + 1) % n]
        a += p.X * q.Y - q.X * p.Y
    return a / 2.0


def default_left(loop, loop_index):
    """Fallback when IsPointInRoom is inconclusive."""
    try:
        area = loop_signed_area(loop)
    except Exception:
        return True
    return (area > 0) if loop_index == 0 else (area < 0)


def _pt(p):
    return (round(p.X, 2), round(p.Y, 2))


def curve_key(curve, level_id):
    a = _pt(curve.GetEndPoint(0))
    b = _pt(curve.GetEndPoint(1))
    m = _pt(curve.Evaluate(0.5, True))
    if a > b:
        a, b = b, a
    return (level_id.ToString(), a, b, m)


def build_loop(curves):
    """Order/reverse the curves so they are continuous, then build a CurveLoop."""
    tol = 0.01
    ordered = []
    cur = curves[0]
    if len(curves) > 1:
        nxt = curves[1]
        e = cur.GetEndPoint(1)
        if min(e.DistanceTo(nxt.GetEndPoint(0)), e.DistanceTo(nxt.GetEndPoint(1))) > tol:
            cur = cur.CreateReversed()
    ordered.append(cur)
    for c in curves[1:]:
        last = ordered[-1].GetEndPoint(1)
        if last.DistanceTo(c.GetEndPoint(0)) > tol and last.DistanceTo(c.GetEndPoint(1)) <= tol:
            c = c.CreateReversed()
        ordered.append(c)
    loop = DB.CurveLoop()
    for c in ordered:
        loop.Append(c)
    return loop


def make_curve_loops(room, elev):
    segs = get_room_loops(room)
    loops = []
    if segs is None:
        return loops
    for sl in segs:
        curves = []
        for seg in sl:
            c = seg.GetCurve()
            if c is None or c.Length < MIN_LEN:
                continue
            curves.append(flatten(c, elev))
        if curves:
            loops.append(build_loop(curves))
    return loops


def left_normal(curve):
    """Normal to the LEFT of the curve direction (in the XY plane)."""
    d = curve.ComputeDerivatives(0.5, True).BasisX
    d = DB.XYZ(d.X, d.Y, 0).Normalize()
    return DB.XYZ(-d.Y, d.X, 0)


def room_side_of_loop(room, curves, z, loop, loop_index):
    """True if the Room is to the LEFT of the loop direction (judged per loop, not per segment)."""
    order = sorted(range(len(curves)), key=lambda i: -curves[i].Length)
    for i in order[:4]:
        side = room_on_left(room, curves[i], z)
        if side is not None:
            return side
    return default_left(loop, loop_index)


def oriented_loop_curves(room, loop, loop_index, z, elev):
    """Curves of one boundary loop, consecutive, at elevation elev, Room on the RIGHT."""
    curves = []
    for seg in loop:
        c = seg.GetCurve()
        if c is None or c.Length < MIN_LEN:
            continue
        curves.append(flatten(c, elev))
    if not curves:
        return []
    if room_side_of_loop(room, curves, z, loop, loop_index):
        curves = [c.CreateReversed() for c in reversed(curves)]
    return curves


def offset_curve(c, shift):
    """Offset the curve to the LEFT by shift (negative = right). None if not possible."""
    if isinstance(c, DB.Line):
        n = left_normal(c)
        return c.CreateTransformed(DB.Transform.CreateTranslation(n.Multiply(shift)))
    if isinstance(c, DB.Arc):
        ctr = c.Center
        mid = c.Evaluate(0.5, True)
        rv = DB.XYZ(mid.X - ctr.X, mid.Y - ctr.Y, 0).Normalize()
        sign = 1.0 if left_normal(c).DotProduct(rv) > 0 else -1.0
        new_r = c.Radius + sign * shift
        if new_r < 0.01:
            return None

        def on_new(pt):
            v = DB.XYZ(pt.X - ctr.X, pt.Y - ctr.Y, 0).Normalize()
            return DB.XYZ(ctr.X + v.X * new_r, ctr.Y + v.Y * new_r, pt.Z)
        return DB.Arc.Create(on_new(c.GetEndPoint(0)), on_new(c.GetEndPoint(1)), on_new(mid))
    try:
        target = c.Evaluate(0.5, True) + left_normal(c).Multiply(shift)
        for sh in (shift, -shift):
            oc = c.CreateOffset(sh, DB.XYZ.BasisZ)
            if oc.Evaluate(0.5, True).DistanceTo(target) < 0.01:
                return oc
    except Exception:
        pass
    return None


def line_intersection(a, b):
    """Intersection of the two infinite lines containing Line a and b in XY; None if parallel."""
    p1, p2 = a.GetEndPoint(0), b.GetEndPoint(0)
    d1, d2 = a.Direction, b.Direction
    cr = d1.X * d2.Y - d1.Y * d2.X
    if abs(cr) < 1e-6:
        return None
    t = ((p2.X - p1.X) * d2.Y - (p2.Y - p1.Y) * d2.X) / cr
    return DB.XYZ(p1.X + d1.X * t, p1.Y + d1.Y * t, p1.Z)


def offset_loop(curves, shift):
    """Offset a closed loop to the left by shift, joining corners at the intersections of the offset lines.
    Returns a new list of curves, or None if the offset fails."""
    if abs(shift) < 1e-9:
        return list(curves)
    offs = []
    for c in curves:
        oc = offset_curve(c, shift)
        if oc is None:
            return None
        offs.append(oc)
    n = len(offs)
    starts = [o.GetEndPoint(0) for o in offs]
    ends = [o.GetEndPoint(1) for o in offs]
    limit = max(abs(shift) * 20.0, 1.0)
    for i in range(n):
        j = (i + 1) % n
        if j == i:
            continue
        a, b = offs[i], offs[j]
        if isinstance(a, DB.Line) and isinstance(b, DB.Line):
            pt = line_intersection(a, b)
            if pt is not None and pt.DistanceTo(a.GetEndPoint(1)) <= limit:
                ends[i] = pt
                starts[j] = pt
    res = []
    for i, o in enumerate(offs):
        if isinstance(o, DB.Line):
            s0, e0 = starts[i], ends[i]
            v = DB.XYZ(e0.X - s0.X, e0.Y - s0.Y, 0)
            if v.GetLength() > MIN_LEN and v.DotProduct(o.Direction) > 0:
                o = DB.Line.CreateBound(s0, e0)
        res.append(o)
    return res


def ensure_centerline(doc, wall, expected):
    """Make sure the wall Location Line is Wall Centerline and its centerline is at expected."""
    p = wall.get_Parameter(DB.BuiltInParameter.WALL_KEY_REF_PARAM)
    if p is None or p.IsReadOnly or p.AsInteger() == LOCLINE_CENTER:
        return
    p.Set(LOCLINE_CENTER)
    doc.Regenerate()
    cur = wall.Location.Curve
    a = cur.Evaluate(0.5, True)
    b = expected.Evaluate(0.5, True)
    d = DB.XYZ(b.X - a.X, b.Y - a.Y, 0)
    if d.GetLength() > 1e-4:
        DB.ElementTransformUtils.MoveElement(doc, wall.Id, d)


# ----------------------------------------------------------------------------
# Shared context for one run
# ----------------------------------------------------------------------------
class Ctx(object):
    def __init__(self, doc):
        self.doc = doc
        self.levels = get_levels(doc)
        self._wall_keys = None

    def next_level(self, elev):
        for l in self.levels:
            if l.Elevation > elev + 0.01:
                return l
        return None

    def wall_keys(self):
        if self._wall_keys is None:
            keys = set()
            for w in DB.FilteredElementCollector(self.doc).OfClass(DB.Wall):
                try:
                    crv = getattr(w.Location, "Curve", None)
                    if crv is not None:
                        keys.add(curve_key(crv, w.LevelId))
                except Exception:
                    pass
            self._wall_keys = keys
        return self._wall_keys


# ----------------------------------------------------------------------------
# Element creation
# ----------------------------------------------------------------------------
def create_walls(doc, room, s, ctx):
    """Returns (walls created, note, list of new keys).

    Convention: each boundary loop is normalized so the Room is on the RIGHT of the direction,
    so the wall interior face always faces the Room. The wall centerline is offset from the boundary:
      OUTSIDE Room: +w/2 (away from Room) | Center: 0 | INSIDE Room: -w/2 (toward Room)
    """
    loops = get_room_loops(room)
    if loops is None or loops.Count == 0:
        return 0, u"could not read the boundary", []

    room_lvl = doc.GetElement(room.LevelId)
    base_lvl = room_lvl if s["auto_level"] else doc.GetElement(s["base_id"])
    if base_lvl is None:
        return 0, u"Base Level could not be determined", []
    base_elev = base_lvl.Elevation
    base_off = s["base_off"]

    notes = []
    top = s["top"]
    top_lvl = None
    if isinstance(top, DB.ElementId):
        top_lvl = doc.GetElement(top)
    elif top == TAG_NEXT:
        top_lvl = ctx.next_level(base_elev)
        if top_lvl is None:
            notes.append(u"no Level above -> using Unconnected")

    if top_lvl is not None:
        height = top_lvl.Elevation + s["top_off"] - (base_elev + base_off)
    else:
        height = s["height"]
    if height <= 0.01:
        return 0, u"Top is at or below Base (check Offset/Level)", []

    wtype = doc.GetElement(s["type_id"])
    try:
        width = float(wtype.Width)
    except Exception:
        width = 0.0
    loc_mode = s["loc"]
    if loc_mode == LOC_OUTSIDE:
        shift = width / 2.0
    elif loc_mode == LOC_INSIDE:
        shift = -width / 2.0
    else:
        shift = 0.0

    rloc = room.Location
    z = rloc.Point.Z if rloc is not None else room_lvl.Elevation + 1.0

    existing = ctx.wall_keys() if s["skip_dup"] else None
    created, skipped, failed, new_keys = 0, 0, 0, []

    for li, loop in enumerate(loops):
        curves = oriented_loop_curves(room, loop, li, z, base_elev)
        if not curves:
            continue
        offs = offset_loop(curves, shift)
        if offs is None:
            failed += 1
            notes.append(u"loop {}: cannot offset (wall too thick for the Room?)".format(li + 1))
            continue

        for c in offs:
            if c.Length < MIN_LEN:
                continue
            key = curve_key(c, base_lvl.Id)
            if existing is not None and key in existing:
                skipped += 1
                continue
            try:
                w = DB.Wall.Create(doc, c, s["type_id"], base_lvl.Id, height, base_off, False, False)
                ensure_centerline(doc, w, c)
                if top_lvl is not None:
                    p = w.get_Parameter(DB.BuiltInParameter.WALL_HEIGHT_TYPE)
                    if p is not None and not p.IsReadOnly:
                        p.Set(top_lvl.Id)
                    p = w.get_Parameter(DB.BuiltInParameter.WALL_TOP_OFFSET)
                    if p is not None and not p.IsReadOnly:
                        p.Set(s["top_off"])
            except Exception as ex:
                failed += 1
                notes.append(u"segment failed: {}".format(err_text(ex)))
                continue
            new_keys.append(key)
            created += 1

    if skipped:
        notes.append(u"skipped {} duplicate segment(s)".format(skipped))
    if failed:
        notes.append(u"{} segment(s)/loop(s) failed".format(failed))
    return created, u"; ".join(notes), new_keys


def create_flat(doc, room, kind, s, ctx):
    """Create a Floor or Ceiling. Returns (1/0, note, [])."""
    room_lvl = doc.GetElement(room.LevelId)
    lvl = room_lvl if s["auto_level"] else doc.GetElement(s["level_id"])
    if lvl is None:
        return 0, u"Level could not be determined", []

    loops = make_curve_loops(room, lvl.Elevation)
    if not loops:
        return 0, u"could not read the boundary", []

    lst = List[DB.CurveLoop]()
    for lp in loops:
        lst.Add(lp)

    if kind == "floor":
        if hasattr(DB.Floor, "Create"):
            el = DB.Floor.Create(doc, lst, s["type_id"], lvl.Id)
            note = u""
        else:   # Revit < 2022: outer boundary only
            ca = DB.CurveArray()
            for c in loops[0]:
                ca.Append(c)
            el = doc.Create.NewFloor(ca, doc.GetElement(s["type_id"]), lvl, False)
            note = u"Revit < 2022: openings ignored"
        pid = DB.BuiltInParameter.FLOOR_HEIGHTABOVELEVEL_PARAM
    else:
        if not hasattr(DB.Ceiling, "Create"):
            return 0, u"Revit 2022 or later is required to create Ceilings via the API", []
        el = DB.Ceiling.Create(doc, lst, s["type_id"], lvl.Id)
        note = u""
        pid = DB.BuiltInParameter.CEILING_HEIGHTABOVELEVEL_PARAM

    p = el.get_Parameter(pid)
    if p is not None and not p.IsReadOnly:
        p.Set(s["off"])
    return 1, note, []


# ----------------------------------------------------------------------------
# Revit helpers: failure preprocessor, ISelectionFilter, ExternalEvent handler
# ----------------------------------------------------------------------------
class WarningSwallower(DB.IFailuresPreprocessor):
    def PreprocessFailures(self, failures_accessor):
        for f in failures_accessor.GetFailureMessages():
            if f.GetSeverity() == DB.FailureSeverity.Warning:
                failures_accessor.DeleteWarning(f)
        return DB.FailureProcessingResult.Continue


class RoomSelectionFilter(UI.Selection.ISelectionFilter):
    def AllowElement(self, element):
        try:
            return isinstance(element, DB.Architecture.Room) and element.Area > 0
        except Exception:
            return False

    def AllowReference(self, reference, position):
        return False


class ActionHandler(UI.IExternalEventHandler):
    def __init__(self):
        self.job = None

    def Execute(self, uiapp):
        job, self.job = self.job, None
        if job is None:
            return
        try:
            job(uiapp)
        except Exception as ex:
            try:
                UI.TaskDialog.Show(u"Room Builder", err_text(ex))
            except Exception:
                pass

    def GetName(self):
        return "Room Builder"


# ----------------------------------------------------------------------------
# Main window
# ----------------------------------------------------------------------------
CFG_COMBOS = [
    ("wall_type", "cbWallType"), ("wall_loc", "cbWallLoc"), ("wall_base", "cbWallBase"),
    ("wall_top", "cbWallTop"), ("floor_type", "cbFloorType"), ("floor_level", "cbFloorLevel"),
    ("ceil_type", "cbCeilType"), ("ceil_level", "cbCeilLevel"),
]
CFG_TEXTS = [
    ("wall_base_off", "tbWallBaseOff"), ("wall_top_off", "tbWallTopOff"),
    ("wall_height", "tbWallHeight"), ("floor_off", "tbFloorOff"), ("ceil_off", "tbCeilOff"),
]
CFG_CHECKS = [
    ("wall_auto", "chkWallAuto"), ("wall_skip", "chkWallSkip"),
    ("floor_auto", "chkFloorAuto"), ("ceil_auto", "chkCeilAuto"),
]


XAML = u"""<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Room Builder"
        Width="780" Height="800" MinWidth="720" MinHeight="680"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        ResizeMode="CanResizeWithGrip"
        FontFamily="Segoe UI" FontSize="12" Background="#EEF2F7">

    <Window.Resources>
        <!-- Palette: header #4A7A9E | buttons #8FA9BE | sidebar #E6ECF2 | border #B9C7D4 -->
        <Style x:Key="Lbl" TargetType="TextBlock">
            <Setter Property="Margin" Value="0,10,0,3"/>
            <Setter Property="Foreground" Value="#2F4A60"/>
            <Setter Property="FontWeight" Value="SemiBold"/>
        </Style>
        <Style x:Key="Hint" TargetType="TextBlock">
            <Setter Property="Margin" Value="0,2,0,0"/>
            <Setter Property="Foreground" Value="#6B7C8C"/>
            <Setter Property="FontSize" Value="11"/>
            <Setter Property="TextWrapping" Value="Wrap"/>
        </Style>
        <Style x:Key="SideLbl" TargetType="TextBlock">
            <Setter Property="Margin" Value="0,14,0,4"/>
            <Setter Property="Foreground" Value="#1F2D3A"/>
            <Setter Property="FontSize" Value="10"/>
            <Setter Property="FontWeight" Value="Bold"/>
        </Style>
        <Style TargetType="ComboBox">
            <Setter Property="Height" Value="26"/>
            <Setter Property="VerticalContentAlignment" Value="Center"/>
            <Setter Property="BorderBrush" Value="#B9C7D4"/>
        </Style>
        <Style TargetType="TextBox">
            <Setter Property="Height" Value="26"/>
            <Setter Property="VerticalContentAlignment" Value="Center"/>
            <Setter Property="BorderBrush" Value="#B9C7D4"/>
        </Style>
        <Style TargetType="CheckBox">
            <Setter Property="Margin" Value="0,8,0,0"/>
            <Setter Property="Foreground" Value="#2F4A60"/>
        </Style>
        <Style TargetType="RadioButton">
            <Setter Property="Margin" Value="0,4,0,4"/>
            <Setter Property="Foreground" Value="#1F2D3A"/>
        </Style>
        <Style TargetType="TabItem">
            <Setter Property="Padding" Value="18,7"/>
            <Setter Property="FontSize" Value="13"/>
            <Setter Property="FontWeight" Value="SemiBold"/>
            <Setter Property="Foreground" Value="#3F6784"/>
        </Style>

        <!-- Flat grey-blue button -->
        <Style x:Key="Btn" TargetType="Button">
            <Setter Property="Height" Value="32"/>
            <Setter Property="MinWidth" Value="92"/>
            <Setter Property="Margin" Value="8,0,0,0"/>
            <Setter Property="Background" Value="#8FA9BE"/>
            <Setter Property="Foreground" Value="#1F2D3A"/>
            <Setter Property="FontSize" Value="12"/>
            <Setter Property="Cursor" Value="Hand"/>
            <Setter Property="Template">
                <Setter.Value>
                    <ControlTemplate TargetType="Button">
                        <Border x:Name="bd" Background="{TemplateBinding Background}"
                                CornerRadius="2" Padding="12,0">
                            <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
                        </Border>
                        <ControlTemplate.Triggers>
                            <Trigger Property="IsMouseOver" Value="True">
                                <Setter TargetName="bd" Property="Opacity" Value="0.85"/>
                            </Trigger>
                            <Trigger Property="IsPressed" Value="True">
                                <Setter TargetName="bd" Property="Opacity" Value="0.7"/>
                            </Trigger>
                            <Trigger Property="IsEnabled" Value="False">
                                <Setter TargetName="bd" Property="Opacity" Value="0.4"/>
                            </Trigger>
                        </ControlTemplate.Triggers>
                    </ControlTemplate>
                </Setter.Value>
            </Setter>
        </Style>
        <Style x:Key="SideBtn" TargetType="Button" BasedOn="{StaticResource Btn}">
            <Setter Property="Height" Value="34"/>
            <Setter Property="Margin" Value="0,4,0,0"/>
            <Setter Property="HorizontalAlignment" Value="Stretch"/>
        </Style>
    </Window.Resources>

    <Grid>
        <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>   <!-- title -->
            <RowDefinition Height="Auto"/>   <!-- banner -->
            <RowDefinition Height="Auto"/>   <!-- stat cards -->
            <RowDefinition Height="*"/>      <!-- sidebar + tabs -->
            <RowDefinition Height="Auto"/>   <!-- log -->
            <RowDefinition Height="Auto"/>   <!-- button row -->
            <RowDefinition Height="Auto"/>   <!-- footer -->
        </Grid.RowDefinitions>

        <TextBlock Grid.Row="0" Text="Room Builder" FontSize="20" FontWeight="SemiBold"
                   Foreground="#A9C3D6" Margin="14,6,0,6"/>

        <Border Grid.Row="1" Background="#4A7A9E" Padding="14,8">
            <TextBlock Text="Room Builder v1.0.0  -  Wall / Floor / Ceiling" Foreground="White"
                       FontWeight="Bold" FontSize="12"/>
        </Border>

        <!-- ============ STAT CARDS ============ -->
        <Grid Grid.Row="2" Margin="14,14,14,10">
            <Grid.ColumnDefinitions>
                <ColumnDefinition Width="170"/>
                <ColumnDefinition Width="10"/>
                <ColumnDefinition Width="*"/>
            </Grid.ColumnDefinitions>
            <Border Grid.Column="0" Background="White" BorderBrush="#D5DDE5" BorderThickness="1" Padding="10,6">
                <StackPanel>
                    <TextBlock Text="SELECTED ROOMS" FontSize="9" Foreground="#6B7C8C"/>
                    <TextBlock x:Name="tbStatSel" Text="0" FontSize="20" FontWeight="Bold" Foreground="#1F2D3A"/>
                </StackPanel>
            </Border>
            <Border Grid.Column="2" Background="White" BorderBrush="#D5DDE5" BorderThickness="1" Padding="10,6">
                <StackPanel>
                    <TextBlock Text="ROOMS" FontSize="9" Foreground="#6B7C8C"/>
                    <TextBlock x:Name="tbStatRooms" Text="None" FontSize="16" FontWeight="Bold"
                               Foreground="#7F9DB3" TextTrimming="CharacterEllipsis"/>
                </StackPanel>
            </Border>
        </Grid>

        <!-- ============ SIDEBAR + TABS ============ -->
        <Grid Grid.Row="3" Margin="14,0,14,0">
            <Grid.ColumnDefinitions>
                <ColumnDefinition Width="190"/>
                <ColumnDefinition Width="10"/>
                <ColumnDefinition Width="*"/>
            </Grid.ColumnDefinitions>

            <Border Grid.Column="0" Background="#E6ECF2" BorderBrush="#B9C7D4" BorderThickness="1" Padding="12,4,12,12">
                <ScrollViewer VerticalScrollBarVisibility="Auto">
                    <StackPanel>
                        <TextBlock Text="SELECT ROOMS" Style="{StaticResource SideLbl}"/>
                        <Button x:Name="btnPick" Content="Select Rooms" Style="{StaticResource SideBtn}"/>

                        <TextBlock Text="SELECTION MODE" Style="{StaticResource SideLbl}"/>
                        <RadioButton x:Name="rbPick" GroupName="mode" IsChecked="True"
                                     Content="Click one by one (Esc = finish)"/>
                        <RadioButton x:Name="rbMulti" GroupName="mode"
                                     Content="Window-select multiple"/>
                        <RadioButton x:Name="rbSel" GroupName="mode"
                                     Content="Already selected in Revit"/>
                        <RadioButton x:Name="rbView" GroupName="mode"
                                     Content="All Rooms in active view"/>
                    </StackPanel>
                </ScrollViewer>
            </Border>

            <Border Grid.Column="2" Background="White" BorderBrush="#B9C7D4" BorderThickness="1">
                <TabControl x:Name="tabs" BorderThickness="0" Background="White">

                    <!-- ===== WALL ===== -->
                    <TabItem Header="Wall">
                        <ScrollViewer VerticalScrollBarVisibility="Auto">
                            <StackPanel Margin="14,6,14,10">
                                <TextBlock Text="Create WALLS along the Room boundary" FontSize="14"
                                           FontWeight="Bold" Foreground="#4A7A9E"/>

                                <TextBlock Text="Wall Type" Style="{StaticResource Lbl}"/>
                                <ComboBox x:Name="cbWallType"/>

                                <TextBlock Text="Wall position relative to the Room boundary" Style="{StaticResource Lbl}"/>
                                <ComboBox x:Name="cbWallLoc"/>
                                <TextBlock Style="{StaticResource Hint}"
                                           Text="The boundary follows the Room finish face. Wall thickness comes from the Wall Type. The interior face of the wall always faces the Room."/>

                                <TextBlock Text="Base Constraint" Style="{StaticResource Lbl}"/>
                                <ComboBox x:Name="cbWallBase"/>
                                <CheckBox x:Name="chkWallAuto" IsChecked="True"
                                          Content="Use each Room's own Level automatically"/>

                                <TextBlock Text="Base Offset (mm)" Style="{StaticResource Lbl}"/>
                                <TextBox x:Name="tbWallBaseOff" Text="0"/>

                                <TextBlock Text="Top Constraint" Style="{StaticResource Lbl}"/>
                                <ComboBox x:Name="cbWallTop"/>

                                <TextBlock Text="Top Offset (mm)" Style="{StaticResource Lbl}"/>
                                <TextBox x:Name="tbWallTopOff" Text="0"/>

                                <TextBlock x:Name="lblWallHeight" Text="Unconnected Height (mm)"
                                           Style="{StaticResource Lbl}"/>
                                <TextBox x:Name="tbWallHeight" Text="3000"/>
                                <TextBlock Style="{StaticResource Hint}"
                                           Text="Used when Top = Unconnected, or as a fallback when there is no Level above."/>

                                <CheckBox x:Name="chkWallSkip" IsChecked="True"
                                          Content="Skip wall segments that already exist at the same position"/>
                            </StackPanel>
                        </ScrollViewer>
                    </TabItem>

                    <!-- ===== FLOOR ===== -->
                    <TabItem Header="Floor">
                        <ScrollViewer VerticalScrollBarVisibility="Auto">
                            <StackPanel Margin="14,6,14,10">
                                <TextBlock Text="Create FLOORS along the Room boundary" FontSize="14"
                                           FontWeight="Bold" Foreground="#4A7A9E"/>

                                <TextBlock Text="Floor Type" Style="{StaticResource Lbl}"/>
                                <ComboBox x:Name="cbFloorType"/>

                                <TextBlock Text="Level" Style="{StaticResource Lbl}"/>
                                <ComboBox x:Name="cbFloorLevel"/>
                                <CheckBox x:Name="chkFloorAuto" IsChecked="True"
                                          Content="Use each Room's own Level automatically"/>

                                <TextBlock Text="Height Offset From Level (mm)" Style="{StaticResource Lbl}"/>
                                <TextBox x:Name="tbFloorOff" Text="0"/>
                                <TextBlock Style="{StaticResource Hint}"
                                           Text="Rooms with holes (columns, shafts...) produce a floor with matching openings."/>
                            </StackPanel>
                        </ScrollViewer>
                    </TabItem>

                    <!-- ===== CEILING ===== -->
                    <TabItem Header="Ceiling">
                        <ScrollViewer VerticalScrollBarVisibility="Auto">
                            <StackPanel Margin="14,6,14,10">
                                <TextBlock Text="Create CEILINGS along the Room boundary" FontSize="14"
                                           FontWeight="Bold" Foreground="#4A7A9E"/>

                                <TextBlock Text="Ceiling Type" Style="{StaticResource Lbl}"/>
                                <ComboBox x:Name="cbCeilType"/>

                                <TextBlock Text="Level" Style="{StaticResource Lbl}"/>
                                <ComboBox x:Name="cbCeilLevel"/>
                                <CheckBox x:Name="chkCeilAuto" IsChecked="True"
                                          Content="Use each Room's own Level automatically"/>

                                <TextBlock Text="Height Offset From Level (mm)" Style="{StaticResource Lbl}"/>
                                <TextBox x:Name="tbCeilOff" Text="2700"/>
                                <TextBlock Style="{StaticResource Hint}"
                                           Text="Requires Revit 2022 or later (Ceiling.Create API)."/>
                            </StackPanel>
                        </ScrollViewer>
                    </TabItem>
                </TabControl>
            </Border>
        </Grid>

        <!-- ============ LOG ============ -->
        <TextBox Grid.Row="4" x:Name="tbLog" Height="90" IsReadOnly="True" Margin="14,10,14,0"
                 VerticalScrollBarVisibility="Auto" TextWrapping="Wrap"
                 VerticalContentAlignment="Top" FontFamily="Consolas" FontSize="11"
                 Background="White" BorderBrush="#D5DDE5"/>

        <!-- ============ BOTTOM BUTTON ROW (right aligned) ============ -->
        <StackPanel Grid.Row="5" Orientation="Horizontal" HorizontalAlignment="Right" Margin="14,10,14,10">
            <Button x:Name="btnRefresh" Content="Refresh" Style="{StaticResource Btn}"
                    ToolTip="Reload the Type / Level lists from the open project"/>
            <Button x:Name="btnWall" Content="Create WALLS" Style="{StaticResource Btn}" MinWidth="112"/>
            <Button x:Name="btnFloor" Content="Create FLOORS" Style="{StaticResource Btn}" MinWidth="112"/>
            <Button x:Name="btnCeil" Content="Create CEILINGS" Style="{StaticResource Btn}" MinWidth="124"/>
            <Button x:Name="btnClose" Content="Close" Style="{StaticResource Btn}"/>
        </StackPanel>

        <!-- ============ FOOTER / STATUS ============ -->
        <Border Grid.Row="6" Background="#4A7A9E" Padding="10,6">
            <TextBlock x:Name="tbStatus" Foreground="White" FontSize="11" TextWrapping="Wrap"
                       HorizontalAlignment="Center" TextAlignment="Center"
                       Text="(c) 2026 Tran The Anh - All Rights Reserved"/>
        </Border>
    </Grid>
</Window>
"""


class RoomBuilderWindow(forms.WPFWindow):
    def __init__(self, doc):
        try:
            forms.WPFWindow.__init__(self, XAML, literal_string=True, handle_esc=False)
        except TypeError:
            forms.WPFWindow.__init__(self, XAML, literal_string=True)

        self.busy = False
        self.room_ids = []
        self.room_doc = None
        self.room_text = u""
        self.handler = ActionHandler()
        self.ext_event = UI.ExternalEvent.Create(self.handler)
        try:
            self.cfg = script.get_config(u"RoomBuilder")
        except Exception:
            self.cfg = None

        fill_combo(self.cbWallLoc, [
            (u"Wall OUTSIDE the Room (interior face on the boundary)", LOC_OUTSIDE),
            (u"Wall centerline on the boundary", LOC_CENTER),
            (u"Wall INSIDE the Room (exterior face on the boundary)", LOC_INSIDE),
        ])
        self.load_lists(doc)
        self.load_cfg()
        self.update_enabled()
        self.refresh_room_ui()
        self.log(u"Pick a tab, set parameters, Select Rooms, then Create. The Room list is shared by all 3 tabs.")

        self.btnPick.Click += self.on_pick
        self.btnClose.Click += self.on_close_click
        self.btnWall.Click += self.on_wall
        self.btnFloor.Click += self.on_floor
        self.btnCeil.Click += self.on_ceil
        self.btnRefresh.Click += self.on_refresh
        self.cbWallTop.SelectionChanged += self.on_ui_changed
        self.chkWallAuto.Click += self.on_ui_changed
        self.chkFloorAuto.Click += self.on_ui_changed
        self.chkCeilAuto.Click += self.on_ui_changed
        self.Closed += self.on_closed

    # ---- load data -------------------------------------------------------
    def load_lists(self, doc):
        levels = get_levels(doc)
        lvl_items = [(level_text(l), l.Id) for l in levels]
        fill_combo(self.cbWallType, [(type_text(t), t.Id) for t in get_wall_types(doc)])
        fill_combo(self.cbWallBase, lvl_items)
        top_items = [(u"Unconnected (enter height)", TAG_UNCONNECTED),
                     (u"Next Level (automatic)", TAG_NEXT)] + lvl_items
        fill_combo(self.cbWallTop, top_items, default_index=1)
        fill_combo(self.cbFloorType, [(type_text(t), t.Id) for t in get_floor_types(doc)])
        fill_combo(self.cbFloorLevel, lvl_items)
        fill_combo(self.cbCeilType, [(type_text(t), t.Id) for t in get_ceiling_types(doc)])
        fill_combo(self.cbCeilLevel, lvl_items)

    def _cfg_get(self, key):
        try:
            if self.cfg is not None:
                v = self.cfg.get_option(key, u"")
                return u"{}".format(v) if v is not None else u""
        except Exception:
            pass
        return u""

    def _cfg_set(self, key, value):
        try:
            if self.cfg is not None:
                self.cfg.set_option(key, value)
        except Exception:
            pass

    def load_cfg(self):
        try:
            for key, name in CFG_COMBOS:
                select_text(getattr(self, name), self._cfg_get(key))
            for key, name in CFG_TEXTS:
                v = self._cfg_get(key)
                if v:
                    getattr(self, name).Text = v
            for key, name in CFG_CHECKS:
                v = self._cfg_get(key)
                if v:
                    getattr(self, name).IsChecked = (v == u"1")
            mode = self._cfg_get("mode")
            for m, rb in (("pick", self.rbPick), ("multi", self.rbMulti),
                          ("sel", self.rbSel), ("view", self.rbView)):
                if m == mode:
                    rb.IsChecked = True
        except Exception:
            pass

    def save_cfg(self):
        try:
            for key, name in CFG_COMBOS:
                it = getattr(self, name).SelectedItem
                if it is not None:
                    self._cfg_set(key, u"{}".format(it.Content))
            for key, name in CFG_TEXTS:
                self._cfg_set(key, getattr(self, name).Text)
            for key, name in CFG_CHECKS:
                self._cfg_set(key, u"1" if getattr(self, name).IsChecked else u"0")
            self._cfg_set("mode", self.get_mode())
            script.save_config()
        except Exception:
            pass

    # ---- UI ----------------------------------------------------------------
    def update_enabled(self):
        self.cbWallBase.IsEnabled = not bool(self.chkWallAuto.IsChecked)
        self.cbFloorLevel.IsEnabled = not bool(self.chkFloorAuto.IsChecked)
        self.cbCeilLevel.IsEnabled = not bool(self.chkCeilAuto.IsChecked)
        top = tag_of(self.cbWallTop)
        self.tbWallTopOff.IsEnabled = (top != TAG_UNCONNECTED)
        self.tbWallHeight.IsEnabled = (top == TAG_UNCONNECTED or top == TAG_NEXT)

    def on_ui_changed(self, sender, args):
        self.update_enabled()

    def on_close_click(self, sender, args):
        self.Close()

    def on_closed(self, sender, args):
        self.save_cfg()

    def set_status(self, text, error=False):
        """Status messages go to the log; the footer stays as the copyright line."""
        self.log((u"\u2716 " if error else u"") + text)

    def log(self, text):
        self.tbLog.AppendText(text + u"\n")
        self.tbLog.ScrollToEnd()

    def get_mode(self):
        if self.rbMulti.IsChecked:
            return "multi"
        if self.rbSel.IsChecked:
            return "sel"
        if self.rbView.IsChecked:
            return "view"
        return "pick"

    # ---- collect parameters (UI thread, no Revit API calls) ------
    def collect(self, kind):
        s = {}
        if kind == "wall":
            it = self.cbWallType.SelectedItem
            if it is None:
                raise UserError(u"No Wall Type selected.")
            s["type_id"] = it.Tag
            s["loc"] = tag_of(self.cbWallLoc)
            s["auto_level"] = bool(self.chkWallAuto.IsChecked)
            if not s["auto_level"]:
                it = self.cbWallBase.SelectedItem
                if it is None:
                    raise UserError(u"No Base Constraint selected.")
                s["base_id"] = it.Tag
            s["base_off"] = parse_mm(self.tbWallBaseOff, u"Base Offset", 0.0)
            top = tag_of(self.cbWallTop)
            if top is None:
                raise UserError(u"No Top Constraint selected.")
            s["top"] = top
            s["top_off"] = parse_mm(self.tbWallTopOff, u"Top Offset", 0.0)
            s["height"] = parse_mm(self.tbWallHeight, u"Unconnected Height", 3000.0 / MM)
            s["skip_dup"] = bool(self.chkWallSkip.IsChecked)
        elif kind == "floor":
            it = self.cbFloorType.SelectedItem
            if it is None:
                raise UserError(u"No Floor Type selected.")
            s["type_id"] = it.Tag
            s["auto_level"] = bool(self.chkFloorAuto.IsChecked)
            if not s["auto_level"]:
                it = self.cbFloorLevel.SelectedItem
                if it is None:
                    raise UserError(u"No Level selected.")
                s["level_id"] = it.Tag
            s["off"] = parse_mm(self.tbFloorOff, u"Height Offset", 0.0)
        else:
            it = self.cbCeilType.SelectedItem
            if it is None:
                raise UserError(u"No Ceiling Type selected.")
            s["type_id"] = it.Tag
            s["auto_level"] = bool(self.chkCeilAuto.IsChecked)
            if not s["auto_level"]:
                it = self.cbCeilLevel.SelectedItem
                if it is None:
                    raise UserError(u"No Level selected.")
                s["level_id"] = it.Tag
            s["off"] = parse_mm(self.tbCeilOff, u"Height Offset", 0.0)
        return s

    # ---- button events -------------------------------------------------------
    def _start(self, kind):
        if self.busy:
            return
        if not self.room_ids:
            self.set_status(u"No Rooms selected. Click ① Select Rooms first.", error=True)
            return
        try:
            s = self.collect(kind)
        except Exception as ex:
            self.set_status(err_text(ex), error=True)
            return
        self.handler.job = lambda uiapp: self.run_job(uiapp, kind, s)
        self.ext_event.Raise()

    def on_pick(self, sender, args):
        if self.busy:
            return
        mode = self.get_mode()
        self.handler.job = lambda uiapp: self.pick_job(uiapp, mode)
        self.ext_event.Raise()

    def on_wall(self, sender, args):
        self._start("wall")

    def on_floor(self, sender, args):
        self._start("floor")

    def on_ceil(self, sender, args):
        self._start("ceiling")

    def on_refresh(self, sender, args):
        if self.busy:
            return

        def job(uiapp):
            uidoc = uiapp.ActiveUIDocument
            if uidoc is None:
                self.set_status(u"No project is open.", error=True)
                return
            self.load_lists(uidoc.Document)
            self.update_enabled()
            self.set_status(u"Type / Level lists refreshed.")
        self.handler.job = job
        self.ext_event.Raise()

    # ---- ① select Rooms (runs in the Revit API context via ExternalEvent) ------
    def refresh_room_ui(self):
        n = len(self.room_ids)
        if n:
            txt = u"{} Room(s) selected: {}".format(n, self.room_text)
        else:
            txt = u"No Rooms selected."
        self.tbStatSel.Text = u"{}".format(n)
        self.tbStatRooms.Text = self.room_text if n else u"None"
        for name in ("btnWall", "btnFloor", "btnCeil"):
            getattr(self, name).IsEnabled = (n > 0)

    def clear_rooms(self):
        self.room_ids = []
        self.room_doc = None
        self.room_text = u""
        self.refresh_room_ui()

    def pick_job(self, uiapp, mode):
        uidoc = uiapp.ActiveUIDocument
        if uidoc is None:
            self.set_status(u"No project is open.", error=True)
            return
        doc = uidoc.Document
        if doc.IsFamilyDocument:
            self.set_status(u"Please open a project (not a family).", error=True)
            return

        self.busy = True
        self.IsEnabled = False
        try:
            if mode == "pick":
                rooms = self.pick_rooms_loop(uidoc, doc)
            else:
                rooms = self.collect_rooms(uidoc, doc, mode)
            if not rooms:
                if mode == "pick":
                    self.set_status(u"No Room selected; keeping the previous selection.")
                else:
                    self.set_status(u"No valid Rooms (must be placed and enclosed). Keeping the previous selection.", error=True)
                return
            self.room_ids = [r.Id for r in rooms]
            self.room_doc = doc_key(doc)
            labels = [room_label(r) for r in rooms]
            self.room_text = u", ".join(labels[:4]) + (u" ..." if len(labels) > 4 else u"")
            try:
                ids = List[DB.ElementId]()
                for eid in self.room_ids:
                    ids.Add(eid)
                uidoc.Selection.SetElementIds(ids)
            except Exception:
                pass
            self.refresh_room_ui()
            self.set_status(u"{} Room(s) selected. Click ② to create.".format(len(rooms)))
            self.log(u"● {} Room(s) selected: {}".format(len(rooms), self.room_text))
        except Exception as ex:
            self.set_status(err_text(ex), error=True)
        finally:
            self.IsEnabled = True
            self.busy = False
            self.save_cfg()
            try:
                self.Activate()
            except Exception:
                pass

    def pick_rooms_loop(self, uidoc, doc):
        """Click Rooms one by one; click again to deselect; Esc to finish."""
        flt = RoomSelectionFilter()
        rooms = []
        while True:
            prompt = u"Click a Room to select / deselect ({} selected). Esc to finish".format(len(rooms))
            try:
                ref = uidoc.Selection.PickObject(UI.Selection.ObjectType.Element, flt, prompt)
            except OperationCanceledException:
                break
            room = doc.GetElement(ref.ElementId)
            found = None
            for r in rooms:
                if r.Id.ToString() == room.Id.ToString():
                    found = r
                    break
            if found is not None:
                rooms.remove(found)
            else:
                rooms.append(room)
        return rooms

    def collect_rooms(self, uidoc, doc, mode):
        rooms = []
        if mode == "multi":
            prompt = u"Window-select Rooms, then click Finish (Esc to cancel)"
            try:
                refs = uidoc.Selection.PickObjects(
                    UI.Selection.ObjectType.Element, RoomSelectionFilter(), prompt)
            except OperationCanceledException:
                return []
            rooms = [doc.GetElement(r.ElementId) for r in refs]
        elif mode == "sel":
            for eid in uidoc.Selection.GetElementIds():
                el = doc.GetElement(eid)
                if isinstance(el, DB.Architecture.Room) and el.Area > 0:
                    rooms.append(el)
        else:  # view
            col = DB.FilteredElementCollector(doc, doc.ActiveView.Id) \
                .OfCategory(DB.BuiltInCategory.OST_Rooms).WhereElementIsNotElementType()
            for el in col:
                if isinstance(el, DB.Architecture.Room) and el.Area > 0:
                    rooms.append(el)
        return rooms

    # ---- ② create elements for the selected Rooms --------------------------------
    def run_job(self, uiapp, kind, s):
        uidoc = uiapp.ActiveUIDocument
        if uidoc is None:
            self.set_status(u"No project is open.", error=True)
            return
        doc = uidoc.Document
        if doc.IsFamilyDocument:
            self.set_status(u"Please open a project (not a family).", error=True)
            return
        if doc_key(doc) != self.room_doc:
            self.clear_rooms()
            self.set_status(u"The open project differs from the one where Rooms were selected. Please select Rooms again.", error=True)
            return

        rooms = []
        for eid in self.room_ids:
            el = doc.GetElement(eid)
            if isinstance(el, DB.Architecture.Room) and el.Area > 0:
                rooms.append(el)
        missing = len(self.room_ids) - len(rooms)
        if not rooms:
            self.clear_rooms()
            self.set_status(u"The selected Rooms are no longer valid. Please select Rooms again.", error=True)
            return
        if missing:
            self.log(u"⚠ {} Room(s) were deleted or are no longer enclosed; skipped".format(missing))

        unit = KIND_INFO[kind][0]
        ctx = Ctx(doc)
        self.busy = True
        self.IsEnabled = False
        try:
            created, failed = self.process_rooms(doc, rooms, kind, s, ctx)
            msg = u"Done: created {} {}".format(created, unit)
            if failed:
                msg += u", {} Room(s) failed/skipped (see log)".format(failed)
            self.set_status(msg, error=(created == 0 and failed > 0))
        except Exception as ex:
            self.set_status(err_text(ex), error=True)
        finally:
            self.IsEnabled = True
            self.busy = False
            self.save_cfg()
            try:
                self.Activate()
            except Exception:
                pass

    def process_rooms(self, doc, rooms, kind, s, ctx):
        tg = None
        if len(rooms) > 1:
            tg = DB.TransactionGroup(doc, u"Room Builder - {}".format(KIND_INFO[kind][1]))
            tg.Start()
        created, failed = 0, 0
        try:
            for room in rooms:
                n, note = self.process_one(doc, room, kind, s, ctx)
                created += n
                if n == 0:
                    failed += 1
        finally:
            if tg is not None:
                if created > 0:
                    tg.Assimilate()
                else:
                    tg.RollBack()
        return created, failed

    def process_one(self, doc, room, kind, s, ctx):
        """Create for one Room in its own Transaction. Returns (element count, note)."""
        label = room_label(room)
        unit = KIND_INFO[kind][0]
        if room.Area <= 0:
            self.log(u"✖ {}: Room is not placed or not enclosed".format(label))
            return 0, u""

        t = DB.Transaction(doc, u"Room Builder - {} - {}".format(KIND_INFO[kind][1], label))
        t.Start()
        try:
            fho = t.GetFailureHandlingOptions()
            fho.SetFailuresPreprocessor(WarningSwallower())
            t.SetFailureHandlingOptions(fho)

            if kind == "wall":
                n, note, keys = create_walls(doc, room, s, ctx)
            else:
                n, note, keys = create_flat(doc, room, kind, s, ctx)

            if n == 0:
                t.RollBack()
                self.log(u"✖ {}: {}".format(label, note or u"could not create"))
                return 0, note

            status = t.Commit()
            if status != DB.TransactionStatus.Committed:
                self.log(u"✖ {}: Revit could not commit the transaction".format(label))
                return 0, u""
            if keys and ctx._wall_keys is not None:
                for k in keys:
                    ctx._wall_keys.add(k)
            self.log(u"✔ {}: created {} {}{}".format(
                label, n, unit, (u" (" + note + u")") if note else u""))
            return n, note
        except Exception as ex:
            try:
                if t.GetStatus() == DB.TransactionStatus.Started:
                    t.RollBack()
            except Exception:
                pass
            self.log(u"✖ {}: {}".format(label, err_text(ex)))
            return 0, err_text(ex)


# ----------------------------------------------------------------------------
# Entry point
# ----------------------------------------------------------------------------
def main():
    prev = getattr(sys, "_room_builder_window", None)
    if prev is not None:
        try:
            if prev.IsVisible:
                if prev.WindowState == WindowState.Minimized:
                    prev.WindowState = WindowState.Normal
                prev.Activate()
                return
        except Exception:
            pass

    doc = __revit__.ActiveUIDocument.Document
    if doc.IsFamilyDocument:
        forms.alert(u"Please open a project (not a family) to use this tool.")
        return

    win = RoomBuilderWindow(doc)
    sys._room_builder_window = win
    win.Show()


main()
