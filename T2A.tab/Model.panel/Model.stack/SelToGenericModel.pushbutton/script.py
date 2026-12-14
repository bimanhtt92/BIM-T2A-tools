# -*- coding: utf-8 -*-
"""Selection -> VOID Generic Model family.

Opens a form first. Use "Select Elements" (4 selection modes) to fill the
list, tick the elements you want, then press "Create VOID family".

The tool reads the solid geometry of the ticked elements, rebuilds it as
forms inside a NEW Generic Model family, switches every form to VOID, ticks
"Cut with Voids When Loaded", saves the .rfa, loads it into the project and
(optionally) places an instance on top of the original elements.

Family origin = bottom-centre of the bounding box of the ticked elements.
Elements of linked Revit models can be picked as well (selection mode
"Linked model: click one by one" or "Linked model: window-select multiple");
their geometry is moved into host coordinates. Window-select on linked models
(v1.5): drag a box in the active view; every element of every loaded link shown
in that view is tested - left-to-right = fully inside, right-to-left = crossing.

Update: when a family is created and loaded, its source elements (host or
linked) are stored in the project. Select an instance of that family in Revit
(or just press "Update family" and pick one) and the family is rebuilt from
the CURRENT geometry of its source elements and reloaded - same name, same
origin, so the placed instances update in place.

Void below (v1.4): optionally adds an extra VOID block under every ticked
element. Its top is the element's own underside (every downward-facing face)
and its bottom is a horizontal plane = lowest point of the element minus a
depth (default 1000 mm). Side walls are the vertical projection of the
underside, so the block is "the element's shadow pushed straight down".
"""
__title__ = 'CreatFamilyVoid\nByElements'

import os
import re
import tempfile

import clr
clr.AddReference('PresentationFramework')
clr.AddReference('PresentationCore')
clr.AddReference('WindowsBase')

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Structure import StructuralType
from Autodesk.Revit.DB.ExtensibleStorage import (DataStorage, Schema, SchemaBuilder,
                                                 Entity, AccessLevel)
from Autodesk.Revit.Exceptions import OperationCanceledException
from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter, PickBoxStyle
import System
from System.Collections.Generic import List, IList
from System.Windows import (GridLength, GridUnitType, Thickness,
                            VerticalAlignment, HorizontalAlignment,
                            TextTrimming, Visibility)
from System.Windows.Controls import Grid, ColumnDefinition, TextBlock, CheckBox, Border
from System.Windows.Media import BrushConverter
from pyrevit import revit, forms

doc = revit.doc
uidoc = revit.uidoc
app = doc.Application

TITLE = 'Selection to Generic Model'
MIN_VOLUME = 1e-6  # cubic feet - ignore slivers smaller than this

MODE_ONE, MODE_WINDOW, MODE_CURRENT, MODE_VIEW, MODE_LINK, MODE_LINKWIN = 0, 1, 2, 3, 4, 5

_bc = BrushConverter()


def brush(hexcolor):
    return _bc.ConvertFromString(hexcolor)


