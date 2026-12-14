# -*- coding: utf-8 -*-
u"""
Elements Edited By Inspector v1.0.0
Inspect and report worksharing metadata (Edited By / Owner, Last Changed By,
Created By, Workset) for model elements in the active view or current selection.
UI style: View Manager (steel-blue header, stat cards, left filter sidebar, data grid).
"""

__title__ = "Elements\nEdited By"   # ribbon button title (line break before "Edited By")
APP_TITLE = "Elements Edited By"      # single-line title for dialogs
__author__ = "Tran The Anh"
__doc__ = "Inspect worksharing ownership and edit history of model elements."

import os
import sys
import tempfile
import traceback
import csv

# Log path established before any imports
LOG_PATH = os.path.join(tempfile.gettempdir(), "WH_ElementsEditedBy.log")


def log_msg(msg):
    try:
        with open(LOG_PATH, "a") as f:
            f.write(msg.encode("utf-8") + "\n")
    except Exception:
        pass


try:
    log_msg(u"--- ElementsEditedBy session starting ---")
except Exception:
    pass

try:
    import clr
    clr.AddReference('RevitAPI')
    clr.AddReference('RevitAPIUI')
    clr.AddReference('PresentationCore')
    clr.AddReference('PresentationFramework')
    clr.AddReference('WindowsBase')
    clr.AddReference('System')
    clr.AddReference('System.Data')
    clr.AddReference('System.Drawing')
    clr.AddReference('System.Windows.Forms')

    import System
    from System import Array
    from System.Collections.Generic import List as NetList
    from System.Data import DataTable
    from System.Windows.Markup import XamlReader
    from System.Windows.Forms import SaveFileDialog, DialogResult

    from Autodesk.Revit.DB import (
        FilteredElementCollector, ElementId, BuiltInParameter,
        CategoryType, WorksharingUtils
    )
    from pyrevit import revit, forms, script

    doc = revit.doc
    uidoc = revit.uidoc
    logger = script.get_logger()

except Exception as ex:
    err_text = u"Module load error in ElementsEditedBy:\n{}".format(traceback.format_exc())
    log_msg(err_text)
    try:
        from pyrevit import forms
        forms.alert(err_text, title=u"Elements Edited By - Startup Error")
    except Exception:
        pass
    raise


APP_VERSION = u"v1.0.0"
COPYRIGHT = u"(c) 2026 Tran The Anh - All Rights Reserved"

COL_ID = "ID"
COL_CAT = "Category"
COL_FAMTYPE = "Family and Type"
COL_OWNER = "Edited By"
COL_LAST = "Last Changed By"
COL_CREATOR = "Created By"
COL_WORKSET = "Workset"

ALL_EDITORS = u"All Editors"
ALL_WORKSETS = u"All Worksets"
ALL_CATS = u"All Categories"


# --- Helper Functions -------------------------------------------------------
def eid_to_int(eid):
    u"""Safely obtain integer value from ElementId across Revit 2020-2027."""
    if eid is None:
        return -1
    try:
        return int(eid.Value)
    except AttributeError:
        return int(eid.IntegerValue)


def make_element_id(val):
    u"""Safely construct ElementId across Revit 2020-2027."""
    try:
        return ElementId(System.Convert.ToInt64(val))
    except TypeError:
        return ElementId(System.Convert.ToInt32(val))


class ElementRecord(object):
    u"""Data container for an inspected model element."""
    def __init__(self, eid_val, category_name, family_name, type_name,
                 owner, last_changed_by, creator, workset_name):
        self.eid_val = eid_val
        self.category_name = category_name or u"<No Category>"
        self.family_name = family_name or u""
        self.type_name = type_name or u""
        self.owner = owner or u""
        self.last_changed_by = last_changed_by or u""
        self.creator = creator or u""
        self.workset_name = workset_name or u""

    @property
    def display_name(self):
        if self.family_name and self.type_name:
            if self.family_name == self.type_name:
                return self.type_name
            return u"{}: {}".format(self.family_name, self.type_name)
        elif self.family_name:
            return self.family_name
        elif self.type_name:
            return self.type_name
        return u"<Unnamed>"


