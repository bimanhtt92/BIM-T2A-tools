# -*- coding: utf-8 -*-
__title__ = "Enclosure\nBuilder"
__doc__ = ("Create enclosure walls and floor around selected walls (straight and curved): "
           "walls only on faces exposed to air, floor on top split along the joints.")

__persistentengine__ = True

import os
import sys
import math
import tempfile
import traceback

LOG_PATH = os.path.join(tempfile.gettempdir(), "T2A_EnclosureBuilder.log")


def log_msg(msg):
    try:
        with open(LOG_PATH, "a") as f:
            f.write(msg.encode("utf-8") + "\n")
    except Exception:
        pass


try:
    import clr
    clr.AddReference("System")
    clr.AddReference("PresentationCore")
    clr.AddReference("PresentationFramework")
    clr.AddReference("WindowsBase")

    import System
    from System.Windows.Media import BrushConverter
    from System.Collections.Generic import List
    from System.Windows.Interop import WindowInteropHelper
    from System.Diagnostics import Process
    from Autodesk.Revit import DB, UI
    from Autodesk.Revit.Exceptions import OperationCanceledException
    from pyrevit import revit, forms

    doc = revit.doc
    uidoc = revit.uidoc
except Exception as ex:
    err = u"Startup import error: {}\n\nTraceback:\n{}".format(ex, traceback.format_exc())
    log_msg(err)
    try:
        from pyrevit import forms
        forms.alert(u"Error during startup:\n{}\n\nLog saved to: {}".format(ex, LOG_PATH), title="Enclosure Builder")
    except Exception:
        pass
    raise

MM = 1.0 / 304.8
TWO_PI = 2.0 * math.pi
DEFAULT_TOL = 0.003  # ft, Revit ShortCurveTolerance (~0.8 mm)

try:
    bc = BrushConverter()
    BRUSH_GRAY = bc.ConvertFromString("#7F93A5")
    BRUSH_DARK = bc.ConvertFromString("#222222")
except Exception:
    BRUSH_GRAY = None
    BRUSH_DARK = None

XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Enclosure Builder" Width="760" Height="780" MinWidth="700" MinHeight="660"
        WindowStartupLocation="CenterScreen" Background="#EEF2F7"
        FontFamily="Segoe UI" FontSize="12" ShowInTaskbar="False">
  <Window.Resources>
    <SolidColorBrush x:Key="Primary" Color="#4A7BA0"/>
    <SolidColorBrush x:Key="PrimaryDark" Color="#3A6585"/>
    <SolidColorBrush x:Key="PrimaryDisabled" Color="#A7B8C8"/>
    <SolidColorBrush x:Key="Line" Color="#C9D3DD"/>

    <Style TargetType="Button">
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Height" Value="34"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{StaticResource Primary}" CornerRadius="2" Padding="14,0">
              <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="{StaticResource PrimaryDark}"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Background" Value="{StaticResource PrimaryDisabled}"/>
                <Setter Property="Foreground" Value="#E8EEF3"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>

    <Style TargetType="TabItem">
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="TabItem">
            <Border x:Name="bd" BorderBrush="{StaticResource Line}" BorderThickness="1,1,1,0"
                    Background="#E3EAF1" Padding="22,7" Margin="0,0,2,0" CornerRadius="3,3,0,0">
              <ContentPresenter ContentSource="Header" HorizontalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsSelected" Value="True">
                <Setter TargetName="bd" Property="Background" Value="White"/>
                <Setter Property="Foreground" Value="{StaticResource PrimaryDark}"/>
                <Setter Property="FontWeight" Value="Bold"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>

    <Style TargetType="TextBox">
      <Setter Property="Height" Value="32"/>
      <Setter Property="Padding" Value="8,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="BorderBrush" Value="{StaticResource Line}"/>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="32"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="BorderBrush" Value="{StaticResource Line}"/>
    </Style>
    <Style x:Key="Field" TargetType="TextBlock">
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#333333"/>
      <Setter Property="Margin" Value="0,14,0,5"/>
    </Style>
    <Style x:Key="Hint" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#8A97A3"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
      <Setter Property="Margin" Value="0,5,0,0"/>
    </Style>
    <Style x:Key="Head" TargetType="TextBlock">
      <Setter Property="Foreground" Value="{StaticResource Primary}"/>
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="FontSize" Value="15"/>
    </Style>
    <Style x:Key="Cap" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#6B7885"/>
      <Setter Property="FontSize" Value="10"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
    </Style>
  </Window.Resources>

  <Grid>
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="96"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <TextBlock Grid.Row="0" Text="Enclosure Builder" FontSize="22" FontWeight="Bold"
               Foreground="#A9C1D9" Margin="12,8,12,6"/>

    <Border Grid.Row="1" Background="{StaticResource Primary}" Padding="12,7">
      <TextBlock Foreground="White" FontWeight="SemiBold" FontSize="13"
                 Text="Enclosure Builder v1.3.0  -  Wall / Floor  (straight + curved walls)"/>
    </Border>

    <Grid Grid.Row="2" Margin="12,12,12,10">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="170"/>
        <ColumnDefinition Width="12"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>
      <Border Background="White" BorderBrush="{StaticResource Line}" BorderThickness="1" Padding="12,8">
        <StackPanel>
          <TextBlock Style="{StaticResource Cap}" Text="SELECTED WALLS"/>
          <TextBlock x:Name="lbl_count" Text="0" FontSize="20" FontWeight="Bold"/>
        </StackPanel>
      </Border>
      <Border Grid.Column="2" Background="White" BorderBrush="{StaticResource Line}" BorderThickness="1" Padding="12,8">
        <StackPanel>
          <TextBlock Style="{StaticResource Cap}" Text="WALLS"/>
          <TextBlock x:Name="lbl_walls" Text="None" FontSize="14" FontWeight="Bold"
                     Foreground="#7F93A5" TextTrimming="CharacterEllipsis" Margin="0,4,0,0"/>
        </StackPanel>
      </Border>
    </Grid>

    <Grid Grid.Row="3" Margin="12,0,12,10">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="200"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <Border Background="White" BorderBrush="{StaticResource Line}" BorderThickness="1" Padding="14">
        <StackPanel>
          <TextBlock Style="{StaticResource Cap}" Text="SELECT WALLS" FontSize="11"/>
          <Button x:Name="btn_select" Content="Select Walls" Margin="0,8,0,16" Click="on_select"/>
          <TextBlock Style="{StaticResource Cap}" Text="SELECTION MODE" FontSize="11"/>
          <RadioButton x:Name="rb_click" Content="Click one by one (Esc = finish)" IsChecked="True" Margin="0,10,0,0"/>
          <RadioButton x:Name="rb_window" Content="Window-select multiple" Margin="0,8,0,0"/>
          <RadioButton x:Name="rb_current" Content="Already selected in Revit" Margin="0,8,0,0"/>
          <RadioButton x:Name="rb_view" Content="All walls in active view" Margin="0,8,0,0"/>
        </StackPanel>
      </Border>

      <TabControl Grid.Column="1" Margin="12,0,0,0" BorderBrush="{StaticResource Line}" Background="White" Padding="0">
        <TabItem Header="Wall">
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel Margin="16,14,16,16">
              <TextBlock Style="{StaticResource Head}" Text="Create ENCLOSURE WALLS around the selected walls"/>

              <TextBlock Style="{StaticResource Field}" Text="Wall Type"/>
              <ComboBox x:Name="cb_walltype"/>

              <TextBlock Style="{StaticResource Field}" Text="Gap between enclosure inner face and source wall (mm)"/>
              <TextBox x:Name="tb_gap" Text="50"/>
              <TextBlock Style="{StaticResource Hint}"
                         Text="Enclosure walls are created only on faces exposed to air. Faces where selected / joined walls touch each other are skipped and the enclosure turns the corner on the outline of the whole group. Walls with an edited profile get enclosure walls that follow the same top profile. Wall thickness comes from the Wall Type."/>

              <TextBlock Style="{StaticResource Field}" Text="Base Offset relative to source wall base (mm)"/>
              <TextBox x:Name="tb_baseoff" Text="0"/>

              <TextBlock Style="{StaticResource Field}" Text="Extra height above source wall top (mm)"/>
              <TextBox x:Name="tb_extra" Text="100"/>

              <CheckBox x:Name="chk_struct" Content="Structural walls" Margin="0,16,0,0"/>
              <CheckBox x:Name="chk_anytouch" Margin="0,10,0,0">
                <TextBlock TextWrapping="Wrap" Text="Treat ANY touching wall in the model as contact (not only selected / joined walls)"/>
              </CheckBox>
            </StackPanel>
          </ScrollViewer>
        </TabItem>

        <TabItem Header="Floor">
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel Margin="16,14,16,16">
              <TextBlock Style="{StaticResource Head}" Text="Create the TOP FLOOR of the enclosure"/>

              <CheckBox x:Name="chk_floor" Content="Create floor on top" IsChecked="True" Margin="0,14,0,0"/>

              <TextBlock Style="{StaticResource Field}" Text="Floor Type"/>
              <ComboBox x:Name="cb_floortype"/>

              <TextBlock Style="{StaticResource Field}" Text="Overhang beyond the outer face of enclosure walls (mm)"/>
              <TextBox x:Name="tb_overhang" Text="0"/>
              <TextBlock Style="{StaticResource Hint}"
                         Text="The top is capped with floors, one piece per source wall, split along the join line at corners and joints (mitre, butt). Edited top profiles give stepped / sloped floors. The floor top face sits at the enclosure top and enclosure walls stop at the underside of the floor."/>
            </StackPanel>
          </ScrollViewer>
        </TabItem>
      </TabControl>
    </Grid>

    <TextBox Grid.Row="4" x:Name="tb_log" Margin="12,0,12,10" IsReadOnly="True" FontFamily="Consolas"
             FontSize="11" TextWrapping="Wrap" VerticalScrollBarVisibility="Auto"
             VerticalContentAlignment="Top" Padding="8,6" Height="Auto"
             Text="Pick a tab, set parameters, Select Walls, then Create. Straight and curved walls are supported. The window stays open while you select."/>

    <StackPanel Grid.Row="5" Orientation="Horizontal" HorizontalAlignment="Right" Margin="12,0,12,12">
      <Button Content="Refresh" Width="110" Click="on_refresh" Margin="0,0,8,0"/>
      <Button x:Name="btn_create" Content="Create ENCLOSURE" Width="170" IsEnabled="False" Click="on_create" Margin="0,0,8,0"/>
      <Button Content="Close" Width="110" Click="on_close"/>
    </StackPanel>

    <Border Grid.Row="6" Background="{StaticResource Primary}" Padding="8">
      <TextBlock Text="Enclosure Builder  -  pyRevit" Foreground="White" HorizontalAlignment="Center" FontSize="11"/>
    </Border>
  </Grid>