# ----------------------------------------------------------------------------
# XAML  (colours taken from the "Room Builder" look: steel blue + light grey)
# ----------------------------------------------------------------------------
XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Selection to Generic Model" Width="860" Height="800"
        MinWidth="660" MinHeight="640"
        WindowStartupLocation="CenterScreen"
        Background="#EEF2F7" FontFamily="Segoe UI" FontSize="12">
  <Window.Resources>
    <Style x:Key="Btn" TargetType="Button">
      <Setter Property="Background" Value="#4A7BA0"/>
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="FontSize" Value="13"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Padding" Value="14,6"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    CornerRadius="3" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#3B6585"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Background" Value="#A9BDD0"/>
                <Setter Property="Foreground" Value="#E8EEF4"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="GhostBtn" TargetType="Button" BasedOn="{StaticResource Btn}">
      <Setter Property="Background" Value="#DCE6EF"/>
      <Setter Property="Foreground" Value="#3B6585"/>
      <Setter Property="FontSize" Value="12"/>
      <Setter Property="Padding" Value="10,4"/>
    </Style>
    <Style x:Key="Caption" TargetType="TextBlock">
      <Setter Property="FontSize" Value="10"/>
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="Foreground" Value="#1F2D3A"/>
      <Setter Property="Margin" Value="0,0,0,6"/>
    </Style>
    <Style x:Key="Label" TargetType="TextBlock">
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#1F2D3A"/>
      <Setter Property="Margin" Value="0,10,0,4"/>
    </Style>
    <Style TargetType="TabItem">
      <Setter Property="Padding" Value="18,5"/>
      <Setter Property="FontSize" Value="13"/>
    </Style>
  </Window.Resources>

  <Grid>
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <TextBlock Grid.Row="0" Text="Selection to Generic Model" FontSize="22" FontWeight="SemiBold"
               Foreground="#A9C1D9" Margin="14,10,14,8"/>

    <Border Grid.Row="1" Background="#4A7BA0" Padding="14,8">
      <TextBlock Text="Selection to Generic Model v1.5.0  -  Void Family Builder"
                 Foreground="White" FontWeight="Bold" FontSize="12"/>
    </Border>

    <Grid Grid.Row="2" Margin="14,12,14,0">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="180"/>
        <ColumnDefinition Width="10"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>
      <Border Grid.Column="0" Background="White" BorderBrush="#D5DDE6" BorderThickness="1" Padding="12,8">
        <StackPanel>
          <TextBlock Text="SELECTED ELEMENTS" FontSize="9" Foreground="#6B7C8D"/>
          <TextBlock x:Name="lblSelected" Text="0" FontSize="22" FontWeight="Bold" Foreground="#1F2D3A"/>
        </StackPanel>
      </Border>
      <Border Grid.Column="2" Background="White" BorderBrush="#D5DDE6" BorderThickness="1" Padding="12,8">
        <StackPanel>
          <TextBlock Text="TICKED FOR THE FAMILY" FontSize="9" Foreground="#6B7C8D"/>
          <TextBlock x:Name="lblTicked" Text="None" FontSize="16" FontWeight="Bold" Foreground="#8FA6BB"
                     TextTrimming="CharacterEllipsis"/>
          <TextBlock x:Name="lblCats" Text="" FontSize="11" Foreground="#6B7C8D" Margin="0,2,0,0"
                     TextTrimming="CharacterEllipsis"/>
        </StackPanel>
      </Border>
    </Grid>

    <Grid Grid.Row="3" Margin="14,12,14,0">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="200"/>
        <ColumnDefinition Width="10"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <Border Grid.Column="0" Background="White" BorderBrush="#D5DDE6" BorderThickness="1" Padding="12">
        <ScrollViewer VerticalScrollBarVisibility="Auto">
          <StackPanel>
            <TextBlock Text="SELECT ELEMENTS" Style="{StaticResource Caption}" Margin="0,6,0,8"/>
            <Button x:Name="btnSelect" Content="Select Elements" Height="36"
                    Style="{StaticResource Btn}" Click="on_select"/>

            <TextBlock Text="SELECTION MODE" Style="{StaticResource Caption}" Margin="0,18,0,8"/>
            <RadioButton x:Name="rbOne" GroupName="mode" Margin="0,3">
              <TextBlock TextWrapping="Wrap" Text="Click one by one (Esc = finish)"/>
            </RadioButton>
            <RadioButton x:Name="rbWindow" GroupName="mode" Margin="0,3">
              <TextBlock TextWrapping="Wrap" Text="Window-select multiple"/>
            </RadioButton>
            <RadioButton x:Name="rbCurrent" GroupName="mode" Margin="0,3">
              <TextBlock TextWrapping="Wrap" Text="Already selected in Revit"/>
            </RadioButton>
            <RadioButton x:Name="rbView" GroupName="mode" Margin="0,3">
              <TextBlock TextWrapping="Wrap" Text="All elements in active view"/>
            </RadioButton>
            <RadioButton x:Name="rbLink" GroupName="mode" Margin="0,3">
              <TextBlock TextWrapping="Wrap" Text="Linked model: click one by one (Esc = finish)"/>
            </RadioButton>
            <RadioButton x:Name="rbLinkWin" GroupName="mode" Margin="0,3">
              <TextBlock TextWrapping="Wrap"
                         Text="Linked model: window-select multiple (drag left-to-right = fully inside, right-to-left = crossing)"/>
            </RadioButton>

            <TextBlock Text="TICKING" Style="{StaticResource Caption}" Margin="0,18,0,8"/>
            <Button x:Name="btnAll" Content="Tick all" Style="{StaticResource GhostBtn}" Margin="0,0,0,6" Click="on_tick_all"/>
            <Button x:Name="btnNone" Content="Untick all" Style="{StaticResource GhostBtn}" Margin="0,0,0,6" Click="on_untick_all"/>
            <Button x:Name="btnClear" Content="Clear list" Style="{StaticResource GhostBtn}" Click="on_clear"/>
          </StackPanel>
        </ScrollViewer>
      </Border>

      <TabControl x:Name="tabs" Grid.Column="2" Background="White" BorderBrush="#D5DDE6">
        <TabItem Header="Elements">
          <Grid Margin="10">
            <Grid.RowDefinitions>
              <RowDefinition Height="Auto"/>
              <RowDefinition Height="Auto"/>
              <RowDefinition Height="*"/>
            </Grid.RowDefinitions>
            <TextBlock Grid.Row="0" Text="Tick the elements to convert" FontSize="14" FontWeight="Bold"
                       Foreground="#4A7BA0" Margin="0,0,0,8"/>
            <Border Grid.Row="1" Background="#DCE6EF" Padding="0,5" Margin="0,0,17,0">
              <Grid>
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="34"/>
                  <ColumnDefinition Width="100"/>
                  <ColumnDefinition Width="*"/>
                  <ColumnDefinition Width="110"/>
                  <ColumnDefinition Width="70"/>
                  <ColumnDefinition Width="50"/>
                </Grid.ColumnDefinitions>
                <TextBlock Grid.Column="1" Text="Category" FontWeight="SemiBold" Foreground="#3B6585" Margin="4,0"/>
                <TextBlock Grid.Column="2" Text="Family : Type" FontWeight="SemiBold" Foreground="#3B6585" Margin="4,0"/>
                <TextBlock Grid.Column="3" Text="Source" FontWeight="SemiBold" Foreground="#3B6585" Margin="4,0"/>
                <TextBlock Grid.Column="4" Text="Id" FontWeight="SemiBold" Foreground="#3B6585" Margin="4,0"/>
                <TextBlock Grid.Column="5" Text="Solids" FontWeight="SemiBold" Foreground="#3B6585" Margin="4,0"/>
              </Grid>
            </Border>
            <Grid Grid.Row="2">
              <ScrollViewer VerticalScrollBarVisibility="Visible" Background="White">
                <StackPanel x:Name="rowsPanel"/>
              </ScrollViewer>
              <TextBlock x:Name="txtEmpty" TextWrapping="Wrap" TextAlignment="Center"
                         HorizontalAlignment="Center" VerticalAlignment="Center" Foreground="#8FA6BB"
                         Text="No elements yet.&#10;Pick a selection mode on the left and press Select Elements."/>
            </Grid>
          </Grid>
        </TabItem>

        <TabItem Header="Output">
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel Margin="14,10,14,14">
              <TextBlock Text="Create a VOID family from the ticked elements" FontSize="14"
                         FontWeight="Bold" Foreground="#4A7BA0"/>

              <TextBlock Text="Family name" Style="{StaticResource Label}"/>
              <TextBox x:Name="txtName" Height="28" VerticalContentAlignment="Center"
                       BorderBrush="#C5D2DF" TextChanged="on_name"/>

              <TextBlock Text="Save folder (.rfa file)" Style="{StaticResource Label}"/>
              <Grid>
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="*"/>
                  <ColumnDefinition Width="8"/>
                  <ColumnDefinition Width="90"/>
                </Grid.ColumnDefinitions>
                <TextBox x:Name="txtFolder" Grid.Column="0" Height="28" VerticalContentAlignment="Center"
                         BorderBrush="#C5D2DF"/>
                <Button x:Name="btnBrowse" Grid.Column="2" Content="Browse..." Height="28"
                        Style="{StaticResource GhostBtn}" Click="on_browse"/>
              </Grid>

              <TextBlock Text="Family settings" Style="{StaticResource Label}" Margin="0,18,0,6"/>
              <CheckBox x:Name="chkVoid" Content="Make all forms VOID" Margin="0,4"/>
              <CheckBox x:Name="chkCut" Content="Tick  &quot;Cut with Voids When Loaded&quot;" Margin="0,4"/>

              <TextBlock Text="Void below the elements" Style="{StaticResource Label}" Margin="0,18,0,6"/>
              <CheckBox x:Name="chkUnder" Margin="0,4">
                <TextBlock TextWrapping="Wrap"
                           Text="Add a VOID block under each element (from its underside straight down to a horizontal bottom)"/>
              </CheckBox>
              <StackPanel Orientation="Horizontal" Margin="22,6,0,0">
                <TextBlock Text="Depth below the lowest point (mm):" VerticalAlignment="Center" Margin="0,0,8,0"/>
                <TextBox x:Name="txtDepth" Width="90" Height="26" VerticalContentAlignment="Center"
                         BorderBrush="#C5D2DF"/>
              </StackPanel>
              <CheckBox x:Name="chkCommon" Margin="22,6,0,0">
                <TextBlock TextWrapping="Wrap"
                           Text="One common bottom for all ticked elements (lowest point of all of them)"/>
              </CheckBox>

              <TextBlock Text="After creating" Style="{StaticResource Label}" Margin="0,18,0,6"/>
              <CheckBox x:Name="chkLoad" Content="Load the family into this project" Margin="0,4"/>
              <CheckBox x:Name="chkPlace" Content="Place an instance at the original location" Margin="0,4"/>

              <TextBlock TextWrapping="Wrap" Foreground="#6B7C8D" FontSize="11" Margin="0,16,0,0"
                         Text="The family origin is the bottom-centre of the bounding box of the ticked elements. If the name already exists in the project, a number is added automatically."/>
            </StackPanel>
          </ScrollViewer>
        </TabItem>
      </TabControl>
    </Grid>

    <TextBox x:Name="txtStatus" Grid.Row="4" Margin="14,12,14,0" Height="86" IsReadOnly="True"
             FontFamily="Consolas" FontSize="12" TextWrapping="Wrap"
             VerticalScrollBarVisibility="Auto" Background="White" BorderBrush="#D5DDE6" Padding="6"/>

    <StackPanel Grid.Row="5" Orientation="Horizontal" HorizontalAlignment="Right" Margin="14,10,14,10">
      <Button x:Name="btnRefresh" Content="Refresh" Width="100" Style="{StaticResource Btn}"
              Margin="0,0,10,0" Click="on_refresh"/>
      <Button x:Name="btnUpdate" Content="Update family" Width="130" Style="{StaticResource Btn}"
              Margin="0,0,10,0" Click="on_update"
              ToolTip="Select a family made by this tool in Revit, then press this button to rebuild it from its source elements."/>
      <Button x:Name="btnCreate" Content="Create VOID family" Width="170" Style="{StaticResource Btn}"
              Margin="0,0,10,0" Click="on_create"/>
      <Button x:Name="btnClose" Content="Close" Width="100" Style="{StaticResource Btn}" Click="on_close"/>
    </StackPanel>

    <Border Grid.Row="6" Background="#4A7BA0" Height="28">
      <TextBlock Text="(c) 2026 Tran The Anh - All Rights Reserved" Foreground="White"
                 HorizontalAlignment="Center" VerticalAlignment="Center" FontSize="11"/>
    </Border>
  </Grid>