# --- Data Extraction --------------------------------------------------------
def collect_elements_data(doc, uidoc, scope_mode=u"view"):
    u"""
    Collect model elements and query worksharing tooltip information.
    Scope: 'view' for active view, 'selection' for current selection.
    """
    records = []
    is_workshared = doc.IsWorkshared
    ws_table = doc.GetWorksetTable() if is_workshared else None

    elements_to_inspect = []
    if scope_mode == u"selection":
        sel_ids = uidoc.Selection.GetElementIds()
        for eid in sel_ids:
            el = doc.GetElement(eid)
            if el and el.IsValidObject and el.Category and el.Category.CategoryType == CategoryType.Model:
                elements_to_inspect.append(el)
    else:
        raw_elems = list(FilteredElementCollector(doc, doc.ActiveView.Id)
                         .WhereElementIsNotElementType()
                         .ToElements())
        for el in raw_elems:
            if not el.IsValidObject:
                continue
            cat = el.Category
            if cat is None or cat.CategoryType != CategoryType.Model:
                continue
            elements_to_inspect.append(el)

    for el in elements_to_inspect:
        eid = el.Id
        eid_val = eid_to_int(eid)
        cat_name = el.Category.Name if el.Category else u"<No Category>"

        fam_name = u""
        type_name = u""
        type_id = el.GetTypeId()
        if type_id != ElementId.InvalidElementId:
            elem_type = doc.GetElement(type_id)
            if elem_type and elem_type.IsValidObject:
                type_name = getattr(elem_type, "Name", u"")
                if hasattr(elem_type, "FamilyName"):
                    fam_name = elem_type.FamilyName
        if not fam_name:
            fam_name = getattr(el, "Name", u"")

        owner = u""
        last_changed = u""
        creator = u""
        workset_name = u""

        if is_workshared:
            try:
                ws_info = WorksharingUtils.GetWorksharingTooltipInfo(doc, eid)
                if ws_info:
                    creator = ws_info.Creator or u""
                    owner = ws_info.Owner or u""
                    last_changed = ws_info.LastChangedBy or u""
            except Exception as ex:
                log_msg(u"WorksharingTooltipInfo error on ID {}: {}".format(eid_val, ex))

            if not owner:
                try:
                    p_edited = el.get_Parameter(BuiltInParameter.EDITED_BY)
                    if p_edited and p_edited.HasValue:
                        owner = p_edited.AsString() or u""
                except Exception:
                    pass

            try:
                ws_id = el.WorksetId
                if ws_id and ws_table:
                    ws = ws_table.GetWorkset(ws_id)
                    if ws:
                        workset_name = ws.Name
            except Exception:
                pass
        else:
            owner = u"(Not Workshared)"
            last_changed = u"(Not Workshared)"
            creator = u"(Not Workshared)"
            workset_name = u"(None)"

        records.append(ElementRecord(
            eid_val=eid_val,
            category_name=cat_name,
            family_name=fam_name,
            type_name=type_name,
            owner=owner,
            last_changed_by=last_changed,
            creator=creator,
            workset_name=workset_name
        ))

    return records, is_workshared


