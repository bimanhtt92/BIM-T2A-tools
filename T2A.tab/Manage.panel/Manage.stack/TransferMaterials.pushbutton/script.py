# -*- coding: utf-8 -*-
__title__ = "Transfer\nMaterials"
__doc__ = "Pick materials from another project (open in Revit or a .rvt file) and copy them into the current project."
__author__ = "pyRevit tool"

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")

from System.Collections.Generic import List
from System.Windows import Visibility, Thickness
from System.Windows.Controls import CheckBox, StackPanel, TextBlock, Orientation
from System.Windows.Shapes import Rectangle
from System.Windows.Media import SolidColorBrush
from System.Windows.Media import Color as WColor
from pyrevit import revit, DB, forms, script

doc = revit.doc
app = revit.HOST_APP.app
output = script.get_output()

TOOL_VERSION = "v1.0.0"
FOOTER_TEXT = "(c) 2026 Tran The Anh - All Rights Reserved"

XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Material Transfer" Width="762" Height="787" MinWidth="700" MinHeight="650"
        WindowStartupLocation="CenterScreen" Background="#EEF1F5"
        FontFamily="Segoe UI" FontSize="12" Foreground="#222222"
        Closed="on_closed">
  <Window.Resources>
    <Style x:Key="Btn" TargetType="Button">
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="Background" Value="#4A7BA6"/>
      <Setter Property="Padding" Value="14,8"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}" CornerRadius="2"
                    Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#3A678F"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Background" Value="#BFCBD8"/>
                <Setter Property="Foreground" Value="#EEF2F6"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Caption" TargetType="TextBlock">
      <Setter Property="FontSize" Value="10"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#556070"/>
    </Style>
    <Style x:Key="Section" TargetType="TextBlock">
      <Setter Property="FontSize" Value="10.5"/>
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="Foreground" Value="#222222"/>
      <Setter Property="Margin" Value="0,0,0,8"/>
    </Style>
  </Window.Resources>

  <Grid>
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="92"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <!-- Title -->
    <TextBlock Grid.Row="0" Text="Material Transfer" FontSize="20" FontWeight="Bold"
               Foreground="#B7C8DC" Margin="14,10,14,8"/>

    <!-- Header bar -->
    <Border Grid.Row="1" Background="#4A7BA6" Padding="14,9">
      <TextBlock Foreground="White" FontWeight="SemiBold" FontSize="12.5"
                 x:Name="txt_header"/>
    </Border>

    <!-- Stat boxes -->
    <Grid Grid.Row="2" Margin="14,12,14,12">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="170"/>
        <ColumnDefinition Width="10"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>
      <Border Grid.Column="0" Background="White" BorderBrush="#D5DCE4" BorderThickness="1" Padding="10,8">
        <StackPanel>
          <TextBlock Text="SELECTED MATERIALS" Style="{StaticResource Caption}"/>
          <TextBlock x:Name="txt_selected" Text="0" FontSize="20" FontWeight="Bold"/>
        </StackPanel>
      </Border>
      <Border Grid.Column="2" Background="White" BorderBrush="#D5DCE4" BorderThickness="1" Padding="10,8">
        <StackPanel>
          <TextBlock Text="SOURCE PROJECT" Style="{StaticResource Caption}"/>
          <TextBlock x:Name="txt_source" Text="None" FontSize="16" FontWeight="Bold"
                     Foreground="#7F96AD" TextTrimming="CharacterEllipsis"/>
        </StackPanel>
      </Border>
    </Grid>

    <!-- Main area -->
    <Grid Grid.Row="3" Margin="14,0,14,10">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="190"/>
        <ColumnDefinition Width="12"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <!-- Left panel -->
      <Border Grid.Column="0" Background="White" BorderBrush="#D5DCE4" BorderThickness="1" Padding="12,14">
        <ScrollViewer VerticalScrollBarVisibility="Auto">
          <StackPanel>
            <TextBlock Text="SOURCE PROJECT" Style="{StaticResource Section}"/>
            <RadioButton x:Name="rb_open" GroupName="src" IsChecked="True" Margin="0,0,0,4"
                         Checked="on_mode_changed">
              <TextBlock Text="Open project in Revit" TextWrapping="Wrap"/>
            </RadioButton>
            <ComboBox x:Name="cb_open" Margin="18,0,0,8"/>
            <RadioButton x:Name="rb_browse" GroupName="src" Margin="0,0,0,4" Checked="on_mode_changed">
              <TextBlock Text="Browse .rvt file" TextWrapping="Wrap"/>
            </RadioButton>
            <TextBox x:Name="txt_path" IsReadOnly="True" Margin="18,0,0,4" Padding="2,3"
                     Background="#F4F6F8"/>
            <Button x:Name="btn_browse" Content="Browse..." Style="{StaticResource Btn}"
                    Margin="18,0,0,14" Padding="8,4" Click="on_browse"/>
            <Button x:Name="btn_load" Content="Load Materials" Style="{StaticResource Btn}"
                    Height="36" Click="on_load_materials"/>

            <TextBlock Text="SHOW" Style="{StaticResource Section}" Margin="0,18,0,8"/>
            <RadioButton x:Name="f_all" GroupName="flt" IsChecked="True" Content="All materials"
                         Margin="0,0,0,6" Checked="on_filter_changed"/>
            <RadioButton x:Name="f_new" GroupName="flt" Content="Only new (not in this project)"
                         Margin="0,0,0,6" Checked="on_filter_changed"/>
            <RadioButton x:Name="f_exist" GroupName="flt" Content="Only already in this project"
                         Margin="0,0,0,6" Checked="on_filter_changed"/>
          </StackPanel>
        </ScrollViewer>
      </Border>

      <!-- Right panel -->
      <TabControl Grid.Column="2" Padding="14,12">
        <TabItem Header="Materials" Padding="14,4">
          <Grid>
            <Grid.RowDefinitions>
              <RowDefinition Height="Auto"/>
              <RowDefinition Height="Auto"/>
              <RowDefinition Height="*"/>
            </Grid.RowDefinitions>
            <TextBlock Grid.Row="0" Text="Tick MATERIALS to copy into this project"
                       FontSize="13" FontWeight="Bold" Foreground="#4A7BA6" Margin="0,0,0,10"/>
            <Grid Grid.Row="1" Margin="0,0,0,8">
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="Auto"/>
                <ColumnDefinition Width="Auto"/>
              </Grid.ColumnDefinitions>
              <TextBox x:Name="txt_search" Grid.Column="0" Padding="4,5" VerticalContentAlignment="Center"
                       TextChanged="on_search_changed" ToolTip="Search by name or class"/>
              <Button Grid.Column="1" Content="Select all" Style="{StaticResource Btn}"
                      Margin="8,0,0,0" Padding="10,5" Click="on_select_all"/>
              <Button Grid.Column="2" Content="Clear" Style="{StaticResource Btn}"
                      Margin="6,0,0,0" Padding="10,5" Click="on_select_none"/>
            </Grid>
            <Border Grid.Row="2" BorderBrush="#D5DCE4" BorderThickness="1" Background="White">
              <ScrollViewer VerticalScrollBarVisibility="Auto">
                <StackPanel x:Name="sp_mats" Margin="4"/>
              </ScrollViewer>
            </Border>
          </Grid>
        </TabItem>

        <TabItem Header="Options" Padding="14,4">
          <StackPanel>
            <TextBlock Text="Transfer options" FontSize="13" FontWeight="Bold"
                       Foreground="#4A7BA6" Margin="0,0,0,12"/>
            <TextBlock Text="If a material with the same name already exists in this project"
                       FontWeight="SemiBold" Margin="0,0,0,6"/>
            <RadioButton x:Name="rb_skip" GroupName="dup" IsChecked="True" Margin="0,0,0,6"
                         Content="Skip it (keep the existing material)"/>
            <RadioButton x:Name="rb_copy" GroupName="dup" Margin="0,0,0,6"
                         Content="Copy anyway (Revit renames it, e.g. 'Name 1')"/>
            <TextBlock TextWrapping="Wrap" Foreground="#6B7785" FontSize="11" Margin="0,10,0,0"
                       Text="Appearance, physical and thermal assets are copied together with each material. Materials are copied one by one, so a failure on one does not affect the others. The whole run can be undone with a single Undo."/>
          </StackPanel>
        </TabItem>
      </TabControl>
    </Grid>

    <!-- Log -->
    <TextBox Grid.Row="4" x:Name="txt_log" Margin="14,0,14,10" IsReadOnly="True"
             TextWrapping="Wrap" VerticalScrollBarVisibility="Auto" Padding="4"
             FontFamily="Consolas" FontSize="11.5" Background="White" BorderBrush="#D5DCE4"/>

    <!-- Buttons -->
    <StackPanel Grid.Row="5" Orientation="Horizontal" HorizontalAlignment="Right" Margin="14,0,14,12">
      <Button x:Name="btn_refresh" Content="Refresh" Style="{StaticResource Btn}"
              Width="104" Margin="0,0,10,0" Click="on_refresh"/>
      <Button x:Name="btn_transfer" Content="Transfer MATERIALS" Style="{StaticResource Btn}"
              Width="150" Margin="0,0,10,0" IsEnabled="False" Click="on_transfer"/>
      <Button x:Name="btn_close" Content="Close" Style="{StaticResource Btn}"
              Width="92" Click="on_close"/>
    </StackPanel>

    <!-- Footer -->
    <Border Grid.Row="6" Background="#4A7BA6" Padding="6">
      <TextBlock x:Name="txt_footer" Foreground="White" HorizontalAlignment="Center" FontSize="11"/>
    </Border>
  </Grid>