</Window>
"""


# ----------------------------------------------------------------------------
# State kept between window openings
# ----------------------------------------------------------------------------
def default_folder():
    try:
        if doc.PathName and os.path.isdir(os.path.dirname(doc.PathName)):
            return os.path.dirname(doc.PathName)
    except Exception:
        pass
    return os.path.join(os.path.expanduser('~'), 'Documents')


class State(object):
    def __init__(self):
        self.ids = []          # item keys (order of adding)
        self.items = {}        # key -> Item
        self.checked = {}      # key -> bool
        self.mode = MODE_ONE
        self.name = u'GM_Void'
        self.folder = default_folder()
        self.void = True
        self.cut = True
        self.load = True
        self.place = True
        self.under = False
        self.depth = u'1000'     # mm, kept as text (validated on Create)
        self.common = False
        self.tab = 0
        self.status = u'Pick a selection mode, press Select Elements, tick the elements, then press Create VOID family. To refresh a family made earlier: select it in Revit, then press Update family.'


def make_key(link_id, eid):
    """Unique list key: plain id for host elements, 'L<link>:<id>' for linked ones."""
    if link_id is None:
        return eid.ToString()
    return u'L' + link_id.ToString() + u':' + eid.ToString()


class Item(object):
    """One row of the list: a host element or an element of a linked model."""

    def __init__(self, key, eid, link_id, cat, tname, n, src):
        self.key = key
        self.eid = eid            # ElementId (in the host doc, or in the link doc)
        self.link_id = link_id    # ElementId of the RevitLinkInstance; None = host
        self.cat = cat
        self.tname = tname
        self.n = n                # number of solids
        self.src = src            # u'Host' or the title of the linked model


def link_transform(link):
    """Transform from the linked model's coordinates to the host's."""
    try:
        return link.GetTotalTransform()
    except Exception:
        return link.GetTransform()


def link_title(link):
    try:
        ldoc = link.GetLinkDocument()
        if ldoc is not None and ldoc.Title:
            return ldoc.Title
    except Exception:
        pass
    return el_name(link)


def linked_element(link, lid):
    """Element `lid` inside the document of the RevitLinkInstance `link`."""
    if not isinstance(link, DB.RevitLinkInstance):
        return None
    ldoc = link.GetLinkDocument()
    if ldoc is None:          # the link is unloaded
        return None
    return ldoc.GetElement(lid)


def resolve(item):
    """(element, transform-to-host) of a list item; (None, None) if it is gone."""
    if item.link_id is None:
        return doc.GetElement(item.eid), None
    link = doc.GetElement(item.link_id)
    e = linked_element(link, item.eid)
    if e is None:
        return None, None
    return e, link_transform(link)


# ----------------------------------------------------------------------------
# Geometry helpers
# ----------------------------------------------------------------------------
def el_name(e):
    try:
        return DB.Element.Name.GetValue(e)
    except Exception:
        try:
            return e.Name
        except Exception:
            return u''


def describe(e):
    cat = e.Category.Name if e.Category is not None else u'(no category)'
    t = None
    try:
        t = e.Document.GetElement(e.GetTypeId())
    except Exception:
        pass
    if t is None:
        return cat, u''
    fam = u''
    try:
        fam = t.FamilyName
    except Exception:
        pass
    nm = el_name(t)
    if fam:
        return cat, fam + u' : ' + nm
    return cat, nm


def walk_geometry(geom, out):
    """Collect every valid solid (already in project coordinates)."""
    if geom is None:
        return
    for obj in geom:
        if isinstance(obj, DB.Solid):
            if obj.Faces.Size > 0 and obj.Volume > MIN_VOLUME:
                out.append(obj)
        elif isinstance(obj, DB.GeometryInstance):
            walk_geometry(obj.GetInstanceGeometry(), out)
        elif isinstance(obj, DB.GeometryElement):
            walk_geometry(obj, out)


def collect_solids(e, xf=None):
    """Solids of an element. `xf` is the link transform: the solids of a linked
    element are moved into host-model coordinates."""
    if isinstance(e, DB.RevitLinkInstance):
        return []
    opt = DB.Options()
    opt.DetailLevel = DB.ViewDetailLevel.Fine
    opt.ComputeReferences = False
    opt.IncludeNonVisibleObjects = False
    found = []
    try:
        walk_geometry(e.get_Geometry(opt), found)
    except Exception:
        found = []
    if xf is not None and not xf.IsIdentity:
        moved = []
        for sol in found:
            try:
                moved.append(DB.SolidUtils.CreateTransformed(sol, xf))
            except Exception:
                pass
        found = moved
    return found


def solid_points(solid):
    pts = []
    try:
        bb = solid.GetBoundingBox()
        tf = bb.Transform
        for x in (bb.Min.X, bb.Max.X):
            for y in (bb.Min.Y, bb.Max.Y):
                for z in (bb.Min.Z, bb.Max.Z):
                    pts.append(tf.OfPoint(DB.XYZ(x, y, z)))
    except Exception:
        pts = []
        for edge in solid.Edges:
            pts.extend(list(edge.Tessellate()))
    return pts


def compute_origin(solids):
    """Bottom-centre of the combined bounding box."""
    mn = [1e30, 1e30, 1e30]
    mx = [-1e30, -1e30, -1e30]
    for s in solids:
        for p in solid_points(s):
            for i, v in enumerate((p.X, p.Y, p.Z)):
                if v < mn[i]:
                    mn[i] = v
                if v > mx[i]:
                    mx[i] = v
    return DB.XYZ((mn[0] + mx[0]) / 2.0, (mn[1] + mx[1]) / 2.0, mn[2])


def rebuild_solid_tessellated(solid):
    """Fallback: rebuild a solid from triangulated faces."""
    try:
        builder = DB.TessellatedShapeBuilder()
        builder.OpenConnectedFaceSet(True)
        for face in solid.Faces:
            mesh = face.Triangulate()
            if mesh is None:
                continue
            for i in range(mesh.NumTriangles):
                tri = mesh.get_Triangle(i)
                pts = List[DB.XYZ]()
                pts.Add(tri.get_Vertex(0))
                pts.Add(tri.get_Vertex(1))
                pts.Add(tri.get_Vertex(2))
                builder.AddFace(DB.TessellatedFace(pts, DB.ElementId.InvalidElementId))
        builder.CloseConnectedFaceSet()
        builder.Target = DB.TessellatedShapeBuilderTarget.Solid
        builder.Fallback = DB.TessellatedShapeBuilderFallback.Abort
        builder.Build()
        result = builder.GetBuildResult()
        for obj in result.GetGeometricalObjects():
            if isinstance(obj, DB.Solid):
                return obj
    except Exception:
        pass
    return None


# ----------------------------------------------------------------------------
# Void below the elements
# ----------------------------------------------------------------------------
MM_TO_FT = 1.0 / 304.8
DOWN_NZ = -0.02      # a face counts as "underside" if its outward normal Z < this
KEY_TOL = 1e-6       # ft, for matching mesh vertices


def _pkey(p):
    return (round(p.X / KEY_TOL), round(p.Y / KEY_TOL), round(p.Z / KEY_TOL))


def _drop(p, zb):
    return DB.XYZ(p.X, p.Y, zb)


def build_shell(polys):
    """One closed solid from a list of planar polygons (lists of XYZ)."""
    try:
        b = DB.TessellatedShapeBuilder()
        b.OpenConnectedFaceSet(True)
        for poly in polys:
            pts = List[DB.XYZ]()
            for p in poly:
                pts.Add(p)
            b.AddFace(DB.TessellatedFace(pts, DB.ElementId.InvalidElementId))
        b.CloseConnectedFaceSet()
        b.Target = DB.TessellatedShapeBuilderTarget.Solid
        b.Fallback = DB.TessellatedShapeBuilderFallback.Abort
        b.Build()
        for obj in b.GetBuildResult().GetGeometricalObjects():
            if isinstance(obj, DB.Solid) and obj.Volume > MIN_VOLUME:
                return obj
    except Exception:
        pass
    return None


def solid_min_z(solids):
    z = 1e30
    for s in solids:
        for p in solid_points(s):
            if p.Z < z:
                z = p.Z
    return z


def _outward_normal(face, p):
    try:
        r = face.Project(p)
        if r is None:
            return None
        return face.ComputeNormal(r.UVPoint)
    except Exception:
        return None


def face_facing_triangles(face, up):
    """Triangles of the part of a face that faces UP (up=True) or DOWN
    (up=False), re-ordered so that each one is counter-clockwise seen from
    above (normal pointing up)."""
    out = []

    def facing(nz):
        return nz > -DOWN_NZ if up else nz < DOWN_NZ

    planar_n = None
    if isinstance(face, DB.PlanarFace):
        try:
            planar_n = face.FaceNormal
        except Exception:
            planar_n = None
        if planar_n is not None and not facing(planar_n.Z):
            return out
    try:
        mesh = face.Triangulate()
    except Exception:
        return out
    if mesh is None:
        return out
    for i in range(mesh.NumTriangles):
        tri = mesh.get_Triangle(i)
        a, b, c = tri.get_Vertex(0), tri.get_Vertex(1), tri.get_Vertex(2)
        n = b.Subtract(a).CrossProduct(c.Subtract(a))
        if abs(n.Z) < 1e-9:          # vertical / degenerate triangle
            continue
        if planar_n is None:
            centre = a.Add(b).Add(c).Divide(3.0)
            on = _outward_normal(face, centre)
            if on is None or not facing(on.Z):
                continue
        if n.Z < 0:
            b, c = c, b
        out.append((a, b, c))
    return out


def prism_under(tris, zb):
    """Closed solid between the (up-oriented) triangles and the plane z = zb:
    top = the triangles, bottom = their projection, sides = vertical walls
    along the boundary edges of the triangle patch."""
    polys = []
    edges = {}
    for a, b, c in tris:
        polys.append([a, b, c])                                  # top  (normal up)
        polys.append([_drop(c, zb), _drop(b, zb), _drop(a, zb)])  # bottom (normal down)
        for p, q in ((a, b), (b, c), (c, a)):
            kp, kq = _pkey(p), _pkey(q)
            und = (kp, kq) if kp < kq else (kq, kp)
            if und in edges:
                edges[und] = None                                 # shared edge -> interior
            else:
                edges[und] = (p, q)
    for e in edges.values():
        if e is None:
            continue
        p, q = e
        if DB.XYZ(q.X - p.X, q.Y - p.Y, 0).GetLength() < 1e-6:
            continue
        polys.append([p, _drop(p, zb), _drop(q, zb), q])         # side (outward)
    return build_shell(polys)


def _n_lumps(solid):
    try:
        return len(list(DB.SolidUtils.SplitVolumes(solid)))
    except Exception:
        return 1


TOUCH_TOL = 1e-4    # ft, bounding-box gap still treated as "touching"


def _bbox(solid):
    mn = [1e30, 1e30, 1e30]
    mx = [-1e30, -1e30, -1e30]
    for p in solid_points(solid):
        for i, v in enumerate((p.X, p.Y, p.Z)):
            if v < mn[i]:
                mn[i] = v
            if v > mx[i]:
                mx[i] = v
    return mn + mx


def _boxes_touch(a, b):
    for i in range(3):
        if a[i] > b[i + 3] + TOUCH_TOL or b[i] > a[i + 3] + TOUCH_TOL:
            return False
    return True


def _try_union(a, b):
    """Union of two solids, or None if they do not touch (result would be
    2 separate lumps) or Revit fails (both argument orders are tried)."""
    for x, y in ((a, b), (b, a)):
        try:
            u = DB.BooleanOperationsUtils.ExecuteBooleanOperation(
                x, y, DB.BooleanOperationsType.Union)
        except Exception:
            continue
        if u is None or u.Volume <= MIN_VOLUME:
            continue
        if _n_lumps(u) != 1:
            return None              # they really do not touch
        return u
    return None


def union_touching(solids):
    """Merge every group of touching/overlapping solids into ONE solid
    (transitively: A touches B, B touches C -> A+B+C).
    Returns a list of (merged solid, [original parts]) - the parts are kept
    so a merged solid Revit refuses as a form can still be built piece by piece."""
    items = [[s, _bbox(s), [s]] for s in solids if s is not None]
    changed = True
    while changed:
        changed = False
        i = 0
        while i < len(items):
            j = i + 1
            while j < len(items):
                if _boxes_touch(items[i][1], items[j][1]):
                    u = _try_union(items[i][0], items[j][0])
                    if u is not None:
                        items[i] = [u, _bbox(u), items[i][2] + items[j][2]]
                        items.pop(j)
                        changed = True
                        continue
                j += 1
            i += 1
    return [(it[0], it[2]) for it in items]


def prisms_to(solids, zb, up):
    """One prism per face of `solids`, from the face straight down to z = zb.
    up=True : upward faces  -> union = element + all the space under it.
    up=False: downward faces -> union = only the space under the element."""
    pieces = []
    failed = 0
    for s in solids:
        for face in s.Faces:
            tris = face_facing_triangles(face, up)
            if not tris:
                continue
            sol = prism_under(tris, zb)
            if sol is not None:
                pieces.append(sol)
                continue
            for t in tris:                     # fallback: one prism per triangle
                p = prism_under([t], zb)
                if p is None:
                    failed += 1
                else:
                    pieces.append(p)
    return pieces, failed


def _lumps(solid):
    try:
        return [v for v in DB.SolidUtils.SplitVolumes(solid) if v.Volume > MIN_VOLUME]
    except Exception:
        return [solid] if solid.Volume > MIN_VOLUME else []


def subtract_element(pieces, solids):
    """(element + space under it) minus the element = only the space under it.
    Returns a list of solids, or None if Revit's boolean fails."""
    result = []
    for whole, _parts in union_touching(pieces):
        cur = whole
        for s in solids:
            try:
                cur = DB.BooleanOperationsUtils.ExecuteBooleanOperation(
                    cur, s, DB.BooleanOperationsType.Difference)
            except Exception:
                return None
            if cur is None or cur.Volume <= MIN_VOLUME:
                cur = None
                break
        if cur is not None:
            result.extend(_lumps(cur))
    return result