# --- XAML (View Manager look) ----------------------------------------------
WINDOW_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Elements Edited By" Width="1180" Height="760"
        MinWidth="980" MinHeight="580"
        WindowStartupLocation="CenterScreen"
        Background="#EEF2F7" FontFamily="Segoe UI" FontSize="12">
  <Window.Resources>

    <Style x:Key="Btn" TargetType="Button">
      <Setter Property="Background" Value="#9FB5C8"/>
      <Setter Property="Foreground" Value="#1F2937"/>
      <Setter Property="Height" Value="32"/>
      <Setter Property="MinWidth" Value="92"/>
      <Setter Property="Margin" Value="6,0,0,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    CornerRadius="3" Padding="12,0">
              <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Opacity" Value="0.85"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Opacity" Value="0.45"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>

    <Style x:Key="BtnPrimary" TargetType="Button" BasedOn="{StaticResource Btn}">
      <Setter Property="Background" Value="#4A7A9E"/>
      <Setter Property="Foreground" Value="White"/>
    </Style>

    <Style x:Key="BtnSide" TargetType="Button" BasedOn="{StaticResource Btn}">
      <Setter Property="Background" Value="#D5E0EA"/>
      <Setter Property="Height" Value="30"/>
      <Setter Property="Margin" Value="0,0,0,8"/>
    </Style>

    <Style x:Key="Lbl" TargetType="TextBlock">
      <Setter Property="FontSize" Value="10"/>
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="Foreground" Value="#1F2937"/>
      <Setter Property="Margin" Value="0,14,0,6"/>
    </Style>

    <Style x:Key="SubLbl" TargetType="TextBlock">
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="Foreground" Value="#1F2937"/>
      <Setter Property="Margin" Value="0,2,0,3"/>
    </Style>

    <Style x:Key="CardLbl" TargetType="TextBlock">
      <Setter Property="FontSize" Value="10"/>
      <Setter Property="Foreground" Value="#4B5563"/>
    </Style>

    <Style x:Key="CardVal" TargetType="TextBlock">
      <Setter Property="FontSize" Value="16"/>
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="Foreground" Value="#6B8CAE"/>
      <Setter Property="Margin" Value="0,2,0,0"/>
      <Setter Property="TextTrimming" Value="CharacterEllipsis"/>
    </Style>

    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="28"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="Margin" Value="0,0,0,6"/>
    </Style>

    <Style TargetType="TextBox">
      <Setter Property="Height" Value="28"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="BorderBrush" Value="#C5D0DB"/>
      <Setter Property="Padding" Value="4,0"/>
    </Style>

    <Style TargetType="DataGridColumnHeader">
      <Setter Property="Background" Value="#DCE6EF"/>
      <Setter Property="Foreground" Value="#1F2937"/>
      <Setter Property="Padding" Value="6,5"/>
      <Setter Property="BorderBrush" Value="#C5D0DB"/>
      <Setter Property="BorderThickness" Value="0,0,1,1"/>
    </Style>

    <Style TargetType="DataGridCell">
      <Setter Property="Padding" Value="6,2"/>
      <Setter Property="BorderThickness" Value="0"/>
      <Setter Property="FocusVisualStyle" Value="{x:Null}"/>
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
    </Grid.RowDefinitions>

    <!-- 0: faded title -->
    <TextBlock Grid.Row="0" Text="Elements Edited By" FontSize="20"
               Foreground="#B5C7D8" Margin="12,4,12,6"/>

    <!-- 1: blue header bar -->
    <Border Grid.Row="1" Background="#4A7A9E" Padding="12,8">
      <TextBlock x:Name="txtHeader" Foreground="White" FontWeight="Bold" FontSize="12"/>
    </Border>

    <!-- 2: stat cards -->
    <Grid Grid.Row="2" Margin="14,14,14,12">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <Border Grid.Column="0" Background="White" BorderBrush="#D3DCE5" BorderThickness="1"
              Padding="10,6" Margin="0,0,8,0">
        <StackPanel>
          <TextBlock Text="TOTAL" Style="{StaticResource CardLbl}"/>
          <TextBlock x:Name="txtTotal" Text="0" Style="{StaticResource CardVal}"
                     Foreground="#1F2937"/>
        </StackPanel>
      </Border>
      <Border Grid.Column="1" Background="White" BorderBrush="#D3DCE5" BorderThickness="1"
              Padding="10,6" Margin="4,0,4,0">
        <StackPanel>
          <TextBlock Text="SELECTED" Style="{StaticResource CardLbl}"/>
          <TextBlock x:Name="txtSelected" Text="0" Style="{StaticResource CardVal}"/>
        </StackPanel>
      </Border>
      <Border Grid.Column="2" Background="White" BorderBrush="#D3DCE5" BorderThickness="1"
              Padding="10,6" Margin="4,0,4,0">
        <StackPanel>
          <TextBlock Text="EDITORS" Style="{StaticResource CardLbl}"/>
          <TextBlock x:Name="txtEditors" Text="0" Style="{StaticResource CardVal}"/>
        </StackPanel>
      </Border>
      <Border Grid.Column="3" Background="White" BorderBrush="#D3DCE5" BorderThickness="1"
              Padding="10,6" Margin="8,0,0,0">
        <StackPanel>
          <TextBlock Text="FILTERS" Style="{StaticResource CardLbl}"/>
          <TextBlock x:Name="txtFilters" Text="None" Style="{StaticResource CardVal}"/>
        </StackPanel>
      </Border>
    </Grid>

    <!-- 3: body -->
    <Grid Grid.Row="3" Margin="14,0,14,10">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="190"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <!-- sidebar -->
      <Border Grid.Column="0" Background="#E9EEF4" BorderBrush="#C5D0DB"
              BorderThickness="1" Padding="14,6,14,10" Margin="0,0,12,0">
        <ScrollViewer VerticalScrollBarVisibility="Auto">
          <StackPanel>
            <TextBlock Text="SEARCH" Style="{StaticResource Lbl}"/>
            <TextBox x:Name="txtSearch"/>

            <TextBlock Text="SCOPE" Style="{StaticResource Lbl}"/>
            <ComboBox x:Name="cmbScope"/>

            <TextBlock Text="FILTER" Style="{StaticResource Lbl}" Margin="0,8,0,6"/>
            <ComboBox x:Name="cmbCat"/>

            <TextBlock Text="QUICK SELECT" Style="{StaticResource Lbl}"/>
            <Button x:Name="btnSelAll" Content="Select All" Style="{StaticResource BtnSide}"/>
            <Button x:Name="btnClrAll" Content="Clear All" Style="{StaticResource BtnSide}"/>

            <TextBlock Text="MORE FILTERS" Style="{StaticResource Lbl}"/>
            <TextBlock Text="Edited by:" Style="{StaticResource SubLbl}"/>
            <ComboBox x:Name="cmbEditor"/>
            <TextBlock Text="Workset:" Style="{StaticResource SubLbl}"/>
            <ComboBox x:Name="cmbWorkset"/>

            <Button x:Name="btnReset" Content="Reset Filters" Style="{StaticResource BtnSide}"
                    Margin="0,10,0,0"/>
          </StackPanel>
        </ScrollViewer>
      </Border>

      <!-- data grid -->
      <DataGrid x:Name="grid" Grid.Column="1"
                IsReadOnly="True" AutoGenerateColumns="True"
                CanUserAddRows="False" CanUserDeleteRows="False"
                SelectionMode="Extended" SelectionUnit="FullRow"
                HeadersVisibility="Column" GridLinesVisibility="Horizontal"
                HorizontalGridLinesBrush="#E4EAF0"
                Background="White" BorderBrush="#C5D0DB" BorderThickness="1"
                RowBackground="White" AlternatingRowBackground="#FAFBFD"
                AlternationCount="2" RowHeight="22"
                ColumnWidth="SizeToHeader"/>
    </Grid>

    <!-- 4: action buttons -->
    <StackPanel Grid.Row="4" Orientation="Horizontal" HorizontalAlignment="Right"
                Margin="14,0,14,10">
      <Button x:Name="btnExport" Content="Export CSV" Style="{StaticResource Btn}"/>
      <Button x:Name="btnRefresh" Content="Refresh" Style="{StaticResource Btn}"/>
      <Button x:Name="btnSelectRevit" Content="Select in Revit" Style="{StaticResource BtnPrimary}"
                MinWidth="120"/>
      <Button x:Name="btnHelp" Content="? Help" Style="{StaticResource Btn}"/>
      <Button x:Name="btnClose" Content="Close" Style="{StaticResource Btn}"/>
    </StackPanel>

    <!-- 5: footer -->
    <Border Grid.Row="5" Background="#4A7A9E" Padding="8,7">
      <TextBlock x:Name="txtFooter" Foreground="White" FontSize="10"
                 HorizontalAlignment="Center"/>
    </Border>
  </Grid>