</Window>
"""


def _brush(r, g, b):
    return SolidColorBrush(WColor.FromRgb(r, g, b))


class TransferWindow(forms.WPFWindow):
    def __init__(self):
        self._ready = False
        self.src = None
        self.opened = None      # document opened by this tool (closed on exit)
        self.open_docs = []
        self.entries = []
        self.dst_names = set()
        forms.WPFWindow.__init__(self, XAML, literal_string=True)
        self.txt_header.Text = u"Material Transfer {}  -  Copy materials from another project".format(TOOL_VERSION)
        self.txt_footer.Text = FOOTER_TEXT
        self.log(u"Pick a source project, Load Materials, tick the ones you need, then Transfer.")
        self.refresh_open_docs()
        self._ready = True
        self.on_mode_changed(None, None)
        self.update_state()

    # ---------- helpers ----------
    def log(self, msg):
        self.txt_log.AppendText(u"{}\r\n".format(msg))
        self.txt_log.ScrollToEnd()

    def refresh_open_docs(self):
        self.open_docs = []
        self.cb_open.Items.Clear()
        for d in app.Documents:
            if d.IsLinked or d.IsFamilyDocument or d.Equals(doc):
                continue
            self.open_docs.append(d)
            self.cb_open.Items.Add(d.Title)
        if self.open_docs:
            self.cb_open.SelectedIndex = 0

    def close_tool_doc(self):
        if self.opened is not None:
            try:
                self.opened.Close(False)
            except Exception:
                pass
            self.opened = None

    def current_dst_names(self):
        return set(m.Name for m in DB.FilteredElementCollector(doc).OfClass(DB.Material))

    def checked_entries(self):
        return [e for e in self.entries if bool(e["cb"].IsChecked)]

    def update_state(self):
        n = len(self.checked_entries())
        self.txt_selected.Text = str(n)
        if self.src is not None:
            try:
                self.txt_source.Text = u"{}   ({} materials)".format(self.src.Title, len(self.entries))
                self.txt_source.Foreground = _brush(0x22, 0x22, 0x22)
            except Exception:
                pass
        else:
            self.txt_source.Text = "None"
            self.txt_source.Foreground = _brush(0x7F, 0x96, 0xAD)
        self.btn_transfer.IsEnabled = (n > 0 and self.src is not None)

    # ---------- list building / filtering ----------
    def build_list(self):
        self.sp_mats.Children.Clear()
        self.entries = []
        self.dst_names = self.current_dst_names()
        mats = sorted(DB.FilteredElementCollector(self.src).OfClass(DB.Material),
                      key=lambda m: m.Name.lower())
        for m in mats:
            cb = CheckBox()
            cb.Margin = Thickness(4, 3, 4, 3)
            sp = StackPanel()
            sp.Orientation = Orientation.Horizontal

            swatch = Rectangle()
            swatch.Width = 14
            swatch.Height = 14
            swatch.Margin = Thickness(0, 0, 8, 0)
            swatch.Stroke = _brush(0xA0, 0xA8, 0xB2)
            swatch.StrokeThickness = 0.8
            try:
                c = m.Color
                if c is not None and c.IsValid:
                    swatch.Fill = _brush(c.Red, c.Green, c.Blue)
                else:
                    swatch.Fill = _brush(0xFF, 0xFF, 0xFF)
            except Exception:
                swatch.Fill = _brush(0xFF, 0xFF, 0xFF)
            sp.Children.Add(swatch)

            name_tb = TextBlock()
            name_tb.Text = m.Name
            sp.Children.Add(name_tb)

            cls_tb = TextBlock()
            cls_tb.Text = u"   [{}]".format(m.MaterialClass) if m.MaterialClass else u""
            cls_tb.Foreground = _brush(0x6B, 0x77, 0x85)
            sp.Children.Add(cls_tb)

            tag_tb = TextBlock()
            tag_tb.Margin = Thickness(8, 0, 0, 0)
            tag_tb.Foreground = _brush(0xC0, 0x7A, 0x1E)
            tag_tb.FontSize = 11
            sp.Children.Add(tag_tb)

            cb.Content = sp
            cb.Checked += self.on_check
            cb.Unchecked += self.on_check
            self.sp_mats.Children.Add(cb)

            self.entries.append({
                "mat": m, "name": m.Name, "cls": m.MaterialClass or u"",
                "cb": cb, "tag": tag_tb,
                "exists": m.Name in self.dst_names})
        self.refresh_tags()
        self.apply_filter()

    def refresh_tags(self):
        for e in self.entries:
            e["exists"] = e["name"] in self.dst_names
            e["tag"].Text = u"(already in this project)" if e["exists"] else u""

    def apply_filter(self):
        text = (self.txt_search.Text or u"").strip().lower()
        for e in self.entries:
            ok = True
            if text and text not in e["name"].lower() and text not in e["cls"].lower():
                ok = False
            if self.f_new.IsChecked and e["exists"]:
                ok = False
            if self.f_exist.IsChecked and not e["exists"]:
                ok = False
            e["cb"].Visibility = Visibility.Visible if ok else Visibility.Collapsed

    # ---------- event handlers ----------
    def on_mode_changed(self, sender, args):
        if not self._ready:
            return
        browse = bool(self.rb_browse.IsChecked)
        self.cb_open.IsEnabled = not browse
        self.btn_browse.IsEnabled = browse
        self.txt_path.IsEnabled = browse

    def on_filter_changed(self, sender, args):
        if getattr(self, "_ready", False):
            self.apply_filter()

    def on_search_changed(self, sender, args):
        if getattr(self, "_ready", False):
            self.apply_filter()

    def on_check(self, sender, args):
        self.update_state()

    def on_select_all(self, sender, args):
        for e in self.entries:
            if e["cb"].Visibility == Visibility.Visible:
                e["cb"].IsChecked = True
        self.update_state()

    def on_select_none(self, sender, args):
        for e in self.entries:
            e["cb"].IsChecked = False
        self.update_state()

    def on_browse(self, sender, args):
        path = forms.pick_file(file_ext="rvt")
        if path:
            self.txt_path.Text = path

    def on_refresh(self, sender, args):
        self.refresh_open_docs()
        if self.src is not None:
            try:
                self.build_list()
                self.log(u"Refreshed: {} materials in source.".format(len(self.entries)))
            except Exception as ex:
                self.log(u"Source is no longer available: {}".format(ex))
                self.src = None
                self.entries = []
                self.sp_mats.Children.Clear()
        self.update_state()

    def on_load_materials(self, sender, args):
        new_src = None
        if self.rb_browse.IsChecked:
            path = self.txt_path.Text
            if not path:
                self.log(u"Choose a .rvt file first (Browse...).")
                return
            self.close_tool_doc()
            self.log(u"Opening {} ... please wait.".format(path))
            try:
                mp = DB.ModelPathUtils.ConvertUserVisiblePathToModelPath(path)
                opts = DB.OpenOptions()
                opts.DetachFromCentralOption = DB.DetachFromCentralOption.DetachAndPreserveWorksets
                opts.Audit = False
                self.opened = app.OpenDocumentFile(mp, opts)
                new_src = self.opened
            except Exception as ex:
                self.log(u"ERROR: cannot open file: {}".format(ex))
                return
        else:
            idx = self.cb_open.SelectedIndex
            if idx < 0 or idx >= len(self.open_docs):
                self.log(u"No other project is open in Revit. Open one, press Refresh, or use Browse .rvt file.")
                return
            self.close_tool_doc()
            new_src = self.open_docs[idx]

        self.src = new_src
        try:
            self.build_list()
        except Exception as ex:
            self.log(u"ERROR: cannot read materials: {}".format(ex))
            self.src = None
            self.entries = []
            self.update_state()
            return
        self.log(u"Loaded {} materials from '{}'.".format(len(self.entries), self.src.Title))
        self.update_state()

    def on_transfer(self, sender, args):
        chosen = self.checked_entries()
        if not chosen or self.src is None:
            return
        copy_dups = bool(self.rb_copy.IsChecked)
        names = self.current_dst_names()
        ok, skipped, failed = [], [], []

        tg = DB.TransactionGroup(doc, "Transfer Materials")
        tg.Start()
        try:
            for e in chosen:
                m = e["mat"]
                if (m.Name in names) and not copy_dups:
                    skipped.append(m.Name)
                    continue
                ids = List[DB.ElementId]()
                ids.Add(m.Id)
                t = DB.Transaction(doc, "Copy material: {}".format(m.Name))
                try:
                    t.Start()
                    DB.ElementTransformUtils.CopyElements(
                        self.src, ids, doc, DB.Transform.Identity, DB.CopyPasteOptions())
                    t.Commit()
                    ok.append(m.Name)
                    names.add(m.Name)
                    e["cb"].IsChecked = False
                except Exception as ex:
                    if t.HasStarted() and not t.HasEnded():
                        t.RollBack()
                    failed.append((m.Name, str(ex)))
            tg.Assimilate()
        except Exception as ex:
            tg.RollBack()
            self.log(u"ERROR: transfer aborted: {}".format(ex))
            return

        self.log(u"---- Transfer finished ----")
        self.log(u"OK: {}   Skipped: {}   Errors: {}".format(len(ok), len(skipped), len(failed)))
        for n in ok:
            self.log(u"  + {}".format(n))
        for n in skipped:
            self.log(u"  = skipped (already exists): {}".format(n))
        for n, ex in failed:
            self.log(u"  ! {} -> {}".format(n, ex))

        self.dst_names = self.current_dst_names()
        self.refresh_tags()
        self.apply_filter()
        self.update_state()

    def on_close(self, sender, args):
        self.Close()

    def on_closed(self, sender, args):
        self.close_tool_doc()


TransferWindow().ShowDialog()