def build_under(groups, depth_ft, common, with_element):
    """groups = one list of solids per source element.
    with_element=True : the element forms are voids too -> each element and
                        the space under it become ONE block (built from the
                        element's upward faces: robust for stairs, steps...).
    with_element=False: only the space under the elements (element forms stay).
    Touching blocks (also of different elements) are merged.
    Returns ([(merged solid, parts)], triangles failed, pieces built)."""
    groups = [g for g in groups if g]
    if not groups:
        return [], 0, 0
    zb_all = None
    if common:
        zb_all = min(solid_min_z(g) for g in groups) - depth_ft
    pieces_all = []
    failed = 0
    n_pieces = 0
    for g in groups:
        zb = zb_all if common else solid_min_z(g) - depth_ft
        pieces, f = prisms_to(g, zb, True)
        failed += f
        n_pieces += len(pieces)
        if with_element:
            pieces_all.extend(pieces)
            continue
        below = subtract_element(pieces, g) if pieces else None
        if below is None:                      # fallback: prisms under downward faces
            below, f2 = prisms_to(g, zb, False)
            failed += f2
        pieces_all.extend(below)
    return union_touching(pieces_all), failed, n_pieces


def parse_depth(text):
    """Depth text in mm -> feet, or None if invalid."""
    try:
        v = float((text or u'').strip().replace(u',', u'.'))
    except Exception:
        return None
    if v <= 0:
        return None
    return v * MM_TO_FT


def parse_options(flags):
    """'void=1;cut=1;under=1;depth=1000;common=0' -> dict of strings."""
    out = {}
    for part in (flags or u'').split(u';'):
        if u'=' in part:
            k, v = part.split(u'=', 1)
            out[k.strip()] = v.strip()
    return out


# ----------------------------------------------------------------------------
# Family creation
# ----------------------------------------------------------------------------
def find_template():
    wanted = ['metric generic model.rft', 'generic model.rft']
    roots = []
    try:
        if app.FamilyTemplatePath and os.path.isdir(app.FamilyTemplatePath):
            roots.append(app.FamilyTemplatePath)
    except Exception:
        pass
    pdata = os.environ.get('ProgramData', r'C:\ProgramData')
    guess = os.path.join(pdata, 'Autodesk', 'RVT ' + app.VersionNumber,
                         'Family Templates')
    if os.path.isdir(guess):
        roots.append(guess)

    found = {}
    for root in roots:
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                lf = f.lower()
                if lf in wanted and lf not in found:
                    found[lf] = os.path.join(dirpath, f)
    for name in wanted:
        if name in found:
            return found[name]

    return forms.pick_file(
        file_ext='rft',
        title='Select the "Metric Generic Model.rft" family template')


def ensure_generic_model(fam_doc):
    try:
        gm = fam_doc.Settings.Categories.get_Item(DB.BuiltInCategory.OST_GenericModel)
        cur = fam_doc.OwnerFamily.FamilyCategory
        if cur is not None and cur.Id.Equals(gm.Id):
            return
        t = DB.Transaction(fam_doc, 'Set category')
        t.Start()
        fam_doc.OwnerFamily.FamilyCategory = gm
        t.Commit()
    except Exception:
        pass


def set_form_void(form):
    """Switch a form to Void (GenericForm.IsSolid is read-only, so go through
    the Solid/Void parameter)."""
    try:
        p = form.get_Parameter(DB.BuiltInParameter.ELEMENT_IS_CUTTING)
        if p is not None and not p.IsReadOnly:
            p.Set(1)
            return
    except Exception:
        pass
    try:
        for p in form.Parameters:
            if p.Definition.Name == 'Solid/Void' and not p.IsReadOnly:
                p.Set(1)
                return
    except Exception:
        pass


def set_cut_with_voids(fam_doc):
    try:
        p = fam_doc.OwnerFamily.get_Parameter(DB.BuiltInParameter.FAMILY_ALLOW_CUT_WITH_VOIDS)
        if p is not None and not p.IsReadOnly:
            p.Set(1)
            return True
    except Exception:
        pass
    return False


def try_create_form(fam_doc, solid, make_void):
    """Create one form from a solid. Returns the form or None."""
    for candidate in (solid, None):
        if candidate is None:
            candidate = rebuild_solid_tessellated(solid)
            if candidate is None:
                return None
        st = DB.SubTransaction(fam_doc)
        st.Start()
        try:
            form = DB.FreeFormElement.Create(fam_doc, candidate)
            if make_void:
                set_form_void(form)
            st.Commit()
            return form
        except Exception:
            st.RollBack()
    return None