</Window>
"""


# ======================================================================
# GEOM-BEGIN  --  pure python plan / profile geometry (no Revit API here)
# Units are Revit internal units (feet).
#
# Model: every selected wall is a closed CCW polygon in plan (interior on
# the left of every edge).  An edge piece is "exposed" when the point just
# outside it is not inside another wall.  Enclosure walls follow exposed
# pieces; the top cap of every wall is the polygon with exposed pieces
# pushed outwards and covered (joined) pieces left where they are, so the
# join line (e.g. a mitre) splits the floor exactly as in the drawing.
# ======================================================================
import math

LINK_TOL = 0.03      # max gap between ends of consecutive boundary pieces (~9 mm)
EPS_OUT = 0.0033     # probe distance for the "touching another wall" test (~1 mm)
SAG_TOL = 0.001      # chord sagitta used when tessellating arcs (~0.3 mm)
MIN_LEN = 0.003      # shortest primitive that is kept (~1 mm)
SUP_TOL = 0.0005     # tolerance for "same supporting line / circle"
PI2 = 2.0 * math.pi


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _unit(a):
    l = math.hypot(a[0], a[1])
    if l < 1e-12:
        return (0.0, 0.0)
    return (a[0] / l, a[1] / l)


def _polar(c, r, a):
    return (c[0] + r * math.cos(a), c[1] + r * math.sin(a))


def _angle(c, p):
    return math.atan2(p[1] - c[1], p[0] - c[0])


def _area(pts):
    s = 0.0
    n = len(pts)
    for i in range(n):
        a = pts[i]
        b = pts[(i + 1) % n]
        s += a[0] * b[1] - b[0] * a[1]
    return 0.5 * s


# ------------------------------------------------------------------ Edge
class Edge(object):
    """Plan primitive: line segment ('L') or circular arc ('A').
    The direction of travel is p0 -> p1; the outward side is the RIGHT-hand
    side of the direction of travel (polygons are CCW, material on the left)."""

    def __init__(self, kind, p0=None, p1=None, c=None, r=None, a0=0.0, a1=0.0, tag=None):
        self.kind = kind
        self.tag = tag
        self.c = c
        self.r = r
        self.a0 = a0
        self.a1 = a1
        if kind == 'A':
            self.p0 = _polar(c, r, a0)
            self.p1 = _polar(c, r, a1)
            self.ccw = a1 > a0
        else:
            self.p0 = p0
            self.p1 = p1
            self.ccw = None

    def length(self):
        if self.kind == 'L':
            return _dist(self.p0, self.p1)
        return self.r * abs(self.a1 - self.a0)

    def pt(self, t):
        if self.kind == 'L':
            return (self.p0[0] + (self.p1[0] - self.p0[0]) * t,
                    self.p0[1] + (self.p1[1] - self.p0[1]) * t)
        return _polar(self.c, self.r, self.a0 + (self.a1 - self.a0) * t)

    def out_normal(self, t=0.5):
        if self.kind == 'L':
            d = _unit(_sub(self.p1, self.p0))
            return (d[1], -d[0])
        a = self.a0 + (self.a1 - self.a0) * t
        rad = (math.cos(a), math.sin(a))
        if self.ccw:
            return rad
        return (-rad[0], -rad[1])

    def offset(self, d):
        """Shift outwards by d (d may be 0 or negative)."""
        if self.kind == 'L':
            n = self.out_normal()
            return Edge('L', (self.p0[0] + n[0] * d, self.p0[1] + n[1] * d),
                        (self.p1[0] + n[0] * d, self.p1[1] + n[1] * d), tag=self.tag)
        r2 = self.r + (d if self.ccw else -d)
        if r2 < 1e-4:
            raise ValueError("arc radius collapses when offset")
        return Edge('A', c=self.c, r=r2, a0=self.a0, a1=self.a1, tag=self.tag)

    def sub(self, t0, t1):
        if self.kind == 'L':
            return Edge('L', self.pt(t0), self.pt(t1), tag=self.tag)
        return Edge('A', c=self.c, r=self.r,
                    a0=self.a0 + (self.a1 - self.a0) * t0,
                    a1=self.a0 + (self.a1 - self.a0) * t1, tag=self.tag)

    def reversed(self):
        if self.kind == 'L':
            return Edge('L', self.p1, self.p0, tag=self.tag)
        return Edge('A', c=self.c, r=self.r, a0=self.a1, a1=self.a0, tag=self.tag)

    def same_support(self, o):
        if self.kind != o.kind:
            return False
        if self.kind == 'L':
            d1 = _unit(_sub(self.p1, self.p0))
            d2 = _unit(_sub(o.p1, o.p0))
            if abs(_cross(d1, d2)) > 1e-4:
                return False
            return abs(_cross(_sub(o.p0, self.p0), d1)) < SUP_TOL
        return _dist(self.c, o.c) < SUP_TOL and abs(self.r - o.r) < SUP_TOL


def Line(p0, p1, tag=None):
    return Edge('L', p0, p1, tag=tag)


def Arc(c, r, a0, a1, tag=None):
    return Edge('A', c=c, r=r, a0=a0, a1=a1, tag=tag)


# --------------------------------------------------------- intersections
def _line_circle(p, d, c, r):
    f = _sub(p, c)
    b = _dot(f, d)
    cc = _dot(f, f) - r * r
    disc = b * b - cc
    if disc < 0:
        return []
    s = math.sqrt(disc)
    return [(p[0] + d[0] * (-b - s), p[1] + d[1] * (-b - s)),
            (p[0] + d[0] * (-b + s), p[1] + d[1] * (-b + s))]


def _circle_circle(c0, r0, c1, r1):
    d = _dist(c0, c1)
    if d < 1e-9 or d > r0 + r1 or d < abs(r0 - r1):
        return []
    a = (r0 * r0 - r1 * r1 + d * d) / (2.0 * d)
    h = math.sqrt(max(0.0, r0 * r0 - a * a))
    ux, uy = (c1[0] - c0[0]) / d, (c1[1] - c0[1]) / d
    mx, my = c0[0] + ux * a, c0[1] + uy * a
    return [(mx - uy * h, my + ux * h), (mx + uy * h, my - ux * h)]


def support_points(e, f):
    """Intersections of the supporting infinite line / full circle of e and f."""
    if e.kind == 'L' and f.kind == 'L':
        d1 = _unit(_sub(e.p1, e.p0))
        d2 = _unit(_sub(f.p1, f.p0))
        den = _cross(d1, d2)
        if abs(den) < 1e-9:
            return []
        t = _cross(_sub(f.p0, e.p0), d2) / den
        return [(e.p0[0] + d1[0] * t, e.p0[1] + d1[1] * t)]
    if e.kind == 'L':
        return _line_circle(e.p0, _unit(_sub(e.p1, e.p0)), f.c, f.r)
    if f.kind == 'L':
        return _line_circle(f.p0, _unit(_sub(f.p1, f.p0)), e.c, e.r)
    return _circle_circle(e.c, e.r, f.c, f.r)


def intersect_near(e, f, near):
    pts = support_points(e, f)
    if not pts:
        return None
    best = pts[0]
    for p in pts[1:]:
        if _dist(p, near) < _dist(best, near):
            best = p
    return best


# ------------------------------------------------- polygons and coverage
class Poly(object):
    def __init__(self, pts, owner=None):
        self.pts = pts
        self.owner = owner
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        self.bbox = (min(xs), min(ys), max(xs), max(ys))

    def contains(self, q):
        b = self.bbox
        if q[0] < b[0] or q[0] > b[2] or q[1] < b[1] or q[1] > b[3]:
            return False
        inside = False
        pts = self.pts
        n = len(pts)
        j = n - 1
        for i in range(n):
            xi, yi = pts[i]
            xj, yj = pts[j]
            if (yi > q[1]) != (yj > q[1]):
                xint = (xj - xi) * (q[1] - yi) / (yj - yi) + xi
                if q[0] < xint:
                    inside = not inside
            j = i
        return inside


def tessellate_edges(edges):
    pts = []
    for e in edges:
        if e.kind == 'L':
            pts.append(e.p0)
        else:
            sweep = abs(e.a1 - e.a0)
            if e.r > SAG_TOL:
                dth = 2.0 * math.acos(max(-1.0, min(1.0, 1.0 - SAG_TOL / e.r)))
            else:
                dth = math.pi / 2.0
            n = max(2, int(math.ceil(sweep / dth)))
            for i in range(n):
                pts.append(e.pt(i / float(n)))
    return pts


def edge_intervals(edge, others):
    """Split an edge into [(t0, t1, exposed)] using the probe test."""
    L = edge.length()
    if L < MIN_LEN:
        return [(0.0, 1.0, True)]
    n = max(4, min(800, int(math.ceil(L / 0.05))))

    def exposed_at(t):
        p = edge.pt(t)
        o = edge.out_normal(t)
        q = (p[0] + o[0] * EPS_OUT, p[1] + o[1] * EPS_OUT)
        for poly in others:
            if poly.contains(q):
                return False
        return True

    flags = [exposed_at((i + 0.5) / n) for i in range(n)]
    bounds = [0.0]
    states = [flags[0]]
    for i in range(1, n):
        if flags[i] != flags[i - 1]:
            lo = (i - 0.5) / n
            hi = (i + 0.5) / n
            flo = flags[i - 1]
            for _ in range(32):
                mid = 0.5 * (lo + hi)
                if exposed_at(mid) == flo:
                    lo = mid
                else:
                    hi = mid
            bounds.append(0.5 * (lo + hi))
            states.append(flags[i])
    bounds.append(1.0)
    ivs = [(bounds[k], bounds[k + 1], states[k]) for k in range(len(states))]

    out = []
    for a, b, s in ivs:
        if out and (b - a) * L < MIN_LEN:
            out[-1] = (out[-1][0], b, out[-1][2])
            continue
        if out and out[-1][2] == s:
            out[-1] = (out[-1][0], b, s)
        else:
            out.append((a, b, s))
    if len(out) > 1 and (out[0][1] - out[0][0]) * L < MIN_LEN:
        out[1] = (out[0][0], out[1][1], out[1][2])
        out.pop(0)
    return out


def split_polygon(edges, others):
    """Ring-ordered [(Edge, exposed)] for a CCW polygon."""
    subs = []
    for e in edges:
        for a, b, ex in edge_intervals(e, others):
            subs.append((e.sub(a, b), ex))
    return subs


# --------------------------------------------------- primitive trimming
def trim_prim(edge, p_start, p_end):
    """Same supporting line/circle and direction, new end points."""
    if edge.kind == 'L':
        return Edge('L', p_start, p_end, tag=edge.tag)
    c = edge.c
    a_s = _angle(c, p_start)
    a_e = _angle(c, p_end)
    if edge.ccw:
        sweep = (a_e - a_s) % PI2
    else:
        sweep = -((a_s - a_e) % PI2)
    if abs(sweep) > PI2 - 1e-6:
        sweep = 0.0
    return Edge('A', c=c, r=edge.r, a0=a_s, a1=a_s + sweep, tag=edge.tag)


def corner_point(e, f, d):
    """Corner between the outward offsets (by d) of consecutive pieces e -> f."""
    V = f.p0
    if e.same_support(f):
        n = e.out_normal(1.0)
        return (V[0] + n[0] * d, V[1] + n[1] * d)
    X = None
    try:
        X = intersect_near(e.offset(d), f.offset(d), V)
    except ValueError:
        X = None
    if X is None or _dist(X, V) > max(12.0 * abs(d), 0.5):
        n = e.out_normal(1.0)
        m = f.out_normal(0.0)
        return (V[0] + 0.5 * (n[0] + m[0]) * d, V[1] + 0.5 * (n[1] + m[1]) * d)
    return X


# ------------------------------------------------- enclosure wall pieces
class Item(object):
    """One exposed boundary piece that gets an enclosure wall."""

    def __init__(self, info, edge):
        self.info = info
        self.edge = edge
        self.prev = None
        self.next = None
        self.curve = None
        self.err = None


def link_items(items):
    for it in items:
        best = None
        bd = LINK_TOL
        for o in items:
            if o is it:
                continue
            d = _dist(o.edge.p1, it.edge.p0)
            if d < bd:
                best = o
                bd = d
        it.prev = best
        best = None
        bd = LINK_TOL
        for o in items:
            if o is it:
                continue
            d = _dist(it.edge.p1, o.edge.p0)
            if d < bd:
                best = o
                bd = d
        it.next = best


def build_enclosure_curves(items, d_c):
    """Centre-line curve (CCW direction) of the enclosure wall of every item."""
    for it in items:
        e = it.edge
        try:
            if it.prev is not None:
                cs = corner_point(it.prev.edge, e, d_c)
            else:
                n = e.out_normal(0.0)
                cs = (e.p0[0] + n[0] * d_c, e.p0[1] + n[1] * d_c)
            if it.next is not None:
                ce = corner_point(e, it.next.edge, d_c)
            else:
                n = e.out_normal(1.0)
                ce = (e.p1[0] + n[0] * d_c, e.p1[1] + n[1] * d_c)
            crv = trim_prim(e.offset(d_c), cs, ce)
            if e.kind == 'L':
                d0 = _unit(_sub(e.p1, e.p0))
                if _dot(_sub(ce, cs), d0) < MIN_LEN:
                    it.err = "exposed piece is too short for the gap / wall thickness"
                    continue
            elif crv.length() < MIN_LEN:
                it.err = "exposed arc piece is too short"
                continue
            it.curve = crv
        except ValueError as ex:
            it.err = str(ex)


# -------------------------------------------------------------- cap ring
def selective_ring(subs, d):
    """Closed ring of the cap piece: exposed pieces pushed out by d, covered
    pieces kept where they are.  Corners between pieces on different supports
    are the intersection of the (offset) supports, so a mitre line stays a
    mitre line."""
    n = len(subs)
    offs = []
    for e, ex in subs:
        offs.append(e.offset(d) if ex else e)
    seq = []
    start_pt = [None] * n
    end_pt = [None] * n
    steps = [None] * n
    for i in range(n):
        j = (i + 1) % n
        ei, exi = subs[i]
        ej, exj = subs[j]
        V = ei.p1
        if (not exi) and (not exj):
            end_pt[i] = V
            start_pt[j] = V
        elif ei.same_support(ej):
            end_pt[i] = offs[i].p1
            start_pt[j] = offs[j].p0
            if _dist(end_pt[i], start_pt[j]) > 1e-6:
                steps[i] = Line(end_pt[i], start_pt[j])
        else:
            X = intersect_near(offs[i], offs[j], V)
            if X is None or _dist(X, V) > max(12.0 * abs(d), 0.5):
                X = (0.5 * (offs[i].p1[0] + offs[j].p0[0]), 0.5 * (offs[i].p1[1] + offs[j].p0[1]))
            end_pt[i] = X
            start_pt[j] = X
    for i in range(n):
        p = trim_prim(offs[i], start_pt[i], end_pt[i])
        if p.length() >= MIN_LEN:
            seq.append(p)
        if steps[i] is not None and steps[i].length() >= MIN_LEN:
            seq.append(steps[i])
    m = len(seq)
    if m < 3:
        return None
    ring = []
    for k in range(m):
        start = seq[0].p0 if k == 0 else ring[-1].p1
        end = seq[(k + 1) % m].p0 if k < m - 1 else ring[0].p0
        ring.append(trim_prim(seq[k], start, end))
    return ring


# --------------------------------------------------------------- profile
class Profile(object):
    """Upper outline of a vertical wall face in (s, z) coordinates
    (s = distance along the wall, z = elevation)."""

    def __init__(self, pts):
        clean = []
        for p in pts:
            if not clean or abs(p[0] - clean[-1][0]) > 1e-9 or abs(p[1] - clean[-1][1]) > 1e-9:
                clean.append((p[0], p[1]))
        if len(clean) > 1 and abs(clean[0][0] - clean[-1][0]) < 1e-9 and abs(clean[0][1] - clean[-1][1]) < 1e-9:
            clean.pop()
        self.pts = clean
        self.zmin = min(p[1] for p in clean)
        self.zmax = max(p[1] for p in clean)
        self.smin = min(p[0] for p in clean)
        self.smax = max(p[0] for p in clean)
        self.top = self._envelope()

    def _envelope(self):
        pts = self.pts
        n = len(pts)
        S = sorted(set([round(p[0], 6) for p in pts]))
        segs = []
        for i in range(len(S) - 1):
            s0, s1 = S[i], S[i + 1]
            if s1 - s0 < 1e-6:
                continue
            sm = 0.5 * (s0 + s1)
            best = None
            for k in range(n):
                a = pts[k]
                b = pts[(k + 1) % n]
                if abs(b[0] - a[0]) < 1e-9:
                    continue
                lo, hi = (a, b) if a[0] < b[0] else (b, a)
                if lo[0] <= s0 + 1e-5 and hi[0] >= s1 - 1e-5:
                    zm = lo[1] + (hi[1] - lo[1]) * (sm - lo[0]) / (hi[0] - lo[0])
                    if best is None or zm > best[0]:
                        best = (zm, lo, hi)
            if best is not None:
                lo, hi = best[1], best[2]
                k = (hi[1] - lo[1]) / (hi[0] - lo[0])
                segs.append((s0, lo[1] + k * (s0 - lo[0]), s1, lo[1] + k * (s1 - lo[0])))
        return merge_segments(segs)

    def eval_top(self, s, side='r'):
        segs = self.top
        if not segs:
            return self.zmax
        if s <= segs[0][0] + 1e-9:       # beyond the start: continue the first segment
            s0, z0, s1, z1 = segs[0]
            return z0 + (z1 - z0) * (s - s0) / (s1 - s0)
        if s >= segs[-1][2] - 1e-9:      # beyond the end: continue the last segment
            s0, z0, s1, z1 = segs[-1]
            return z0 + (z1 - z0) * (s - s0) / (s1 - s0)
        cand = []
        for (s0, z0, s1, z1) in segs:
            if s0 - 1e-9 <= s <= s1 + 1e-9:
                cand.append((s0, z0, s1, z1))
        if not cand:
            best = None
            for (s0, z0, s1, z1) in segs:
                dd = min(abs(s - s0), abs(s - s1))
                if best is None or dd < best[0]:
                    best = (dd, (s0, z0, s1, z1))
            cand = [best[1]]
        seg = cand[-1] if side == 'r' else cand[0]
        s0, z0, s1, z1 = seg
        return z0 + (z1 - z0) * (s - s0) / (s1 - s0)

    def top_points(self, a, b, dz=0.0):
        """Polyline (s, z + dz) of the upper outline between s = a and s = b,
        extended flat beyond the ends of the face."""
        if b - a < 1e-6:
            return None
        pts = [(a, self.eval_top(a, 'r') + dz)]
        for (s0, z0, s1, z1) in self.top:
            for (s, z) in ((s0, z0), (s1, z1)):
                if a + 1e-7 < s < b - 1e-7:
                    p = (s, z + dz)
                    if abs(p[0] - pts[-1][0]) > 1e-9 or abs(p[1] - pts[-1][1]) > 1e-9:
                        pts.append(p)
        pts.append((b, self.eval_top(b, 'l') + dz))
        return pts


def merge_segments(segs):
    out = []
    for (s0, z0, s1, z1) in segs:
        if s1 - s0 < 1e-6:
            continue
        if out:
            p = out[-1]
            slope_p = (p[3] - p[1]) / (p[2] - p[0])
            slope_c = (z1 - z0) / (s1 - s0)
            if abs(p[2] - s0) < 1e-5 and abs(p[3] - z0) < 1e-4 and abs(slope_p - slope_c) < 1e-5:
                out[-1] = (p[0], p[1], s1, z1)
                continue
        out.append((s0, z0, s1, z1))
    return out


def points_flat(pts, tol=1e-4):
    zs = [p[1] for p in pts]
    return (max(zs) - min(zs)) < tol


def cap_segments(prof, zmax):
    """Pieces of the top cap: list of dicts with s0, s1 (None = open end),
    z0, z1 and flat flag."""
    if prof is None or not prof.top:
        return [dict(s0=None, s1=None, z0=zmax, z1=zmax, flat=True)]
    segs = prof.top
    out = []
    for i, (s0, z0, s1, z1) in enumerate(segs):
        out.append(dict(s0=(None if i == 0 else s0), s1=(None if i == len(segs) - 1 else s1),
                        z0=z0, z1=z1, flat=abs(z1 - z0) < 1e-4, ss0=s0, ss1=s1))
    return out
# ------------------------------------------------ corner mitre override
def make_straight_edges(v):
    A, B, C, D = v['A'], v['B'], v['C'], v['D']
    return [Line(A, B, 'R'), Line(B, C, 'E1'), Line(C, D, 'L'), Line(D, A, 'E0')]


def _end_info(info, i):
    if i == 0:
        return info.p0, info.u
    p = (info.p0[0] + info.u[0] * info.L, info.p0[1] + info.u[1] * info.L)
    return p, (-info.u[0], -info.u[1])


def _apply_pair(A, ia, B, ib):
    pa, da = _end_info(A, ia)
    pb, db = _end_info(B, ib)
    if abs(_cross(da, db)) < 0.26:          # nearly collinear: keep the real cut
        return False
    den = _cross(A.u, B.u)
    combos = []
    for sa, ta in (('L', A.tL), ('R', A.tR)):
        for sb, tb in (('L', B.tL), ('R', B.tR)):
            p1 = (pa[0] + A.n[0] * ta, pa[1] + A.n[1] * ta)
            p2 = (pb[0] + B.n[0] * tb, pb[1] + B.n[1] * tb)
            t = _cross(_sub(p2, p1), B.u) / den
            X = (p1[0] + A.u[0] * t, p1[1] + A.u[1] * t)
            combos.append((sa, sb, X, _dot(_sub(X, pa), da), _dot(_sub(X, pb), db)))
    outer = [c for c in combos if c[3] < -1e-6 and c[4] < -1e-6]
    inner = [c for c in combos if c[3] > 1e-6 and c[4] > 1e-6]
    if len(outer) != 1 or len(inner) != 1:
        return False
    o, i = outer[0], inner[0]
    if o[0] == i[0] or o[1] == i[1]:
        return False
    for info, idx, side_o, side_i in ((A, ia, o[0], i[0]), (B, ib, o[1], i[1])):
        pt = {side_o: o[2], side_i: i[2]}
        if idx == 0:
            info.v['D'] = pt['L']
            info.v['A'] = pt['R']
        else:
            info.v['C'] = pt['L']
            info.v['B'] = pt['R']
    return True


def apply_corner_mitres(infos, tol=0.05):
    """Two straight walls whose location lines meet end-to-end at an angle:
    the end of both footprints is replaced by the mitre line (outer corner ->
    inner corner), whatever join type Revit uses.  The floors of the two walls
    then meet exactly on that diagonal."""
    straight = [i for i in infos if i.kind == 'line' and getattr(i, 'v', None)]
    pairs = []
    for ai in range(len(straight)):
        for bi in range(ai + 1, len(straight)):
            A, B = straight[ai], straight[bi]
            for ia in (0, 1):
                for ib in (0, 1):
                    if _dist(_end_info(A, ia)[0], _end_info(B, ib)[0]) <= tol:
                        pairs.append((A, ia, B, ib))
    cnt = {}
    for A, ia, B, ib in pairs:
        cnt[(A.id, ia)] = cnt.get((A.id, ia), 0) + 1
        cnt[(B.id, ib)] = cnt.get((B.id, ib), 0) + 1
    done = 0
    for A, ia, B, ib in pairs:
        if cnt[(A.id, ia)] != 1 or cnt[(B.id, ib)] != 1:
            continue
        if _apply_pair(A, ia, B, ib):
            done += 1
            if not hasattr(A, 'mitre'):
                A.mitre = {}
            if not hasattr(B, 'mitre'):
                B.mitre = {}
            A.mitre[ia] = (B, ib)
            B.mitre[ib] = (A, ia)
    for info in straight:
        info.edges = make_straight_edges(info.v)
    return done

# ------------------------------------------- corners with different heights
def _end_top(info, i):
    """Top elevation of the source wall at its end i (0 = start, 1 = end)."""
    if info.prof is None:
        return info.z1
    if i == 0:
        return info.prof.eval_top(0.0, 'r')
    return info.prof.eval_top(info.L, 'l')


def close_height_corners(infos, w, gap, extra=0.0, thk=0.0, tol=0.004):
    """Where two walls meet on a mitre joint and their tops differ, the enclosure
    walls of the LOWER wall are lengthened over the corner and their profile is
    raised there into a post as tall as the taller wall (the taller wall's
    enclosure ends inside the post).  The taller wall's cap gets a tab over the
    post (see square_cap_ring).  Returns the number of corners."""
    n = 0
    dz = extra - thk
    for A in infos:
        for ia, (B, ib) in list(getattr(A, 'mitre', {}).items()):
            zA, zB = _end_top(A, ia), _end_top(B, ib)
            if abs(zA - zB) <= tol or zA < zB:
                continue                     # act once per pair, from the taller wall
            pa = _end_info(A, ia)[0]
            a_out = (-A.u[0], -A.u[1]) if ia == 0 else (A.u[0], A.u[1])
            body_a = (-a_out[0], -a_out[1])
            body_b = (B.u[0], B.u[1]) if ib == 0 else (-B.u[0], -B.u[1])
            sinp = abs(_cross(body_a, body_b))
            if sinp < 0.05:
                continue
            cosp = _dot(body_a, body_b)
            m = min(5.0 * w, 0.5 * w * (1.0 + cosp) / sinp)
            hb = min(6.0 * w, 0.5 * w * (1.0 + abs(cosp)) / sinp)
            reach = {}
            for it in B.items:
                c = it.curve
                if c is None or c.kind != 'L' or it.edge.tag not in ('R', 'L'):
                    continue
                d = _unit(_sub(c.p1, c.p0))
                if it.next is not None and it.next.info is A:
                    end = 1
                    Cenc = c.p1
                    it.curve = Edge('L', c.p0, (c.p1[0] + d[0] * m, c.p1[1] + d[1] * m), tag=c.tag)
                elif it.prev is not None and it.prev.info is A:
                    end = 0
                    Cenc = c.p0
                    it.curve = Edge('L', (c.p0[0] - d[0] * m, c.p0[1] - d[1] * m), c.p1, tag=c.tag)
                else:
                    continue
                r = _dot(_sub(Cenc, pa), a_out) + m
                tg = 'R' if _dot(_sub(Cenc, pa), A.n) < 0.5 * (A.tL + A.tR) else 'L'   # side of A
                reach[tg] = max(reach.get(tg, -1e9), r)
                # elevation of the taller wall's enclosure over the post (s measured along A)
                if ia == 0:
                    s_a, s_b = -(r), -(r - w)
                else:
                    s_a, s_b = A.L + (r - w), A.L + r
                lo, hi = min(s_a, s_b), max(s_a, s_b)
                if A.prof is not None:
                    zs = [q[1] for q in A.prof.top_points(lo, hi, 0.0)]
                else:
                    zs = [A.z1]
                zp = min(max(zs) + dz, min(zs) + extra)
                it.post = {'end': end, 'len': min(m + hb, 0.9 * it.curve.length()), 'z': zp}
            if reach:
                if not hasattr(A, 'cap_ext'):
                    A.cap_ext = {}
                A.cap_ext[ia] = reach
                A.cap_gap = gap
                A.cap_prio = 1
                n += 1
    return n


def square_cap_ring(info):
    """Cap ring of the taller wall at a corner it closes: the mitre diagonal
    stays between the two wall bodies, but over the lengthened enclosure walls
    the cap takes a tab (triangle) beyond the diagonal.  The lower floor is
    trimmed by it, so the floors close without leaving a gap above the lower
    walls."""
    ext = getattr(info, 'cap_ext', None)
    if not ext or not info.ring:
        return 0
    gap = getattr(info, 'cap_gap', 0.0)
    cnt = 0
    for ia, reach in ext.items():
        tag = 'E0' if ia == 0 else 'E1'
        if any(e.tag == tag and ex for e, ex in info.subs):
            continue
        pa = _end_info(info, ia)[0]
        a_out = (-info.u[0], -info.u[1]) if ia == 0 else (info.u[0], info.u[1])
        tmid = 0.5 * (info.tL + info.tR)
        ring = info.ring
        for k in range(len(ring)):
            e = ring[k]
            if e.tag != tag or e.kind != 'L':
                continue
            P0, P1 = e.p0, e.p1
            proj = lambda p: _dot(_sub(p, pa), a_out)
            tt = lambda p: _dot(_sub(p, pa), info.n)

            def tab(P, O):
                """edges leading from P to the diagonal point M1 at the inner face of the wall"""
                tP, tO = tt(P), tt(O)
                if abs(tO - tP) < 1e-9:
                    return None
                side = 'R' if tP < tmid else 'L'
                if side not in reach:
                    return None
                t_in = (info.tR - gap) if side == 'R' else (info.tL + gap)
                f = (t_in - tP) / (tO - tP)
                if not (0.02 < f < 0.98):
                    return None
                M1 = (P[0] + (O[0] - P[0]) * f, P[1] + (O[1] - P[1]) * f)
                T = max(reach[side], proj(P))
                if abs(T - proj(M1)) < MIN_LEN and abs(T - proj(P)) < MIN_LEN:
                    return None
                P2 = (P[0] + a_out[0] * (T - proj(P)), P[1] + a_out[1] * (T - proj(P)))
                M2 = (M1[0] + a_out[0] * (T - proj(M1)), M1[1] + a_out[1] * (T - proj(M1)))
                return [P, P2, M2, M1]

            tA = tab(P0, P1)
            tB = tab(P1, P0)
            if tA is None and tB is None:
                break
            seq = []
            seq.extend(tA if tA is not None else [P0])
            if tB is not None:
                seq.extend(list(reversed(tB)))
            else:
                seq.append(P1)
            new = []
            for a, b in zip(seq[:-1], seq[1:]):
                if _dist(a, b) >= MIN_LEN:
                    new.append(Line(a, b, tag))
            if new:
                info.ring = ring[:k] + new + ring[k + 1:]
                cnt += 1
            break
    return cnt


def raise_post(top, Lc, post):
    """top: [(u, z)] upper outline along the wall (u = 0..Lc, steps allowed).
    Raises it to post['z'] over the first / last post['len'] of the wall."""
    def f(u):
        for i in range(len(top) - 1):
            u0, z0 = top[i]
            u1, z1 = top[i + 1]
            if u0 - 1e-9 <= u <= u1 + 1e-9:
                if u1 - u0 < 1e-9:
                    return max(z0, z1)
                return z0 + (z1 - z0) * (u - u0) / (u1 - u0)
        return top[-1][1] if u > top[-1][0] else top[0][1]
    ln = min(post['len'], Lc)
    zp = post['z']
    if post['end'] == 1:
        u0, u1 = Lc - ln, Lc
    else:
        u0, u1 = 0.0, ln
    out = []
    for (u, z) in top:
        if u < u0 - 1e-9:
            out.append((u, z))
    if u0 > 1e-9:
        out.append((u0, f(u0)))
        out.append((u0, max(zp, f(u0))))
    else:
        out.append((u0, max(zp, f(u0))))
    if u1 < Lc - 1e-9:
        out.append((u1, max(zp, f(u1))))
        out.append((u1, f(u1)))
    else:
        out.append((u1, max(zp, f(u1))))
    for (u, z) in top:
        if u > u1 + 1e-9:
            out.append((u, z))
    return out


# ======================================================================
# GEOM-END
# ======================================================================


# ------------------------------------------------------------------ helpers
class WallFilter(UI.Selection.ISelectionFilter):
    def AllowElement(self, e):
        return isinstance(e, DB.Wall)

    def AllowReference(self, ref, pt):
        return False


def eid(e):
    if hasattr(e, "Id"):
        i = e.Id
    else:
        i = e
    try:
        return int(i.Value)
    except AttributeError:
        return int(i.IntegerValue)


def type_name(t):
    try:
        if hasattr(t, "Name") and t.Name:
            return t.Name
    except Exception:
        pass
    p = t.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
    if p and p.AsString():
        return p.AsString()
    return str(eid(t))


def wall_label(w):
    return u"{} [{}]".format(type_name(w.WallType), eid(w))


def floor_type_thickness(ft):
    try:
        cs = ft.GetCompoundStructure()
        if cs:
            return cs.GetWidth()
    except Exception:
        pass
    p = ft.get_Parameter(DB.BuiltInParameter.FLOOR_ATTR_DEFAULT_THICKNESS_PARAM)
    return p.AsDouble() if p else (200.0 * MM)


def level_for(src, bottom_z):
    lvl = doc.GetElement(src.LevelId) if hasattr(src, "LevelId") and src.LevelId else None
    if lvl is not None:
        return lvl
    levels = sorted(list(DB.FilteredElementCollector(doc).OfClass(DB.Level)),
                    key=lambda l: l.Elevation)
    if not levels:
        raise Exception("No levels found in document")
    best = levels[0]
    for l in levels:
        if l.Elevation <= bottom_z + 1e-6:
            best = l
    return best


# ------------------------------------------------- reading wall geometry
def xy(p):
    return (p.X, p.Y)


def get_solids(elem):
    opts = DB.Options()
    opts.ComputeReferences = False
    opts.IncludeNonVisibleObjects = False
    ge = elem.get_Geometry(opts)
    out = []
    if ge is None:
        return out

    def walk(g):
        for o in g:
            if isinstance(o, DB.Solid):
                if o.Faces.Size > 0 and o.Volume > 1e-9:
                    out.append(o)
            elif isinstance(o, DB.GeometryInstance):
                walk(o.GetInstanceGeometry())
    walk(ge)
    return out


def loop_xyz(loop):
    pts = []
    for c in loop:
        tp = list(c.Tessellate())
        for p in tp[:-1]:
            pts.append(p)
    return pts


def face_outer_xyz(face):
    """Points of the outer boundary loop of a face."""
    best = None
    best_ext = -1.0
    for lp in face.GetEdgesAsCurveLoops():
        pts = loop_xyz(lp)
        if len(pts) < 3:
            continue
        ext = ((max(p.X for p in pts) - min(p.X for p in pts)) +
               (max(p.Y for p in pts) - min(p.Y for p in pts)) +
               (max(p.Z for p in pts) - min(p.Z for p in pts)))
        if ext > best_ext:
            best = pts
            best_ext = ext
    return best


class WallInfo(object):
    pass


def _extract_straight(info, curve, planar):
    p0 = xy(curve.GetEndPoint(0))
    p1 = xy(curve.GetEndPoint(1))
    u = _unit(_sub(p1, p0))
    n = (-u[1], u[0])
    left = []
    right = []
    for f in planar:
        nm = (f.FaceNormal.X, f.FaceNormal.Y)
        if abs(_dot(nm, u)) > 0.02:
            continue
        t = _dot(_sub(xy(f.Origin), p0), n)
        if _dot(nm, n) > 0:
            left.append((t, f))
        else:
            right.append((t, f))
    if not left or not right:
        raise Exception("cannot find both side faces")
    tL = max(t for t, f in left)
    tR = min(t for t, f in right)
    gl = [f for t, f in left if t > tL - 1e-4]
    gr = [f for t, f in right if t < tR + 1e-4]

    def extents(group):
        smin, smax, zmin, zmax = 1e18, -1e18, 1e18, -1e18
        best_sz, best_span = None, -1.0
        for f in group:
            pts = face_outer_xyz(f)
            if not pts:
                continue
            sz = [(_dot(_sub(xy(p), p0), u), p.Z) for p in pts]
            ss = [q[0] for q in sz]
            zz = [q[1] for q in sz]
            smin = min(smin, min(ss))
            smax = max(smax, max(ss))
            zmin = min(zmin, min(zz))
            zmax = max(zmax, max(zz))
            if max(ss) - min(ss) > best_span:
                best_span = max(ss) - min(ss)
                best_sz = sz
        if best_sz is None:
            raise Exception("side face without boundary")
        return smin, smax, zmin, zmax, best_sz

    sL0, sL1, zl0, zl1, szL = extents(gl)
    sR0, sR1, zr0, zr1, szR = extents(gr)
    if sL1 - sL0 < 1e-3 or sR1 - sR0 < 1e-3 or tL - tR < 1e-3:
        raise Exception("degenerate wall faces")

    def P(s, t):
        return (p0[0] + u[0] * s + n[0] * t, p0[1] + u[1] * s + n[1] * t)

    info.kind = 'line'
    info.v = {'A': P(sR0, tR), 'B': P(sR1, tR), 'C': P(sL1, tL), 'D': P(sL0, tL)}
    info.edges = make_straight_edges(info.v)
    info.L = _dist(p0, p1)
    info.tL = tL
    info.tR = tR
    info.p0 = p0
    info.u = u
    info.n = n
    info.z0 = min(zl0, zr0)
    info.z1 = max(zl1, zr1)
    info.prof = Profile(szL if (sL1 - sL0) >= (sR1 - sR0) else szR)


def _extract_curved(info, curve, cyl):
    c = xy(curve.Center)
    R = curve.Radius
    mid = curve.Evaluate(0.5, True)
    a_mid = _angle(c, xy(mid))
    faces = []
    z0, z1 = 1e18, -1e18
    for f in cyl:
        pts = []
        for lp in f.GetEdgesAsCurveLoops():
            pts.extend(loop_xyz(lp))
        if len(pts) < 3:
            continue
        rs = [_dist(c, xy(p)) for p in pts]
        rf = sum(rs) / len(rs)
        if abs(rf - R) > 5.0:
            continue
        angs = []
        for p in pts:
            th = _angle(c, xy(p))
            d = (th - a_mid + math.pi) % PI2 - math.pi
            angs.append(a_mid + d)
        faces.append((rf, min(angs), max(angs)))
        z0 = min(z0, min(p.Z for p in pts))
        z1 = max(z1, max(p.Z for p in pts))
    if len(faces) < 2:
        raise Exception("cannot find both side faces of the curved wall")
    r_out = max(f[0] for f in faces)
    r_in = min(f[0] for f in faces)
    if r_out - r_in < 1e-3:
        raise Exception("degenerate curved wall faces")
    go = [f for f in faces if f[0] > r_out - 1e-4]
    gi = [f for f in faces if f[0] < r_in + 1e-4]
    lo_o, hi_o = min(f[1] for f in go), max(f[2] for f in go)
    lo_i, hi_i = min(f[1] for f in gi), max(f[2] for f in gi)
    if hi_o - lo_o < 1e-4 or hi_i - lo_i < 1e-4 or hi_o - lo_o > PI2 - 0.05:
        raise Exception("unsupported curved wall sweep")
    info.kind = 'arc'
    info.edges = [Arc(c, r_out, lo_o, hi_o, 'O'),
                  Line(_polar(c, r_out, hi_o), _polar(c, r_in, hi_i), 'E1'),
                  Arc(c, r_in, hi_i, lo_i, 'I'),
                  Line(_polar(c, r_in, lo_i), _polar(c, r_out, lo_o), 'E0')]
    info.p0 = c
    info.z0 = z0
    info.z1 = z1
    info.prof = None


def build_wall_info(w):
    info = WallInfo()
    info.wall = w
    info.id = eid(w)
    info.name = wall_label(w)
    curve = w.Location.Curve
    solids = get_solids(w)
    if not solids:
        raise Exception("wall has no solid geometry")
    planar = []
    cyl = []
    for s in solids:
        for f in s.Faces:
            if isinstance(f, DB.PlanarFace):
                if abs(f.FaceNormal.Z) < 1e-6:
                    planar.append(f)
            elif isinstance(f, DB.CylindricalFace):
                try:
                    if abs(f.Axis.Z) > 0.999:
                        cyl.append(f)
                except Exception:
                    pass
    if isinstance(curve, DB.Line):
        _extract_straight(info, curve, planar)
    elif isinstance(curve, DB.Arc):
        _extract_curved(info, curve, cyl)
    else:
        raise Exception("unsupported wall curve")
    info.level = level_for(w, info.z0)
    return info


def nominal_edges(w):
    """Fallback plan outline from the location curve and the wall width."""
    curve = w.Location.Curve
    half = w.Width * 0.5
    if isinstance(curve, DB.Line):
        p0 = xy(curve.GetEndPoint(0))
        p1 = xy(curve.GetEndPoint(1))
        u = _unit(_sub(p1, p0))
        n = (-u[1], u[0])
        L = _dist(p0, p1)

        def P(s, t):
            return (p0[0] + u[0] * s + n[0] * t, p0[1] + u[1] * s + n[1] * t)
        A, B, C, D = P(0, -half), P(L, -half), P(L, half), P(0, half)
        return [Line(A, B), Line(B, C), Line(C, D), Line(D, A)]
    c = xy(curve.Center)
    R = curve.Radius
    sweep = curve.Length / R
    a0 = _angle(c, xy(curve.GetEndPoint(0)))
    lo = a0 if curve.Normal.Z > 0 else a0 - sweep
    hi = lo + sweep
    return [Arc(c, R + half, lo, hi), Line(_polar(c, R + half, hi), _polar(c, R - half, hi)),
            Arc(c, R - half, hi, lo), Line(_polar(c, R - half, lo), _polar(c, R + half, lo))]


def neighbor_poly(w):
    try:
        edges = build_wall_info(w).edges
    except Exception:
        edges = nominal_edges(w)
    return Poly(tessellate_edges(edges), w)


def joined_walls(w):
    out = {}
    try:
        lc = w.Location
        for i in (0, 1):
            try:
                arr = lc.get_ElementsAtJoin(i)
                if arr:
                    for e in arr:
                        if isinstance(e, DB.Wall) and eid(e) != eid(w):
                            out[eid(e)] = e
            except Exception:
                pass
    except Exception:
        pass
    try:
        for jid in DB.JoinGeometryUtils.GetJoinedElements(doc, w):
            e = doc.GetElement(jid)
            if isinstance(e, DB.Wall) and eid(e) != eid(w):
                out[eid(e)] = e
    except Exception:
        pass
    return list(out.values())


def nearby_walls(walls, exclude_ids, margin=1.0):
    boxes = []
    for w in walls:
        bb = w.get_BoundingBox(None)
        if bb is not None:
            boxes.append(bb)
    if not boxes:
        return []
    x0 = min(b.Min.X for b in boxes) - margin
    y0 = min(b.Min.Y for b in boxes) - margin
    x1 = max(b.Max.X for b in boxes) + margin
    y1 = max(b.Max.Y for b in boxes) + margin
    out = []
    for w in DB.FilteredElementCollector(doc).OfClass(DB.Wall):
        if eid(w) in exclude_ids:
            continue
        bb = w.get_BoundingBox(None)
        if bb is None:
            continue
        if bb.Max.X < x0 or bb.Min.X > x1 or bb.Max.Y < y0 or bb.Min.Y > y1:
            continue
        out.append(w)
    return out


# ------------------------------------------------ plan layout (pure part)
def compute_layout(infos, neighbor_polys, gap, w, overhang):
    d_c = gap + w * 0.5            # centre line of the enclosure wall from the source face
    D = gap + w + overhang         # outer edge of the cap from the source face
    polys = {}
    for info in infos:
        polys[info.id] = Poly(tessellate_edges(info.edges), info)
    items_all = []
    for info in infos:
        others = [polys[o.id] for o in infos if o is not info] + list(neighbor_polys)
        info.subs = split_polygon(info.edges, others)
        info.items = []
        for e, ex in info.subs:
            if ex:
                it = Item(info, e)
                info.items.append(it)
                items_all.append(it)
    link_items(items_all)
    build_enclosure_curves(items_all, d_c)
    for info in infos:
        info.ring = None
        info.ring_err = None
        try:
            info.ring = selective_ring(info.subs, D)
        except Exception as ex:
            info.ring_err = str(ex)
    return items_all


# ------------------------------------------------ Revit curve / solid utils
def edge_to_curve(e, z):
    p0 = DB.XYZ(e.p0[0], e.p0[1], z)
    p1 = DB.XYZ(e.p1[0], e.p1[1], z)
    if e.kind == 'L':
        return DB.Line.CreateBound(p0, p1)
    m = e.pt(0.5)
    return DB.Arc.Create(p0, p1, DB.XYZ(m[0], m[1], z))


def loop_from_edges(edges, z=0.0):
    lp = DB.CurveLoop()
    for e in edges:
        lp.Append(edge_to_curve(e, z))
    try:
        if not lp.IsCounterclockwise(DB.XYZ.BasisZ):
            lp.Flip()
    except Exception:
        pass
    return lp


def shift_loop(loop, dz):
    tr = DB.Transform.CreateTranslation(DB.XYZ(0, 0, dz))
    nl = DB.CurveLoop()
    for c in loop:
        nl.Append(c.CreateTransformed(tr))
    return nl


def prism(loops, h=1.0):
    ll = List[DB.CurveLoop]()
    for lp in loops:
        ll.Add(lp)
    return DB.GeometryCreationUtilities.CreateExtrusionGeometry(ll, DB.XYZ.BasisZ, h)


def bool_op(a, b, kind):
    return DB.BooleanOperationsUtils.ExecuteBooleanOperation(a, b, kind)


def bottom_groups(solid):
    """Bottom faces of a prism -> list of groups of CurveLoops (outer + holes)."""
    groups = []
    if solid is None:
        return groups
    for f in solid.Faces:
        if isinstance(f, DB.PlanarFace) and f.FaceNormal.Z < -0.99 and f.Area > 1e-4:
            groups.append(list(f.GetEdgesAsCurveLoops()))
    return groups


def ring_bbox(edges):
    pts = tessellate_edges(edges)
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


def bbox_overlap(a, b):
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def prepare_caps(infos, log):
    """Cap footprint of every wall as groups of CurveLoops (plan, z = 0).
    Where two caps overlap (e.g. a T junction) the later one is trimmed with a
    solid difference so floors never overlap."""
    prior = []
    for info in sorted(infos, key=lambda i: -getattr(i, 'cap_prio', 0)):
        info.cap_groups = []
        if not info.ring:
            continue
        loop = loop_from_edges(info.ring, 0.0)
        bb = ring_bbox(info.ring)
        try:
            sol = prism([loop])
        except Exception as ex:
            log(u"WARN  {}: cannot build cap solid ({}), overlaps are not resolved".format(info.name, ex))
            info.cap_groups = [[loop]]
            continue
        cur = sol
        changed = False
        for (obb, osol) in prior:
            if not bbox_overlap(bb, obb):
                continue
            try:
                inter = bool_op(cur, osol, DB.BooleanOperationsType.Intersect)
                if inter is not None and inter.Volume > 1e-5:
                    cur = bool_op(cur, osol, DB.BooleanOperationsType.Difference)
                    changed = True
                    if cur is None or cur.Volume < 1e-6:
                        cur = None
                        break
            except Exception as ex:
                log(u"WARN  {}: overlap test failed ({})".format(info.name, ex))
        if cur is None:
            info.cap_groups = []
        elif not changed:
            info.cap_groups = [[loop]]
        else:
            info.cap_groups = bottom_groups(cur)
        prior.append((bb, sol))


def band_loop(info, s0, s1):
    big = 1000.0
    lo = -big if s0 is None else s0
    hi = big if s1 is None else s1

    def P(s, t):
        return DB.XYZ(info.p0[0] + info.u[0] * s + info.n[0] * t,
                      info.p0[1] + info.u[1] * s + info.n[1] * t, 0.0)
    lp = DB.CurveLoop()
    pts = [P(lo, -big), P(hi, -big), P(hi, big), P(lo, big)]
    for i in range(4):
        lp.Append(DB.Line.CreateBound(pts[i], pts[(i + 1) % 4]))
    return lp


def cap_pieces(info, log):
    """[(group, segment)] : footprint groups sliced by the top profile."""
    segs = cap_segments(info.prof, info.z1)
    out = []
    for group in info.cap_groups:
        if len(segs) == 1:
            out.append((group, segs[0]))
            continue
        for seg in segs:
            try:
                res = bool_op(prism(group), prism([band_loop(info, seg['s0'], seg['s1'])]),
                              DB.BooleanOperationsType.Intersect)
                for g2 in bottom_groups(res):
                    out.append((g2, seg))
            except Exception as ex:
                log(u"WARN  {}: cannot slice the floor by the profile ({})".format(info.name, ex))
    return out


# --------------------------------------------------------- creating things
def fit_floor_top(fl, target):
    try:
        doc.Regenerate()
        bb = fl.get_BoundingBox(None)
        if bb is None:
            return
        delta = target - bb.Max.Z
        if abs(delta) > 1e-5:
            p = fl.get_Parameter(DB.BuiltInParameter.FLOOR_HEIGHTABOVELEVEL_PARAM)
            if p and not p.IsReadOnly:
                p.Set(p.AsDouble() + delta)
    except Exception:
        pass


def join_end_walls(end_walls, floors, log):
    """Join each end wall to the floors above it and let the floor cut the wall."""
    for w in end_walls:
        try:
            wb = w.get_BoundingBox(None)
        except Exception:
            wb = None
        if wb is None:
            continue
        for fl in floors:
            try:
                fb = fl.get_BoundingBox(None)
                if fb is None or fb.Max.X < wb.Min.X or wb.Max.X < fb.Min.X \
                        or fb.Max.Y < wb.Min.Y or wb.Max.Y < fb.Min.Y \
                        or fb.Max.Z < wb.Min.Z - 1e-4 or wb.Max.Z < fb.Min.Z - 1e-4:
                    continue
                if not DB.JoinGeometryUtils.AreElementsJoined(doc, w, fl):
                    DB.JoinGeometryUtils.JoinGeometry(doc, w, fl)
                if DB.JoinGeometryUtils.IsCuttingElementInJoin(doc, w, fl):
                    DB.JoinGeometryUtils.SwitchJoinOrder(doc, w, fl)
            except Exception as ex:
                log_msg(u"join end wall/floor failed: {}".format(ex))


def create_floor_piece(group, ft, info, seg, extra, log):
    level = info.level
    lvl_z = level.Elevation
    sloped = not seg['flat']
    if sloped:
        top_z = max(seg['z0'], seg['z1']) + extra
    else:
        top_z = seg['z0'] + extra
    fl = None
    if hasattr(DB.Floor, "Create"):  # Revit 2022+
        loops = List[DB.CurveLoop]()
        for lp in group:
            loops.Add(shift_loop(lp, lvl_z))
        if sloped:
            try:
                s_lo, s_hi = seg['ss0'], seg['ss1']
                if seg['z0'] > seg['z1']:
                    s_lo, s_hi = s_hi, s_lo
                A = DB.XYZ(info.p0[0] + info.u[0] * s_lo, info.p0[1] + info.u[1] * s_lo, lvl_z)
                B = DB.XYZ(info.p0[0] + info.u[0] * s_hi, info.p0[1] + info.u[1] * s_hi, lvl_z)
                slope = abs(seg['z1'] - seg['z0']) / abs(seg['ss1'] - seg['ss0'])
                fl = DB.Floor.Create(doc, loops, ft.Id, level.Id, False, DB.Line.CreateBound(A, B), slope)
            except Exception as ex:
                log(u"WARN  {}: sloped floor failed ({}), a flat floor at the high point is used".format(info.name, ex))
                fl = None
        if fl is None:
            fl = DB.Floor.Create(doc, loops, ft.Id, level.Id)
    else:  # Revit 2021 and older: flat floors only
        ca = DB.CurveArray()
        for c in shift_loop(group[0], lvl_z):
            ca.Append(c)
        fl = doc.Create.NewFloor(ca, ft, level, False)
    p = fl.get_Parameter(DB.BuiltInParameter.FLOOR_HEIGHTABOVELEVEL_PARAM)
    if p and not p.IsReadOnly:
        p.Set(top_z - lvl_z)
    fit_floor_top(fl, top_z)
    return fl


def item_heights(it, info, base_off, extra, thk, wt_w=0.0):
    """Elevation data of one enclosure wall: ('flat', zbot, ztop) or
    ('profile', zbot, top polyline [(s, z)], sa, sb)."""
    dz = extra - thk
    zbot = info.z0 + base_off
    e = it.curve
    if info.kind != 'line' or info.prof is None:
        return ('flat', zbot, info.z1 + dz)
    sa = _dot(_sub(e.p0, info.p0), info.u)
    sb = _dot(_sub(e.p1, info.p0), info.u)
    tag = it.edge.tag
    if tag in ('L', 'R'):
        a, b = min(sa, sb), max(sa, sb)
        pts = info.prof.top_points(a, b, dz) if b - a > 1e-6 else None
        if pts is None:
            return ('flat', zbot, info.z1 + dz)
        if points_flat(pts):
            return ('flat', zbot, max(p[1] for p in pts))
        return ('profile', zbot, pts, sa, sb)
    s = 0.5 * (sa + sb)
    hw = 0.5 * wt_w
    z_a = info.prof.eval_top(s - hw, 'r' if tag == 'E0' else 'l')
    z_b = info.prof.eval_top(s + hw, 'r' if tag == 'E0' else 'l')
    hi, lo = max(z_a, z_b), min(z_a, z_b)
    # floor underside at its highest point over the wall thickness, but never above the
    # floor top at its lowest point (so the wall never pokes through the floor)
    ztop = min(hi + dz, lo + extra)
    return ('flat', zbot, ztop)


def create_enclosure_wall(it, info, wt, structural, base_off, extra, thk):
    crv = it.curve
    level = info.level
    lvl_z = level.Elevation
    hd = item_heights(it, info, base_off, extra, thk, wt.Width)
    zbot = hd[1]
    nrm = crv.out_normal(0.5)
    post = getattr(it, 'post', None)
    if post is not None and hd[0] == 'flat' and post['z'] <= hd[2] + 1e-3:
        post = None
    if post is not None and hd[0] == 'profile' and post['z'] <= max(p[1] for p in hd[2]) + 1e-3:
        post = None
    if hd[0] == 'flat' and post is None:
        ztop = hd[2]
        if ztop - zbot < 1e-3:
            raise Exception("enclosure height <= 0 (floor thickness / base offset too large)")
        nw = DB.Wall.Create(doc, edge_to_curve(crv.reversed(), lvl_z), wt.Id, level.Id,
                            ztop - zbot, zbot - lvl_z, False, structural)
    else:
        Lc = crv.length()
        if hd[0] == 'flat':
            top = [(0.0, hd[2]), (Lc, hd[2])]
        else:
            pts, sc, sd = hd[2], hd[3], hd[4]
            top = [((s_ - sc) / (sd - sc) * Lc, z_) for (s_, z_) in pts]
            if top[0][0] > top[-1][0]:
                top.reverse()
        if post is not None:
            top = raise_post(top, Lc, post)
        if min(p[1] for p in top) - zbot < 1e-3:
            raise Exception("enclosure height <= 0 (floor thickness / base offset too large)")

        def P3(u, z):
            t = u / Lc
            return DB.XYZ(crv.p0[0] + (crv.p1[0] - crv.p0[0]) * t,
                          crv.p0[1] + (crv.p1[1] - crv.p0[1]) * t, z)
        poly3 = [P3(0.0, zbot), P3(Lc, zbot)] + [P3(u_, z_) for (u_, z_) in reversed(top)]
        curves = List[DB.Curve]()
        n = len(poly3)
        for i in range(n):
            p, q = poly3[i], poly3[(i + 1) % n]
            if p.DistanceTo(q) > 1e-4:
                curves.Add(DB.Line.CreateBound(p, q))
        nw = DB.Wall.Create(doc, curves, wt.Id, level.Id, structural)
        try:  # make sure the profile sits exactly on the computed centre line
            doc.Regenerate()
            bb = nw.get_BoundingBox(None)
            cx, cy = 0.5 * (bb.Min.X + bb.Max.X), 0.5 * (bb.Min.Y + bb.Max.Y)
            ex_, ey_ = 0.5 * (crv.p0[0] + crv.p1[0]), 0.5 * (crv.p0[1] + crv.p1[1])
            if math.hypot(ex_ - cx, ey_ - cy) > 1e-4:
                DB.ElementTransformUtils.MoveElement(doc, nw.Id, DB.XYZ(ex_ - cx, ey_ - cy, 0))
        except Exception:
            pass
    try:
        p = nw.get_Parameter(DB.BuiltInParameter.WALL_KEY_REF_PARAM)
        if p and not p.IsReadOnly and p.AsInteger() != 0:
            p.Set(0)  # Wall Centerline
    except Exception:
        pass
    try:  # exterior face must look away from the source wall
        o = nw.Orientation
        if o.X * nrm[0] + o.Y * nrm[1] < 0:
            nw.Flip()
    except Exception:
        pass
    return nw


# ------------------------------------------------------------------- window
class ActionHandler(UI.IExternalEventHandler):
    """Runs one queued callable inside a valid Revit API context."""

    def __init__(self):
        self.action = None

    def Execute(self, uiapp):
        act = self.action
        self.action = None
        if act is not None:
            act()

    def GetName(self):
        return "T2A Enclosure Builder"


class EnclosureWindow(forms.WPFWindow):
    def __init__(self):
        forms.WPFWindow.__init__(self, XAML, literal_string=True)
        self.walls = []
        self.busy = False
        self.handler = ActionHandler()
        self.ext_event = UI.ExternalEvent.Create(self.handler)
        self.Closed += self._on_closed
        self._load_types()
        self._update_summary()
        self._load_preselection()

    # ---- UI helpers
    def log(self, msg):
        self.tb_log.AppendText(u"\n" + msg)
        self.tb_log.ScrollToEnd()

    def _on_closed(self, sender, args):
        try:
            self.ext_event.Dispose()
        except Exception:
            pass

    def _queue(self, fn, label):
        """Run fn later inside a valid Revit API context (ExternalEvent)."""
        def run():
            if self.busy:
                return
            self.busy = True
            try:
                fn()
            except Exception as ex:
                log_msg(u"Error in {}: {}\n{}".format(label, ex, traceback.format_exc()))
                self.log(u"ERROR ({}): {}".format(label, ex))
            finally:
                self.busy = False
        self.handler.action = run
        try:
            self.ext_event.Raise()
        except Exception as ex:
            log_msg(u"ExternalEvent.Raise failed: {}\n{}".format(ex, traceback.format_exc()))
            self.log(u"ERROR: cannot raise Revit event: {}".format(ex))

    def _load_types(self):
        self.wall_types = {}
        for t in DB.FilteredElementCollector(doc).OfClass(DB.WallType):
            if getattr(t, "Kind", None) == DB.WallKind.Basic:
                fam = getattr(t, "FamilyName", u"Basic Wall")
                self.wall_types[u"{} : {}".format(fam, type_name(t))] = t

        self.floor_types = {}
        for t in DB.FilteredElementCollector(doc).OfClass(DB.FloorType):
            if not getattr(t, "IsFoundationSlab", False):
                fam = getattr(t, "FamilyName", u"Floor")
                self.floor_types[u"{} : {}".format(fam, type_name(t))] = t

        for cb, d in ((self.cb_walltype, self.wall_types),
                      (self.cb_floortype, self.floor_types)):
            prev = cb.SelectedItem
            cb.Items.Clear()
            for k in sorted(d.keys()):
                cb.Items.Add(k)
            if prev in d:
                cb.SelectedItem = prev
            elif cb.Items.Count > 0:
                cb.SelectedIndex = 0

    def _update_summary(self):
        n = len(self.walls)
        self.lbl_count.Text = str(n)
        if n == 0:
            self.lbl_walls.Text = u"None"
            if BRUSH_GRAY:
                self.lbl_walls.Foreground = BRUSH_GRAY
        else:
            arcs = len([w for w in self.walls if isinstance(w.Location.Curve, DB.Arc)])
            txt = u", ".join(wall_label(w) for w in self.walls[:3])
            if n > 3:
                txt += u" ... (+{})".format(n - 3)
            self.lbl_walls.Text = u"{}   |   {} straight, {} curved".format(txt, n - arcs, arcs)
            if BRUSH_DARK:
                self.lbl_walls.Foreground = BRUSH_DARK
        self.btn_create.IsEnabled = n > 0

    def _valid_walls(self, elems):
        out = []
        for w in elems:
            if isinstance(w, DB.Wall) and isinstance(w.Location, DB.LocationCurve) \
                    and isinstance(w.Location.Curve, (DB.Line, DB.Arc)):
                out.append(w)
        return out

    def _set_walls(self, walls):
        seen, uniq = set(), []
        for w in walls:
            if eid(w) not in seen:
                seen.add(eid(w))
                uniq.append(w)
        self.walls = uniq
        self._update_summary()

    def _load_preselection(self):
        """If walls are already selected in Revit when the tool starts, use them."""
        try:
            pre = [doc.GetElement(i) for i in uidoc.Selection.GetElementIds()]
            walls = self._valid_walls(pre)
            if walls:
                self._set_walls(walls)
                self.rb_current.IsChecked = True
                self.log(u"Loaded {} wall(s) already selected in Revit.".format(len(self.walls)))
        except Exception as ex:
            log_msg(u"Preselection error: {}\n{}".format(ex, traceback.format_exc()))

    def _num(self, tb, name):
        try:
            return float(tb.Text.replace(",", "."))
        except ValueError:
            raise ValueError(u"Invalid number for '{}': {}".format(name, tb.Text))

    # ---- actions that touch the Revit API (always run via ExternalEvent)
    def _select(self, mode):
        elems = []
        if mode == "current":
            elems = [doc.GetElement(i) for i in uidoc.Selection.GetElementIds()]
        elif mode == "view":
            elems = list(DB.FilteredElementCollector(doc, doc.ActiveView.Id).OfClass(DB.Wall))
        else:
            self.Hide()
            try:
                if mode == "window":
                    try:
                        elems = list(uidoc.Selection.PickElementsByRectangle(
                            WallFilter(), "Window-select walls, then click Finish"))
                    except OperationCanceledException:
                        elems = []
                else:
                    while True:
                        try:
                            r = uidoc.Selection.PickObject(
                                UI.Selection.ObjectType.Element, WallFilter(),
                                "Pick a wall (Esc = finish)")
                        except OperationCanceledException:
                            break
                        elems.append(doc.GetElement(r.ElementId))
            finally:
                self.Show()
                self.Activate()

        walls = self._valid_walls(elems)
        skipped = len([e for e in elems if isinstance(e, DB.Wall)]) - len(walls)
        self._set_walls(walls)
        self.log(u"Selected {} wall(s).".format(len(self.walls)) +
                 (u" Skipped {} unsupported wall(s).".format(skipped) if skipped else u""))

    def _refresh(self):
        self._set_walls([w for w in self.walls if w.IsValidObject])
        self._load_types()
        self.log(u"Refreshed types and selection.")

    def _create(self, gap, base_off, extra, overhang, wt, ft, make_floor, structural, anytouch):
        w = wt.Width
        thk = floor_type_thickness(ft) if make_floor else 0.0

        # 1. read the real geometry of the selected walls
        infos = []
        for src in self.walls:
            if not src.IsValidObject:
                continue
            try:
                infos.append(build_wall_info(src))
            except Exception as ex:
                self.log(u"FAIL  {} : cannot read geometry ({})".format(wall_label(src), ex))
        if not infos:
            self.log(u"Nothing to do.")
            return
        n_mit = apply_corner_mitres(infos)
        if n_mit:
            self.log(u"Corner joints: {} corner(s) split on the mitre line.".format(n_mit))

        # 2. walls that count as 'contact' besides the selected ones
        sel_ids = set(i.id for i in infos)
        nb = {}
        for info in infos:
            for jw in joined_walls(info.wall):
                if eid(jw) not in sel_ids:
                    nb[eid(jw)] = jw
        if anytouch:
            for jw in nearby_walls([i.wall for i in infos], sel_ids):
                nb[eid(jw)] = jw
        nb_polys = [neighbor_poly(jw) for jw in nb.values()]

        # 3. exposed faces, enclosure corners, cap footprints
        compute_layout(infos, nb_polys, gap, w, overhang)
        n_hc = close_height_corners(infos, w, gap, extra, thk)
        if n_hc:
            self.log(u"Height steps: {} corner(s) closed: lower enclosure walls raised into a post at the corner.".format(n_hc))
            for info in infos:
                square_cap_ring(info)
        if make_floor:
            prepare_caps(infos, self.log)
            for info in infos:
                info.cap_list = cap_pieces(info, self.log) if info.cap_groups else []
        else:
            for info in infos:
                info.cap_list = []

        # 4. create
        n_w = n_f = 0
        with revit.TransactionGroup("Enclosure Builder"):
            with revit.Transaction("Create enclosure walls + floors"):
                for info in infos:
                    sub = DB.SubTransaction(doc)
                    sub.Start()
                    mw = mf = 0
                    try:
                        covered = len([1 for e, ex in info.subs if not ex])
                        end_walls, floors = [], []
                        for it in info.items:
                            if it.curve is None:
                                self.log(u"WARN  {} : skipped a piece ({})".format(info.name, it.err))
                                continue
                            try:
                                nw_ = create_enclosure_wall(it, info, wt, structural, base_off, extra, thk)
                                if it.edge.tag in ('E0', 'E1') and info.prof is not None:
                                    end_walls.append(nw_)
                                mw += 1
                            except Exception as ex:
                                self.log(u"WARN  {} : wall piece failed ({})".format(info.name, ex))
                        if make_floor:
                            if info.ring is None:
                                self.log(u"WARN  {} : no floor ({})".format(info.name, info.ring_err or "invalid outline"))
                            for group, seg in info.cap_list:
                                try:
                                    floors.append(create_floor_piece(group, ft, info, seg, extra, self.log))
                                    mf += 1
                                except Exception as ex:
                                    self.log(u"WARN  {} : floor piece failed ({})".format(info.name, ex))
                        if end_walls and floors:
                            doc.Regenerate()
                            join_end_walls(end_walls, floors, self.log)
                        if mw + mf == 0:
                            sub.RollBack()
                            self.log(u"FAIL  {} : nothing created".format(info.name))
                        else:
                            sub.Commit()
                            n_w += mw
                            n_f += mf
                            kind = "arc" if info.kind == 'arc' else "line"
                            self.log(u"OK    {} ({}) : {} wall(s), {} floor(s), {} joined piece(s) skipped".format(
                                info.name, kind, mw, mf, covered))
                    except Exception as ex:
                        sub.RollBack()
                        log_msg(u"Error creating {}: {}\n{}".format(info.name, ex, traceback.format_exc()))
                        self.log(u"FAIL  {} : {}".format(info.name, ex))

        self.log(u"Done. Created {} wall(s) and {} floor(s).".format(n_w, n_f))

    # ---- button events (UI only; Revit work is queued)
    def on_select(self, sender, args):
        if self.rb_current.IsChecked:
            mode = "current"
        elif self.rb_view.IsChecked:
            mode = "view"
        elif self.rb_window.IsChecked:
            mode = "window"
        else:
            mode = "click"
        self._queue(lambda: self._select(mode), "Select walls")

    def on_refresh(self, sender, args):
        self._queue(self._refresh, "Refresh")

    def on_close(self, sender, args):
        self.Close()

    def on_create(self, sender, args):
        try:
            gap = self._num(self.tb_gap, "Gap") * MM
            base_off = self._num(self.tb_baseoff, "Base Offset") * MM
            extra = self._num(self.tb_extra, "Extra height") * MM
            overhang = self._num(self.tb_overhang, "Overhang") * MM
        except ValueError as ex:
            forms.alert(str(ex), title="Enclosure Builder")
            return
        if gap < 0 or extra < 0 or overhang < 0:
            forms.alert("Gap, extra height and overhang must be >= 0.", title="Enclosure Builder")
            return

        wt = self.wall_types.get(self.cb_walltype.SelectedItem)
        if wt is None:
            forms.alert("Choose a Wall Type.", title="Enclosure Builder")
            return
        make_floor = bool(self.chk_floor.IsChecked)
        ft = self.floor_types.get(self.cb_floortype.SelectedItem)
        if make_floor and ft is None:
            forms.alert("Choose a Floor Type.", title="Enclosure Builder")
            return
        structural = bool(self.chk_struct.IsChecked)
        anytouch = bool(self.chk_anytouch.IsChecked)

        self._queue(lambda: self._create(gap, base_off, extra, overhang, wt, ft,
                                         make_floor, structural, anytouch), "Create enclosure")


_WINDOW = None  # keep a reference so the modeless window (and its handler) stay alive


def main():
    global _WINDOW
    if not doc or not uidoc:
        forms.alert(u"No active document found in Revit.", title="Enclosure Builder")
        return
    try:
        _WINDOW = EnclosureWindow()
        try:  # keep the window above Revit's main window
            WindowInteropHelper(_WINDOW).Owner = Process.GetCurrentProcess().MainWindowHandle
        except Exception:
            pass
        _WINDOW.Show()
    except Exception as ex:
        err = u"Enclosure Builder Error: {}\n\nTraceback:\n{}".format(ex, traceback.format_exc())
        log_msg(err)
        forms.alert(u"An error occurred in Enclosure Builder:\n{}\n\nLog saved to: {}".format(ex, LOG_PATH),
                    title="Enclosure Builder")


if __name__ == "__main__":
    main()