</Window>
"""


# --- UI Controller ----------------------------------------------------------
class ElementsEditedByWindow(object):

    def __init__(self, doc, uidoc, initial_records, is_workshared, initial_scope):
        self.doc = doc
        self.uidoc = uidoc
        self.all_records = initial_records
        self.filtered_records = list(initial_records)
        self.is_workshared = is_workshared
        self.current_scope = initial_scope
        self._loading = True

        self.win = XamlReader.Parse(WINDOW_XAML)
        self._bind_controls()

        header = u"Elements Edited By {}".format(APP_VERSION)
        if not self.is_workshared:
            header += u"   |   Model is not workshared - ownership data unavailable"
        self.txt_header.Text = header
        self.txt_footer.Text = COPYRIGHT

        self.cmb_scope.Items.Add(u"Active View")
        self.cmb_scope.Items.Add(u"Selection")
        self.cmb_scope.SelectedIndex = 1 if self.current_scope == u"selection" else 0

        self._populate_filters()
        self._hook_events()

        self._loading = False
        self._apply_filters()

    def _bind_controls(self):
        f = self.win.FindName
        self.txt_header = f("txtHeader")
        self.txt_footer = f("txtFooter")
        self.txt_total = f("txtTotal")
        self.txt_selected = f("txtSelected")
        self.txt_editors = f("txtEditors")
        self.txt_filters = f("txtFilters")
        self.txt_search = f("txtSearch")
        self.cmb_scope = f("cmbScope")
        self.cmb_cat = f("cmbCat")
        self.cmb_editor = f("cmbEditor")
        self.cmb_workset = f("cmbWorkset")
        self.grid = f("grid")
        self.btn_sel_all = f("btnSelAll")
        self.btn_clr_all = f("btnClrAll")
        self.btn_reset = f("btnReset")
        self.btn_export = f("btnExport")
        self.btn_refresh = f("btnRefresh")
        self.btn_select_revit = f("btnSelectRevit")
        self.btn_help = f("btnHelp")
        self.btn_close = f("btnClose")

    def _hook_events(self):
        self.txt_search.TextChanged += self._on_filter_changed
        self.cmb_scope.SelectionChanged += self._on_scope_changed
        self.cmb_cat.SelectionChanged += self._on_filter_changed
        self.cmb_editor.SelectionChanged += self._on_filter_changed
        self.cmb_workset.SelectionChanged += self._on_filter_changed
        self.grid.SelectionChanged += self._on_grid_selection_changed
        self.grid.MouseDoubleClick += self._on_grid_double_click
        self.btn_sel_all.Click += self._on_select_all
        self.btn_clr_all.Click += self._on_clear_all
        self.btn_reset.Click += self._on_reset_filters
        self.btn_export.Click += self._on_export_csv
        self.btn_refresh.Click += self._on_refresh_data
        self.btn_select_revit.Click += self._on_select_in_revit
        self.btn_help.Click += self._on_help
        self.btn_close.Click += self._on_close

    def show(self):
        self.win.ShowDialog()

    # -- Filters --
    def _populate_filters(self):
        u"""Extract unique values from all records to fill dropdown filters."""
        prev = self._loading
        self._loading = True

        editors = set()
        worksets = set()
        categories = set()
        for r in self.all_records:
            if r.last_changed_by and r.last_changed_by != u"(Not Workshared)":
                editors.add(r.last_changed_by)
            if r.owner and r.owner != u"(Not Workshared)":
                editors.add(r.owner)
            if r.workset_name and r.workset_name != u"(None)":
                worksets.add(r.workset_name)
            if r.category_name:
                categories.add(r.category_name)

        for combo, first, values in (
            (self.cmb_editor, ALL_EDITORS, editors),
            (self.cmb_workset, ALL_WORKSETS, worksets),
            (self.cmb_cat, ALL_CATS, categories),
        ):
            combo.Items.Clear()
            combo.Items.Add(first)
            for v in sorted(values):
                combo.Items.Add(v)
            combo.SelectedIndex = 0

        self._loading = prev

    def _apply_filters(self):
        u"""Filter all_records based on search box and combo filters."""
        if self._loading:
            return
        query = (self.txt_search.Text or u"").strip().lower()
        sel_editor = self.cmb_editor.SelectedItem
        sel_workset = self.cmb_workset.SelectedItem
        sel_cat = self.cmb_cat.SelectedItem

        filtered = []
        for r in self.all_records:
            if sel_editor and sel_editor != ALL_EDITORS:
                if r.last_changed_by != sel_editor and r.owner != sel_editor:
                    continue
            if sel_workset and sel_workset != ALL_WORKSETS:
                if r.workset_name != sel_workset:
                    continue
            if sel_cat and sel_cat != ALL_CATS:
                if r.category_name != sel_cat:
                    continue
            if query:
                haystack = u" ".join([
                    unicode(r.eid_val), r.category_name, r.family_name,
                    r.type_name, r.owner, r.last_changed_by,
                    r.creator, r.workset_name
                ]).lower()
                if query not in haystack:
                    continue
            filtered.append(r)

        self.filtered_records = filtered
        self._refresh_table()

    def _active_filters_text(self):
        names = []
        if (self.txt_search.Text or u"").strip():
            names.append(u"Search")
        if self.cmb_cat.SelectedItem not in (None, ALL_CATS):
            names.append(u"Category")
        if self.cmb_editor.SelectedItem not in (None, ALL_EDITORS):
            names.append(u"Editor")
        if self.cmb_workset.SelectedItem not in (None, ALL_WORKSETS):
            names.append(u"Workset")
        return u", ".join(names) if names else u"None"

    # -- Table --
    def _refresh_table(self):
        u"""Rebuild the DataTable bound to the grid."""
        dt = DataTable(u"Elements")
        t_int = clr.GetClrType(System.Int64)
        t_str = clr.GetClrType(System.String)
        dt.Columns.Add(COL_ID, t_int)
        for name in (COL_CAT, COL_FAMTYPE, COL_OWNER, COL_LAST, COL_CREATOR, COL_WORKSET):
            dt.Columns.Add(name, t_str)

        for r in self.filtered_records:
            dt.Rows.Add(Array[object]([
                System.Int64(r.eid_val),
                r.category_name,
                r.display_name,
                r.owner or u"-",
                r.last_changed_by or u"-",
                r.creator or u"-",
                r.workset_name or u"-",
            ]))

        self.grid.ItemsSource = dt.DefaultView
        self._update_stats()

    def _update_stats(self):
        editors = set()
        for r in self.filtered_records:
            user = r.last_changed_by or r.owner
            if user and user not in (u"-", u"(Not Workshared)"):
                editors.add(user)
        self.txt_total.Text = str(len(self.filtered_records))
        self.txt_editors.Text = str(len(editors))
        self.txt_filters.Text = self._active_filters_text()
        self.txt_selected.Text = str(self.grid.SelectedItems.Count)

    def _selected_ids(self):
        ids = []
        for item in self.grid.SelectedItems:
            try:
                ids.append(int(item[COL_ID]))
            except Exception:
                pass
        return ids

    # -- Event Handlers --
    def _on_filter_changed(self, sender, args):
        self._apply_filters()

    def _on_grid_selection_changed(self, sender, args):
        self.txt_selected.Text = str(self.grid.SelectedItems.Count)

    def _on_grid_double_click(self, sender, args):
        ids = self._selected_ids()
        if ids:
            self._select_in_revit(ids[:1])

    def _on_select_all(self, sender, args):
        self.grid.SelectAll()

    def _on_clear_all(self, sender, args):
        self.grid.UnselectAll()

    def _on_reset_filters(self, sender, args):
        self._loading = True
        self.txt_search.Text = u""
        self.cmb_cat.SelectedIndex = 0
        self.cmb_editor.SelectedIndex = 0
        self.cmb_workset.SelectedIndex = 0
        self._loading = False
        self._apply_filters()

    def _on_scope_changed(self, sender, args):
        if self._loading:
            return
        selected_scope = u"selection" if self.cmb_scope.SelectedIndex == 1 else u"view"
        if selected_scope != self.current_scope:
            self.current_scope = selected_scope
            self._reload_records()

    def _on_refresh_data(self, sender, args):
        self._reload_records()

    def _reload_records(self):
        try:
            records, is_workshared = collect_elements_data(
                self.doc, self.uidoc, self.current_scope)
            self.all_records = records
            self.is_workshared = is_workshared
            self._loading = True
            self._populate_filters()
            self._loading = False
            self._apply_filters()
        except Exception as ex:
            self._loading = False
            err = u"Failed to refresh elements data:\n{}".format(ex)
            log_msg(err)
            forms.alert(err, title=APP_TITLE)

    def _select_in_revit(self, int_ids):
        try:
            id_list = NetList[ElementId]()
            for v in int_ids:
                el = self.doc.GetElement(make_element_id(v))
                if el and el.IsValidObject:
                    id_list.Add(el.Id)
            if id_list.Count == 0:
                forms.alert(u"Element(s) no longer valid in model.", title=APP_TITLE)
                return
            self.uidoc.Selection.SetElementIds(id_list)
            self.uidoc.ShowElements(id_list)
        except Exception as ex:
            err = u"Error selecting elements:\n{}".format(ex)
            log_msg(err)
            forms.alert(err, title=APP_TITLE)

    def _on_select_in_revit(self, sender, args):
        ids = self._selected_ids()
        if not ids:
            ids = [r.eid_val for r in self.filtered_records]
        if not ids:
            forms.alert(u"No elements to select.", title=APP_TITLE)
            return
        self._select_in_revit(ids)

    def _on_help(self, sender, args):
        forms.alert(
            u"Elements Edited By {}\n\n"
            u"- Scope: inspect the Active View or the current Selection.\n"
            u"- Search / Filter / More Filters: narrow the list.\n"
            u"- Click a column header to sort.\n"
            u"- Ctrl/Shift + click to multi-select rows; double-click to zoom to an element.\n"
            u"- Select in Revit: selects highlighted rows (or all filtered rows if none).\n"
            u"- Export CSV: exports the filtered list.".format(APP_VERSION),
            title=APP_TITLE
        )

    def _on_close(self, sender, args):
        self.win.Close()

    def _on_export_csv(self, sender, args):
        u"""Export current filtered table rows to CSV."""
        if not self.filtered_records:
            forms.alert(u"No records to export.", title=APP_TITLE)
            return

        sfd = SaveFileDialog()
        sfd.Filter = u"CSV File (*.csv)|*.csv|All Files (*.*)|*.*"
        sfd.FileName = u"Elements_Edited_By_Report.csv"
        sfd.Title = u"Export Elements Edited By Report to CSV"

        if sfd.ShowDialog() != DialogResult.OK:
            return

        csv_path = sfd.FileName
        try:
            with open(csv_path, "wb") as f:
                f.write(b"\xef\xbb\xbf")  # UTF-8 BOM for Excel
                writer = csv.writer(f)
                writer.writerow([
                    "Element ID", "Category", "Family", "Type",
                    "Edited By (Owner)", "Last Changed By", "Created By", "Workset"
                ])
                for r in self.filtered_records:
                    writer.writerow([
                        str(r.eid_val),
                        r.category_name.encode("utf-8"),
                        r.family_name.encode("utf-8"),
                        r.type_name.encode("utf-8"),
                        r.owner.encode("utf-8"),
                        r.last_changed_by.encode("utf-8"),
                        r.creator.encode("utf-8"),
                        r.workset_name.encode("utf-8")
                    ])

            forms.alert(
                u"Successfully exported {} element records to:\n{}".format(
                    len(self.filtered_records), csv_path
                ),
                title=APP_TITLE
            )
        except Exception as ex:
            err = u"Failed to export CSV:\n{}".format(ex)
            log_msg(err)
            forms.alert(err, title=APP_TITLE)


# --- Main Entry Point -------------------------------------------------------
def main():
    try:
        if not doc:
            forms.alert(u"No active Revit document found.", title=APP_TITLE, exitscript=True)

        sel_ids = uidoc.Selection.GetElementIds()
        initial_scope = u"selection" if sel_ids.Count > 0 else u"view"

        records, is_workshared = collect_elements_data(doc, uidoc, initial_scope)

        if not records:
            msg = (u"No model elements found in the current selection."
                   if initial_scope == u"selection"
                   else u"No model elements found in the active view.")
            forms.alert(msg, title=APP_TITLE, exitscript=True)

        window = ElementsEditedByWindow(doc, uidoc, records, is_workshared, initial_scope)
        window.show()

    except Exception as ex:
        err = u"Unhandled exception in Elements Edited By:\n{}\n\nTraceback:\n{}".format(
            ex, traceback.format_exc()
        )
        log_msg(err)
        forms.alert(u"An error occurred. Check log in %TEMP%.\n\n{}".format(ex), title=APP_TITLE)


if __name__ == "__main__":
    main()