def build_family(template, solids, origin, path, make_void, cut_with_voids, under=None):
    """Create the family document, add one form per solid, save to `path`.
    `under` = merged void blocks, as plain solids or (solid, [parts]) - always
    made VOID. If Revit refuses a merged block, its parts are built one by one.
    Returns dict with counts."""
    xf = DB.Transform.CreateTranslation(DB.XYZ(-origin.X, -origin.Y, -origin.Z))
    fam_doc = app.NewFamilyDocument(template)
    if fam_doc is None:
        raise Exception('Could not open the family template.')
    res = {'ok': 0, 'failed': 0, 'void': 0, 'cut': False,
           'under_ok': 0, 'under_failed': 0, 'split': 0}
    jobs = [(s, make_void, False, None) for s in solids]
    for u in (under or []):
        if isinstance(u, tuple):
            jobs.append((u[0], True, True, u[1]))
        else:
            jobs.append((u, True, True, None))

    def make(s, as_void):
        try:
            moved = DB.SolidUtils.CreateTransformed(s, xf)
        except Exception:
            return None
        return try_create_form(fam_doc, moved, as_void)

    try:
        ensure_generic_model(fam_doc)
        t = DB.Transaction(fam_doc, 'Create forms from selection')
        t.Start()
        forms_made = []
        for s, as_void, is_under, parts in jobs:
            fail_key = 'under_failed' if is_under else 'failed'
            form = make(s, as_void)
            if form is not None:
                forms_made.append(form)
                if is_under:
                    res['under_ok'] += 1
                continue
            if not parts or len(parts) < 2:
                res[fail_key] += 1
                continue
            # merged block refused -> build its original pieces separately
            res['split'] += 1
            for p in parts:
                f = make(p, as_void)
                if f is None:
                    res[fail_key] += 1
                else:
                    forms_made.append(f)
                    res['under_ok'] += 1
        res['ok'] = len(forms_made)
        if not forms_made:
            t.RollBack()
        else:
            if cut_with_voids:
                res['cut'] = set_cut_with_voids(fam_doc)
            fam_doc.Regenerate()
            for f in forms_made:
                try:
                    if not f.IsSolid:
                        res['void'] += 1
                except Exception:
                    pass
            t.Commit()
            opts = DB.SaveAsOptions()
            opts.OverwriteExistingFile = True
            fam_doc.SaveAs(path, opts)
    finally:
        fam_doc.Close(False)
    return res


# ----------------------------------------------------------------------------
# Project side
# ----------------------------------------------------------------------------
def pick_level(z):
    levels = list(DB.FilteredElementCollector(doc).OfClass(DB.Level))
    if not levels:
        return None
    below = [l for l in levels if l.Elevation <= z + 1e-6]
    if below:
        return max(below, key=lambda l: l.Elevation)
    return min(levels, key=lambda l: l.Elevation)


def find_family(name):
    for f in DB.FilteredElementCollector(doc).OfClass(DB.Family):
        if el_name(f) == name:
            return f
    return None


def load_and_place(path, fam_name, origin, place):
    """Load the .rfa into the project; optionally place one instance exactly
    at `origin`. Returns (instance or None, distance it had to be moved)."""
    inst = None
    moved = 0.0
    t = DB.Transaction(doc, 'Load family' + (' and place instance' if place else ''))
    t.Start()
    try:
        if not doc.LoadFamily(path):
            raise Exception('Revit could not load the family file.')
        if place:
            family = find_family(fam_name)
            if family is None:
                raise Exception(u'Family "{}" not found after loading.'.format(fam_name))
            sym_ids = list(family.GetFamilySymbolIds())
            sym = doc.GetElement(sym_ids[0])
            if not sym.IsActive:
                sym.Activate()
                doc.Regenerate()
            level = pick_level(origin.Z)
            if level is not None:
                try:
                    inst = doc.Create.NewFamilyInstance(
                        origin, sym, level, StructuralType.NonStructural)
                except Exception:
                    inst = None
            if inst is None:
                inst = doc.Create.NewFamilyInstance(
                    origin, sym, StructuralType.NonStructural)
            moved = snap_to(inst, origin)
        t.Commit()
    except Exception:
        t.RollBack()
        raise
    return inst, moved


def snap_to(inst, target):
    """NewFamilyInstance with a level may put the instance at the level's
    elevation (or add the Z to it) instead of at the exact point. Read where
    it really is and move it onto `target`. Returns the distance moved (ft)."""
    try:
        doc.Regenerate()
        pt = inst.Location.Point
    except Exception:
        return 0.0
    d = target.Subtract(pt)
    if d.GetLength() < 1e-6:
        return 0.0
    DB.ElementTransformUtils.MoveElement(doc, inst.Id, d)
    doc.Regenerate()
    try:                                   # check it really arrived
        left = target.Subtract(inst.Location.Point).GetLength()
        if left > 1e-4:
            raise Exception(u'the instance could not be moved onto the original '
                            u'location ({:.0f} mm off).'.format(left * 304.8))
    except AttributeError:
        pass
    return d.GetLength()


# ----------------------------------------------------------------------------
# Selection handling
# ----------------------------------------------------------------------------
def expand_elements(entries):
    """entries = [(element, link_instance_or_None)]. Model groups are replaced
    by their members (recursively)."""
    result = []
    for e, link in entries:
        if isinstance(e, DB.Group):
            d = e.Document
            members = [d.GetElement(i) for i in e.GetMemberIds()]
            result.extend(expand_elements([(m, link) for m in members if m is not None]))
        else:
            result.append((e, link))
    return result


def add_elements(st, entries, drop_empty=False):
    added = 0
    link_cache = {}
    for e, link in expand_elements([x for x in entries if x[0] is not None]):
        lid = link.Id if link is not None else None
        k = make_key(lid, e.Id)
        if k in st.items:
            continue
        xf = None
        src = u'Host'
        if link is not None:
            lk = lid.ToString()
            if lk not in link_cache:
                link_cache[lk] = (link_transform(link), link_title(link))
            xf, src = link_cache[lk]
        n = len(collect_solids(e, xf))
        if drop_empty and n == 0:
            continue
        cat, tname = describe(e)
        st.ids.append(k)
        st.items[k] = Item(k, e.Id, lid, cat, tname, n, src)
        st.checked[k] = n > 0
        added += 1
    return added


def linked_entries_from_selection():
    """Linked elements that are selected in Revit (Revit 2022+ only)."""
    out = []
    try:
        refs = uidoc.Selection.GetReferences()
    except Exception:
        return out
    for r in refs:
        try:
            lid = r.LinkedElementId
            if lid is None or lid.Equals(DB.ElementId.InvalidElementId):
                continue
            link = doc.GetElement(r.ElementId)
            le = linked_element(link, lid)
            if le is not None:
                out.append((le, link))
        except Exception:
            pass
    return out


def _uv(view, p):
    """Position of a point on the screen plane of `view`."""
    return p.DotProduct(view.RightDirection), p.DotProduct(view.UpDirection)


def _plan_z_range(view):
    """(bottom, top) elevation shown by a plan view (view depth .. top clip),
    None when not a plan view or unknown. Used only when Revit cannot tell
    which linked elements are visible in the view (Revit < 2024)."""
    if not isinstance(view, DB.ViewPlan):
        return None
    try:
        vr = view.GetViewRange()

        def z_of(plane, default):
            lid = vr.GetLevelId(plane)
            if lid is None or lid.Equals(DB.ElementId.InvalidElementId):
                return default
            lvl = doc.GetElement(lid)
            if lvl is None:
                return default
            return lvl.ProjectElevation + vr.GetOffset(plane)

        return (z_of(DB.PlanViewPlane.ViewDepthPlane, -1e30),
                z_of(DB.PlanViewPlane.TopClipPlane, 1e30))
    except Exception:
        return None


def _link_elements(view, link, ldoc):
    """Elements of the linked model. Revit 2024+: only those visible in the
    host view; older versions: all of them (filtered later by box + view range).
    Returns (elements, filtered_by_view)."""
    try:
        coll = DB.FilteredElementCollector(doc, view.Id, link.Id)
        return coll.WhereElementIsNotElementType().ToElements(), True
    except Exception:
        return DB.FilteredElementCollector(ldoc).WhereElementIsNotElementType().ToElements(), False


def linked_in_box(p1, p2):
    """Elements of the loaded links shown in the active view that fall in the
    box p1-p2 (picked with PickBox). Dragged left-to-right = fully inside,
    right-to-left = crossing (touching the box is enough).
    Returns (entries [(element, link)], enclosing?, number of links checked)."""
    view = doc.ActiveView
    if isinstance(view, DB.View3D) and view.IsPerspective:
        raise Exception(u'window-select does not work in a perspective 3D view.')
    u1, v1 = _uv(view, p1)
    u2, v2 = _uv(view, p2)
    enclosing = u2 >= u1
    umin, umax = min(u1, u2), max(u1, u2)
    vmin, vmax = min(v1, v2), max(v1, v2)
    zr = _plan_z_range(view)

    out = []
    n_links = 0
    for link in DB.FilteredElementCollector(doc, view.Id).OfClass(DB.RevitLinkInstance):
        ldoc = link.GetLinkDocument()
        if ldoc is None:               # unloaded link
            continue
        n_links += 1
        xf = link_transform(link)
        elems, by_view = _link_elements(view, link, ldoc)
        for e in elems:
            try:
                if e.Category is None or e.Category.CategoryType != DB.CategoryType.Model:
                    continue
                if isinstance(e, (DB.Group, DB.RevitLinkInstance)):
                    continue           # group members are collected one by one
                bb = e.get_BoundingBox(None)
                if bb is None:
                    continue
                pts = [xf.OfPoint(DB.XYZ(x, y, z))
                       for x in (bb.Min.X, bb.Max.X)
                       for y in (bb.Min.Y, bb.Max.Y)
                       for z in (bb.Min.Z, bb.Max.Z)]
                if zr is not None and not by_view:
                    zs = [p.Z for p in pts]
                    if max(zs) < zr[0] or min(zs) > zr[1]:
                        continue
                uvs = [_uv(view, p) for p in pts]
                eu0 = min(a for a, _b in uvs)
                eu1 = max(a for a, _b in uvs)
                ev0 = min(b for _a, b in uvs)
                ev1 = max(b for _a, b in uvs)
                if enclosing:
                    ok = eu0 >= umin and eu1 <= umax and ev0 >= vmin and ev1 <= vmax
                else:
                    ok = eu1 >= umin and eu0 <= umax and ev1 >= vmin and ev0 <= vmax
                if ok:
                    out.append((e, link))
            except Exception:
                pass
    return out, enclosing, n_links


def current_selection_entries():
    entries = []
    for i in uidoc.Selection.GetElementIds():
        e = doc.GetElement(i)
        if e is not None:
            entries.append((e, None))
    entries.extend(linked_entries_from_selection())
    return entries


def do_pick(st):
    new = []
    try:
        if st.mode == MODE_ONE:
            while True:
                try:
                    ref = uidoc.Selection.PickObject(
                        ObjectType.Element, 'Click an element (Esc = finish)')
                except OperationCanceledException:
                    break
                new.append((doc.GetElement(ref.ElementId), None))
        elif st.mode == MODE_WINDOW:
            try:
                refs = uidoc.Selection.PickObjects(
                    ObjectType.Element, 'Window-select elements, then click Finish')
                new = [(doc.GetElement(r.ElementId), None) for r in refs]
            except OperationCanceledException:
                new = []
        elif st.mode == MODE_CURRENT:
            new = current_selection_entries()
        elif st.mode == MODE_LINK:
            while True:
                try:
                    ref = uidoc.Selection.PickObject(
                        ObjectType.LinkedElement,
                        'Click an element in a linked model (Esc = finish)')
                except OperationCanceledException:
                    break
                link = doc.GetElement(ref.ElementId)
                le = linked_element(link, ref.LinkedElementId)
                if le is not None:
                    new.append((le, link))
        elif st.mode == MODE_LINKWIN:
            try:
                box = uidoc.Selection.PickBox(
                    PickBoxStyle.Directional,
                    'Drag a box over the linked elements (left-to-right = fully inside, '
                    'right-to-left = crossing)')
            except OperationCanceledException:
                st.status = u'Window-select cancelled.'
                return
            new, enclosing, n_links = linked_in_box(box.Min, box.Max)
            if n_links == 0:
                st.status = u'No loaded linked model is shown in the active view.'
                return
            n = add_elements(st, new, drop_empty=True)
            st.status = (u'Linked window-select ({}): {} element(s) found in {} link(s), '
                         u'{} new with solid geometry added to the list.').format(
                u'fully inside' if enclosing else u'crossing', len(new), n_links, n)
            st.tab = 0
            return
        else:
            coll = DB.FilteredElementCollector(doc, doc.ActiveView.Id).WhereElementIsNotElementType()
            for e in coll:
                if e.Category is not None and e.Category.CategoryType == DB.CategoryType.Model:
                    new.append((e, None))
    except Exception as ex:
        st.status = u'Selection failed: ' + str(ex)
        return
    drop = st.mode == MODE_VIEW
    n = add_elements(st, new, drop_empty=drop)
    if st.mode == MODE_CURRENT and not new:
        st.status = u'Nothing is selected in Revit.'
    elif st.mode == MODE_LINK and not new:
        st.status = u'No linked element was picked (is the link loaded?).'
    else:
        st.status = u'Added {} new element(s) to the list.'.format(n)
    st.tab = 0


def do_refresh(st):
    keep = []
    gone = 0
    for k in st.ids:
        item = st.items[k]
        e, xf = resolve(item)
        if e is None:
            st.items.pop(k, None)
            st.checked.pop(k, None)
            gone += 1
            continue
        keep.append(k)
        item.cat, item.tname = describe(e)
        item.n = len(collect_solids(e, xf))
        if item.n == 0:
            st.checked[k] = False
    st.ids = keep
    st.status = u'List refreshed: {} element(s).'.format(len(keep))
    if gone:
        st.status += u' {} removed (deleted, or its linked model is unloaded).'.format(gone)


# ----------------------------------------------------------------------------
# Source data (stored in the project) + Update
# ----------------------------------------------------------------------------
SCHEMA_GUID = System.Guid('7d6f3a1e-4b2c-4e8d-9a51-3c0b8e92f6a4')


def get_schema():
    sch = Schema.Lookup(SCHEMA_GUID)
    if sch is not None:
        return sch
    b = SchemaBuilder(SCHEMA_GUID)
    b.SetSchemaName('SelToGenericVoidSource')
    b.SetDocumentation('Source elements of a Void family made by Selection to Generic Model')
    b.SetReadAccessLevel(AccessLevel.Public)
    b.SetWriteAccessLevel(AccessLevel.Public)
    b.SetVendorId('SELTOGENERIC')
    str_t = System.Type.GetType('System.String')
    for fname in ('FamilyName', 'Origin', 'Options', 'Path'):
        b.AddSimpleField(fname, str_t)
    b.AddArrayField('Sources', str_t)
    return b.Finish()


def source_ref(item, e):
    """Stable reference to a source element (UniqueIds survive id changes)."""
    if item.link_id is None:
        return u'H:' + e.UniqueId
    link = doc.GetElement(item.link_id)
    return u'L:' + link.UniqueId + u':' + e.UniqueId


def resolve_source(ref):
    """(element, transform-to-host) for a stored reference; (None, None) if gone."""
    parts = ref.split(u':')
    if parts[0] == u'H':
        return doc.GetElement(parts[1]), None
    link = doc.GetElement(parts[1])
    e = linked_element(link, parts[2])
    if e is None:
        return None, None
    return e, link_transform(link)


def find_record_storage(schema, fam_name):
    for ds in DB.FilteredElementCollector(doc).OfClass(DataStorage):
        try:
            ent = ds.GetEntity(schema)
            if ent.IsValid() and ent.Get[str]('FamilyName') == fam_name:
                return ds
        except Exception:
            pass
    return None


def options_string(make_void, cut, under, depth_text, common):
    return u'void={};cut={};under={};depth={};common={}'.format(
        1 if make_void else 0, 1 if cut else 0, 1 if under else 0,
        (depth_text or u'1000').strip(), 1 if common else 0)


def save_record(fam_name, refs, origin, options, path):
    schema = get_schema()
    t = DB.Transaction(doc, 'Save family source data')
    t.Start()
    try:
        ds = find_record_storage(schema, fam_name)
        if ds is None:
            ds = DataStorage.Create(doc)
        ent = Entity(schema)
        ent.Set[str]('FamilyName', fam_name)
        ent.Set[str]('Origin', u'{!r},{!r},{!r}'.format(origin.X, origin.Y, origin.Z))
        ent.Set[str]('Options', options)
        ent.Set[str]('Path', path)
        ent.Set[IList[str]]('Sources', List[str](refs))
        ds.SetEntity(ent)
        t.Commit()
    except Exception:
        t.RollBack()
        raise


def recorded_families():
    """{family name: Entity} for every family made (and stored) by this tool."""
    out = {}
    schema = get_schema()
    for ds in DB.FilteredElementCollector(doc).OfClass(DataStorage):
        try:
            ent = ds.GetEntity(schema)
            if ent.IsValid():
                out[ent.Get[str]('FamilyName')] = ent
        except Exception:
            pass
    return out


def family_of(e):
    if isinstance(e, DB.Family):
        return e
    if isinstance(e, DB.FamilySymbol):
        return e.Family
    if isinstance(e, DB.FamilyInstance):
        return e.Symbol.Family
    return None


class FamFilter(ISelectionFilter):
    """Only lets the user pick instances of families made by this tool."""

    def __init__(self, names):
        self.names = names

    def AllowElement(self, e):
        try:
            fam = family_of(e)
            return fam is not None and el_name(fam) in self.names
        except Exception:
            return False

    def AllowReference(self, ref, point):
        return False


class FamilyLoadOptions(DB.IFamilyLoadOptions):
    """Reload over an existing (in-use) family: overwrite it."""

    def OnFamilyFound(self, familyInUse, overwriteParameterValues):
        return True

    def OnSharedFamilyFound(self, sharedFamily, familyInUse, source, overwriteParameterValues):
        return True


def update_family(name, ent):
    """Rebuild one family from its stored sources. Returns status lines."""
    try:
        refs = list(ent.Get[IList[str]]('Sources'))
        ov = [float(v) for v in ent.Get[str]('Origin').split(',')]
        origin = DB.XYZ(ov[0], ov[1], ov[2])
        opts = parse_options(ent.Get[str]('Options'))
        make_void = opts.get(u'void') == u'1'
        cut = opts.get(u'cut') == u'1'
        under_on = opts.get(u'under') == u'1'     # old records (v1.3): no void below
        common = opts.get(u'common') == u'1'
        depth_ft = parse_depth(opts.get(u'depth', u'1000')) or 1000 * MM_TO_FT
        old_path = ent.Get[str]('Path')
    except Exception as ex:
        return [u'{}: the stored update data is unreadable ({}).'.format(name, str(ex))]

    solids = []
    groups = []
    missing = 0
    empty = 0
    for ref in refs:
        e, xf = resolve_source(ref)
        if e is None:
            missing += 1
            continue
        got = collect_solids(e, xf)
        if got:
            solids.extend(got)
            groups.append(got)
        else:
            empty += 1
    if not solids:
        return [u'{}: no source geometry found ({} element(s) missing, {} without solids) - '
                u'the family was left unchanged.'.format(name, missing, empty)]

    template = find_template()
    if not template:
        return [u'{}: no family template selected - nothing was changed.'.format(name)]

    folder = os.path.dirname(old_path) if old_path else u''
    if not folder or not os.path.isdir(folder):
        folder = tempfile.gettempdir()
    path = os.path.join(folder, name + u'.rfa')
    under, under_tri_failed = [], 0
    main = solids
    if under_on:
        under, under_tri_failed, _n = build_under(groups, depth_ft, common, make_void)
        main = [] if make_void else solids
    try:
        res = build_family(template, main, origin, path, make_void, cut, under)
    except Exception as ex:
        return [u'{}: failed to rebuild the family: {}'.format(name, str(ex))]
    if res['ok'] == 0:
        return [u'{}: Revit could not create a form from any solid - the family was left unchanged.'.format(name)]

    t = DB.Transaction(doc, 'Update family ' + name)
    t.Start()
    try:
        r = doc.LoadFamily(path, FamilyLoadOptions())
        ok = r[0] if isinstance(r, tuple) else r
        if not ok:
            raise Exception('Revit refused to reload the family.')
        t.Commit()
    except Exception as ex:
        t.RollBack()
        return [u'{}: the family was rebuilt but could not be reloaded: {}'.format(name, str(ex))]

    if under_on:
        lines = [u'UPDATED  {}  -  {} form(s) after merging touching voids.'.format(name, res['ok'])]
        if res['split']:
            lines.append(u'   {} merged block(s) refused by Revit - built as separate pieces.'.format(res['split']))
        if res['failed'] or res['under_failed'] or under_tri_failed:
            lines.append(u'   Some parts failed ({} solid(s), {} void block(s), {} triangle(s)).'
                         .format(res['failed'], res['under_failed'], under_tri_failed))
    else:
        lines = [u'UPDATED  {}  -  {} of {} solid(s) rebuilt.'.format(name, res['ok'], len(solids))]
    if missing:
        lines.append(u'   {} source element(s) not found (deleted, or linked model unloaded) - skipped.'.format(missing))
    if empty:
        lines.append(u'   {} source element(s) now have no solid geometry - skipped.'.format(empty))
    if res['failed']:
        lines.append(u'   Solids Revit refused: {}'.format(res['failed']))
    if path != old_path:
        lines.append(u'   .rfa saved to: ' + path)
    return lines


def do_update(st):
    recs = recorded_families()
    if not recs:
        st.status = (u'No family made by this tool (v1.3 or later) was found in this project. '
                     u'Create the family again with "Load the family into this project" ticked.')
        return

    fams = {}
    other = 0
    for i in uidoc.Selection.GetElementIds():
        e = doc.GetElement(i)
        fam = family_of(e) if e is not None else None
        if fam is None:
            continue
        nm = el_name(fam)
        if nm in recs:
            fams[nm] = fam
        else:
            other += 1

    if not fams:
        try:
            picked = uidoc.Selection.PickObjects(
                ObjectType.Element, FamFilter(set(recs.keys())),
                'Select the family instance(s) to update, then click Finish')
        except OperationCanceledException:
            st.status = u'Update cancelled.'
            return
        for r in picked:
            fam = family_of(doc.GetElement(r.ElementId))
            if fam is not None:
                fams[el_name(fam)] = fam
    if not fams:
        st.status = u'No family was selected.'
        return

    lines = []
    for nm in sorted(fams):
        lines.extend(update_family(nm, recs[nm]))
    if other:
        lines.append(u'{} selected family(ies) were not made by this tool - ignored.'.format(other))
    st.status = u'\n'.join(lines)
    st.tab = 0


def safe_filename(name):
    name = re.sub(r'[\\/:*?"<>|]+', '_', name).strip()
    return name or u'GM_Void'


def do_create(st):
    depth_ft = None
    if st.under:
        depth_ft = parse_depth(st.depth)
        if depth_ft is None:
            st.status = u'Void below: the depth must be a number of millimetres greater than 0.'
            st.tab = 1
            return
    solids = []
    groups = []
    refs = []
    n_linked = 0
    for k in st.ids:
        if not st.checked.get(k):
            continue
        item = st.items[k]
        e, xf = resolve(item)
        if e is None:
            continue
        got = collect_solids(e, xf)
        if got:
            refs.append(source_ref(item, e))
            groups.append(got)
            if item.link_id is not None:
                n_linked += 1
        solids.extend(got)
    if not solids:
        st.status = u'No solid geometry found in the ticked elements.'
        return

    fam_name = safe_filename(st.name)
    folder = st.folder or default_folder()
    try:
        if not os.path.isdir(folder):
            os.makedirs(folder)
    except Exception as ex:
        st.status = u'Cannot use the save folder: ' + str(ex)
        return

    renamed = False
    if st.load:
        existing = set(el_name(f) for f in DB.FilteredElementCollector(doc).OfClass(DB.Family))
        base = fam_name
        n = 1
        while fam_name in existing:
            n += 1
            fam_name = u'{}_{:02d}'.format(base, n)
            renamed = True
    path = os.path.join(folder, fam_name + u'.rfa')

    template = find_template()
    if not template:
        st.status = u'No family template selected - nothing was created.'
        return

    origin = compute_origin(solids)
    under, under_tri_failed = [], 0
    n_below = 0
    main = solids
    if st.under:
        under, under_tri_failed, n_below = build_under(groups, depth_ft, st.common, st.void)
        main = [] if st.void else solids
    try:
        res = build_family(template, main, origin, path, st.void, st.cut, under)
    except Exception as ex:
        st.status = u'Failed to create the family: ' + str(ex)
        return
    if res['ok'] == 0:
        st.status = (u'Revit could not create a form from any of the {} solid(s). '
                     u'The geometry may be too complex or unsupported.').format(len(solids))
        return

    inst = None
    moved = 0.0
    if st.load:
        try:
            inst, moved = load_and_place(path, fam_name, origin, st.place)
        except Exception as ex:
            st.status = u'The family was saved to ' + path + u' but could not be loaded: ' + str(ex)
            return
        if inst is not None:
            uidoc.Selection.SetElementIds(List[DB.ElementId]([inst.Id]))

    rec_warn = None
    if st.load:
        try:
            save_record(fam_name, refs, origin,
                        options_string(st.void, st.cut, st.under, st.depth, st.common), path)
        except Exception as ex:
            rec_warn = str(ex)

    lines = [u'DONE  ' + fam_name + u'.rfa']
    if st.under:
        lines.append(u'Void below: {} mm under the {} lowest point.'.format(
            st.depth.strip(), u'common' if st.common else u"each element's"))
        if not n_below:
            lines.append(u'   No upward-facing face found - nothing could be built below.')
        if st.void:
            lines.append(u'Forms created: {}  (elements + void below, built from {} piece(s), '
                         u'touching voids merged into one)'.format(res['ok'], n_below))
        else:
            lines.append(u'Forms created: {}  ({} solid form(s) + {} merged void block(s) below)'
                         .format(res['ok'], len(solids), len(under)))
        if res['split']:
            lines.append(u'   {} merged block(s) refused by Revit - built as separate pieces.'.format(res['split']))
        if res['under_failed'] or under_tri_failed:
            lines.append(u'   WARNING: part of the void failed ({} block(s), {} triangle(s)).'
                         .format(res['under_failed'], under_tri_failed))
    else:
        lines.append(u'Forms created: {} of {} solid(s)'.format(res['ok'], len(solids)))
    if n_linked:
        lines.append(u'Elements taken from linked models: {}'.format(n_linked))
    if st.load:
        if rec_warn is None:
            lines.append(u'Source data stored - select this family and press Update family to refresh it.')
        else:
            lines.append(u'WARNING: source data NOT stored (' + rec_warn + u') - Update will not work for this family.')
    if st.void:
        if res['void'] == res['ok']:
            lines.append(u'All forms are VOID.')
        else:
            lines.append(u'WARNING: only {} of {} forms are VOID - set Solid/Void manually for the rest.'
                         .format(res['void'], res['ok']))
    if st.cut:
        lines.append(u'Cut with Voids When Loaded: ' + (u'ticked' if res['cut'] else u'NOT set (tick it manually)'))
    if res['failed']:
        lines.append(u'Solids Revit refused: {}'.format(res['failed']))
    if renamed:
        lines.append(u'Name was already used in the project - renamed.')
    if st.load:
        lines.append(u'Loaded into the project' + (u' and placed at the original location.' if inst is not None else u'.'))
        if moved > 1e-6:
            lines.append(u'   (Revit placed it {:.0f} mm off - moved back onto the original location.)'
                         .format(moved * 304.8))
    lines.append(u'Saved: ' + path)
    st.status = u'\n'.join(lines)
    st.tab = 0


# ----------------------------------------------------------------------------
# Window
# ----------------------------------------------------------------------------
class MainWindow(forms.WPFWindow):
    def __init__(self, state):
        forms.WPFWindow.__init__(self, XAML, literal_string=True)
        self.st = state
        self.action = None
        self.cbs = []
        self._radios = [self.rbOne, self.rbWindow, self.rbCurrent, self.rbView, self.rbLink,
                        self.rbLinkWin]
        self._load_state()

    # -- state <-> UI -------------------------------------------------------
    def _load_state(self):
        st = self.st
        self.txtName.Text = st.name
        self.txtFolder.Text = st.folder
        self.chkVoid.IsChecked = st.void
        self.chkCut.IsChecked = st.cut
        self.chkLoad.IsChecked = st.load
        self.chkPlace.IsChecked = st.place
        self.chkUnder.IsChecked = st.under
        self.txtDepth.Text = st.depth
        self.chkCommon.IsChecked = st.common
        for i, rb in enumerate(self._radios):
            rb.IsChecked = (i == st.mode)
        self.txtStatus.Text = st.status
        self.tabs.SelectedIndex = st.tab
        self._rebuild_rows()

    def _collect(self):
        st = self.st
        st.name = self.txtName.Text
        st.folder = self.txtFolder.Text
        st.void = bool(self.chkVoid.IsChecked)
        st.cut = bool(self.chkCut.IsChecked)
        st.load = bool(self.chkLoad.IsChecked)
        st.place = bool(self.chkPlace.IsChecked)
        st.under = bool(self.chkUnder.IsChecked)
        st.depth = self.txtDepth.Text or u''
        st.common = bool(self.chkCommon.IsChecked)
        for i, rb in enumerate(self._radios):
            if rb.IsChecked:
                st.mode = i
        st.tab = self.tabs.SelectedIndex
        for k, cb in self.cbs:
            st.checked[k] = bool(cb.IsChecked)

    def _make_cell(self, text, col, muted):
        tb = TextBlock()
        tb.Text = text
        tb.Margin = Thickness(4, 5, 4, 5)
        tb.VerticalAlignment = VerticalAlignment.Center
        tb.TextTrimming = TextTrimming.CharacterEllipsis
        tb.Foreground = brush('#9AA9B8' if muted else '#1F2D3A')
        Grid.SetColumn(tb, col)
        return tb

    def _rebuild_rows(self):
        st = self.st
        self.rowsPanel.Children.Clear()
        self.cbs = []
        widths = [34, 100, None, 110, 70, 50]
        for idx, k in enumerate(st.ids):
            item = st.items[k]
            n = item.n
            g = Grid()
            for w in widths:
                cd = ColumnDefinition()
                if w is None:
                    cd.Width = GridLength(1, GridUnitType.Star)
                else:
                    cd.Width = GridLength(w)
                g.ColumnDefinitions.Add(cd)
            cb = CheckBox()
            cb.IsChecked = bool(st.checked.get(k))
            cb.IsEnabled = n > 0
            cb.Tag = k
            cb.VerticalAlignment = VerticalAlignment.Center
            cb.HorizontalAlignment = HorizontalAlignment.Center
            cb.Click += self.on_tick
            Grid.SetColumn(cb, 0)
            g.Children.Add(cb)
            muted = n == 0
            g.Children.Add(self._make_cell(item.cat, 1, muted))
            g.Children.Add(self._make_cell(item.tname, 2, muted))
            g.Children.Add(self._make_cell(item.src, 3, muted))
            g.Children.Add(self._make_cell(item.eid.ToString(), 4, muted))
            g.Children.Add(self._make_cell(str(n), 5, muted))
            row = Border()
            row.Child = g
            row.Background = brush('#F6F9FC' if idx % 2 else '#FFFFFF')
            row.BorderBrush = brush('#E3E9F0')
            row.BorderThickness = Thickness(0, 0, 0, 1)
            self.rowsPanel.Children.Add(row)
            self.cbs.append((k, cb))
        self.txtEmpty.Visibility = Visibility.Collapsed if st.ids else Visibility.Visible
        self._refresh_stats()

    def _refresh_stats(self):
        st = self.st
        ticked = 0
        nsol = 0
        cats = {}
        for k in st.ids:
            if st.checked.get(k):
                item = st.items[k]
                ticked += 1
                nsol += item.n
                cats[item.cat] = cats.get(item.cat, 0) + 1
        self.lblSelected.Text = str(len(st.ids))
        if ticked:
            self.lblTicked.Text = u'{} element(s)  /  {} solid(s)'.format(ticked, nsol)
            self.lblTicked.Foreground = brush('#1F2D3A')
            self.lblCats.Text = u', '.join(u'{} ({})'.format(c, cats[c]) for c in sorted(cats))
        else:
            self.lblTicked.Text = u'None'
            self.lblTicked.Foreground = brush('#8FA6BB')
            self.lblCats.Text = u''
        self.btnCreate.IsEnabled = ticked > 0 and bool((self.txtName.Text or u'').strip())

    def _set_all(self, value):
        for k, cb in self.cbs:
            if cb.IsEnabled:
                cb.IsChecked = value
                self.st.checked[k] = value
        self._refresh_stats()

    def _finish(self, action):
        self._collect()
        self.action = action
        self.Close()

    # -- handlers (wired from XAML) -----------------------------------------
    def on_tick(self, sender, args):
        self.st.checked[sender.Tag] = bool(sender.IsChecked)
        self._refresh_stats()

    def on_name(self, sender, args):
        self._refresh_stats()

    def on_tick_all(self, sender, args):
        self._set_all(True)

    def on_untick_all(self, sender, args):
        self._set_all(False)

    def on_clear(self, sender, args):
        self.st.ids = []
        self.st.items = {}
        self.st.checked = {}
        self._rebuild_rows()

    def on_browse(self, sender, args):
        folder = forms.pick_folder(title='Folder for the new .rfa file')
        if folder:
            self.txtFolder.Text = folder

    def on_select(self, sender, args):
        self._finish('pick')

    def on_refresh(self, sender, args):
        self._finish('refresh')

    def on_update(self, sender, args):
        self._finish('update')

    def on_create(self, sender, args):
        self._finish('create')

    def on_close(self, sender, args):
        self._collect()
        self.action = None
        self.Close()


# ----------------------------------------------------------------------------
# Main loop: the window closes while Revit is picking / working, then reopens
# ----------------------------------------------------------------------------
def main():
    st = State()
    # elements that are already selected when the button is pressed
    try:
        pre = current_selection_entries()
        if pre:
            add_elements(st, pre)
            st.mode = MODE_CURRENT
            st.status = u'Loaded {} element(s) from the current Revit selection.'.format(len(st.ids))
    except Exception:
        pass

    while True:
        win = MainWindow(st)
        win.ShowDialog()
        action = win.action
        if action is None:
            break
        if action == 'pick':
            do_pick(st)
        elif action == 'refresh':
            do_refresh(st)
        elif action == 'create':
            do_create(st)
        elif action == 'update':
            do_update(st)


main()
