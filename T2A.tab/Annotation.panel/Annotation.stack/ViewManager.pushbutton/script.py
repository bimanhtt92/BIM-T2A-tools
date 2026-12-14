# -*- coding: utf-8 -*-
__title__ = "View\nManager"
__author__ = "Tran The Anh"
__doc__ = "Quan ly view: loc, doi ten hang loat, danh so thu tu, nhan doi, xoa, xuat Excel."

import io
import re
import traceback
import clr
clr.AddReference("System.Windows.Forms")
clr.AddReference("System.Data")
from System.Data import DataTable
from pyrevit import revit, DB, forms, script

doc = revit.doc

SKIP_TYPES = tuple(getattr(DB.ViewType, n) for n in
                   ("ProjectBrowser", "SystemBrowser", "Internal", "Undefined")
                   if hasattr(DB.ViewType, n))


def eid(element_id):
    """ElementId -> int (tuong thich Revit cu va Revit 2024+/2026)."""
    try:
        return int(element_id.Value)
    except AttributeError:
        return element_id.IntegerValue


def safe(fn):
    """Bat loi trong event handler va hien thi thay vi im lang."""
    def wrapper(self, *args):
        try:
            return fn(self, *args)
        except Exception:
            forms.alert(traceback.format_exc(), title="View Manager - Error")
    return wrapper


def make_view(cols, records):
    """Tao DataView (bind duoc o moi engine) tu danh sach tuple string."""
    dt = DataTable("t")
    for c in cols:
        dt.Columns.Add(c)
    for rec in records:
        r = dt.NewRow()
        for c, v in zip(cols, rec):
            r[c] = u"" if v is None else u"{}".format(v)
        dt.Rows.Add(r)
    return dt.DefaultView


PREVIEW_COLS = ["Idx", "Old", "New", "Status"]


def preview_view(rows):
    return make_view(PREVIEW_COLS, [(p.Idx, p.Old, p.New, p.Status) for p in rows])


ROW_COLS = ["Idx", "ViewName", "ViewType", "Level", "Template", "Scale",
            "DetailLevel", "TitleOnSheet", "Sheet"]


# ----------------------------------------------------------------- XAML (embedded)
UI_XAML = u"""<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="View Manager" Width="1180" Height="780" MinWidth="960" MinHeight="600"
        WindowStartupLocation="CenterScreen" Background="#F0F4F8"
        FontFamily="Segoe UI" FontSize="12" >
    <Window.Resources>
        <Style x:Key="Btn" TargetType="Button">
            <Setter Property="Background" Value="#AEC6CF"/>
            <Setter Property="Foreground" Value="#1F2937"/>
            <Setter Property="Height" Value="32"/>
            <Setter Property="MinWidth" Value="92"/>
            <Setter Property="Margin" Value="4,0"/>
            <Setter Property="Cursor" Value="Hand"/>
            <Setter Property="Template">
                <Setter.Value>
                    <ControlTemplate TargetType="Button">
                        <Border x:Name="bd" Background="{TemplateBinding Background}" CornerRadius="3" Padding="12,0">
                            <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
                        </Border>
                        <ControlTemplate.Triggers>
                            <Trigger Property="IsMouseOver" Value="True">
                                <Setter TargetName="bd" Property="Opacity" Value="0.82"/>
                            </Trigger>
                            <Trigger Property="IsEnabled" Value="False">
                                <Setter TargetName="bd" Property="Opacity" Value="0.4"/>
                            </Trigger>
                        </ControlTemplate.Triggers>
                    </ControlTemplate>
                </Setter.Value>
            </Setter>
        </Style>
        <Style x:Key="Lbl" TargetType="TextBlock">
            <Setter Property="FontWeight" Value="Bold"/>
            <Setter Property="FontSize" Value="10"/>
            <Setter Property="Foreground" Value="#1F2937"/>
            <Setter Property="Margin" Value="0,12,0,4"/>
        </Style>
        <Style x:Key="CardLbl" TargetType="TextBlock">
            <Setter Property="FontSize" Value="9"/>
            <Setter Property="Foreground" Value="#5B6B7C"/>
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

        <!-- Title -->
        <StackPanel Grid.Row="0" Orientation="Horizontal" Margin="22,8,0,4">
            <TextBlock Text="View Manager" FontSize="18" Foreground="#AEC6CF"/>
        </StackPanel>

        <!-- Header bar -->
        <Border Grid.Row="1" Background="#4A7B9D" Height="34">
            <StackPanel Orientation="Horizontal" Margin="20,0" VerticalAlignment="Center">
                <TextBlock Text="View Manager v1.0.0" FontWeight="Bold" Foreground="White" FontSize="12"/>
            </StackPanel>
        </Border>

        <!-- Cards -->
        <UniformGrid Grid.Row="2" Columns="4" Margin="12,12,12,0">
            <Border Background="White" BorderBrush="#C5D3DE" BorderThickness="1" Padding="10,3" Margin="0,0,6,0">
                <StackPanel>
                    <TextBlock Text="TOTAL" Style="{StaticResource CardLbl}"/>
                    <TextBlock x:Name="tbTotal" Text="0" FontSize="15" FontWeight="Bold" Foreground="#1F2937"/>
                </StackPanel>
            </Border>
            <Border Background="White" BorderBrush="#C5D3DE" BorderThickness="1" Padding="10,3" Margin="6,0">
                <StackPanel>
                    <TextBlock Text="SELECTED" Style="{StaticResource CardLbl}"/>
                    <TextBlock x:Name="tbSelected" Text="0" FontSize="15" FontWeight="Bold" Foreground="#4A7B9D"/>
                </StackPanel>
            </Border>
            <Border Background="White" BorderBrush="#C5D3DE" BorderThickness="1" Padding="10,3" Margin="6,0">
                <StackPanel>
                    <TextBlock Text="CATEGORIES" Style="{StaticResource CardLbl}"/>
                    <TextBlock x:Name="tbCategories" Text="0" FontSize="15" FontWeight="Bold" Foreground="#4A7B9D"/>
                </StackPanel>
            </Border>
            <Border Background="White" BorderBrush="#C5D3DE" BorderThickness="1" Padding="10,3" Margin="6,0,0,0">
                <StackPanel>
                    <TextBlock Text="FILTERS" Style="{StaticResource CardLbl}"/>
                    <TextBlock x:Name="tbFilters" Text="None" FontSize="15" FontWeight="Bold" Foreground="#8A98A8"/>
                </StackPanel>
            </Border>
        </UniformGrid>

        <!-- Body -->
        <Grid Grid.Row="3" Margin="12">
            <Grid.ColumnDefinitions>
                <ColumnDefinition Width="190"/>
                <ColumnDefinition Width="*"/>
            </Grid.ColumnDefinitions>

            <Border Grid.Column="0" Background="#E6EDF3" BorderBrush="#C5D3DE" BorderThickness="1" Padding="12,4,12,12" Margin="0,0,10,0">
                <StackPanel>
                    <TextBlock Text="SEARCH" Style="{StaticResource Lbl}"/>
                    <TextBox x:Name="tbSearch" Height="26" VerticalContentAlignment="Center" TextChanged="filter_changed"/>

                    <TextBlock Text="FILTER" Style="{StaticResource Lbl}"/>
                    <ComboBox x:Name="cbType" Height="26" SelectionChanged="filter_changed"/>

                    <TextBlock Text="QUICK SELECT" Style="{StaticResource Lbl}"/>
                    <Button Content="Select All" Style="{StaticResource Btn}" Margin="0,0,0,6" Click="btn_select_all" Background="#DCE6EE"/>
                    <Button Content="Clear All" Style="{StaticResource Btn}" Margin="0" Click="btn_clear_all" Background="#DCE6EE"/>

                    <TextBlock Text="MORE FILTERS" Style="{StaticResource Lbl}"/>
                    <TextBlock Text="Has Template:" FontSize="10" Margin="0,0,0,2"/>
                    <ComboBox x:Name="cbTemplate" Height="26" SelectedIndex="0" SelectionChanged="filter_changed">
                        <ComboBoxItem Content="All Views"/>
                        <ComboBoxItem Content="With Template"/>
                        <ComboBoxItem Content="Without Template"/>
                    </ComboBox>
                    <TextBlock Text="On Sheets:" FontSize="10" Margin="0,8,0,2"/>
                    <ComboBox x:Name="cbSheets" Height="26" SelectedIndex="0" SelectionChanged="filter_changed">
                        <ComboBoxItem Content="All Views"/>
                        <ComboBoxItem Content="On Sheets"/>
                        <ComboBoxItem Content="Not on Sheets"/>
                    </ComboBox>
                </StackPanel>
            </Border>

            <Border Grid.Column="1" Background="White" BorderBrush="#AEC6CF" BorderThickness="1">
                <DataGrid x:Name="dgViews" AutoGenerateColumns="False" IsReadOnly="True"
                          SelectionMode="Extended" SelectionUnit="FullRow" CanUserAddRows="False"
                          HeadersVisibility="Column" GridLinesVisibility="Horizontal"
                          HorizontalGridLinesBrush="#DDE5EC" AlternatingRowBackground="#F7F9FB"
                          RowBackground="White" Background="White" BorderThickness="0"
                          SelectionChanged="grid_selection_changed">
                    <DataGrid.Resources>
                        <SolidColorBrush x:Key="{x:Static SystemColors.HighlightBrushKey}" Color="#D3E1EA"/>
                        <SolidColorBrush x:Key="{x:Static SystemColors.HighlightTextBrushKey}" Color="#1F2937"/>
                        <SolidColorBrush x:Key="{x:Static SystemColors.InactiveSelectionHighlightBrushKey}" Color="#D3E1EA"/>
                    </DataGrid.Resources>
                    <DataGrid.ColumnHeaderStyle>
                        <Style TargetType="DataGridColumnHeader">
                            <Setter Property="Background" Value="#DCE6EE"/>
                            <Setter Property="Foreground" Value="#1F2937"/>
                            <Setter Property="Padding" Value="6,4"/>
                            <Setter Property="BorderBrush" Value="#C5D3DE"/>
                            <Setter Property="BorderThickness" Value="0,0,1,1"/>
                        </Style>
                    </DataGrid.ColumnHeaderStyle>
                    <DataGrid.Columns>
                        <DataGridTextColumn Header="View Name" Binding="{Binding ViewName}" Width="330"/>
                        <DataGridTextColumn Header="Type" Binding="{Binding ViewType}" Width="110"/>
                        <DataGridTextColumn Header="Level" Binding="{Binding Level}" Width="90"/>
                        <DataGridTextColumn Header="View Template" Binding="{Binding Template}" Width="140"/>
                        <DataGridTextColumn Header="Scale" Binding="{Binding Scale}" Width="60"/>
                        <DataGridTextColumn Header="Detail Level" Binding="{Binding DetailLevel}" Width="90"/>
                        <DataGridTextColumn Header="Title on Sheet" Binding="{Binding TitleOnSheet}" Width="150"/>
                        <DataGridTextColumn Header="Sheet" Binding="{Binding Sheet}" Width="*"/>
                    </DataGrid.Columns>
                </DataGrid>
            </Border>
        </Grid>

        <!-- Buttons -->
        <StackPanel Grid.Row="4" Orientation="Horizontal" HorizontalAlignment="Right" Margin="12,0,12,12">
            <Button Content="Excel" Style="{StaticResource Btn}" Click="btn_excel"/>
            <Button Content="Refresh" Style="{StaticResource Btn}" Background="#AEC6CF" Foreground="#1F2937" Click="btn_refresh"/>
            <Button x:Name="btnEdit" Content="Edit..." Style="{StaticResource Btn}" Background="#AEC6CF" IsEnabled="False" Click="btn_edit"/>
            <Button Content="Number..." Style="{StaticResource Btn}" Click="btn_number"/>
            <Button Content="Batch Rename" Style="{StaticResource Btn}" Click="btn_batch_rename"/>
            <Button Content="Duplicate" Style="{StaticResource Btn}" Click="btn_duplicate"/>
            <Button Content="Delete" Style="{StaticResource Btn}" Background="#E5534B" Foreground="White" Click="btn_delete"/>
            <Button Content="? Help" Style="{StaticResource Btn}" MinWidth="70" Click="btn_help"/>
            <Button Content="Close" Style="{StaticResource Btn}" MinWidth="80" Click="btn_close"/>
        </StackPanel>

        <!-- Footer -->
        <Border Grid.Row="5" Background="#4A7B9D" Height="30">
            <TextBlock Text="(c) 2026 Tran The Anh - All Rights Reserved" FontSize="10"
                       Foreground="#E6EDF3" HorizontalAlignment="Center" VerticalAlignment="Center"/>
        </Border>
    </Grid>
</Window>
"""

NUMBER_XAML = u"""<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Number Views" Width="640" Height="640" MinWidth="560" MinHeight="560"
        WindowStartupLocation="CenterOwner" Background="#F0F4F8"
        FontFamily="Segoe UI" FontSize="12" >
    <Window.Resources>
        <Style x:Key="Btn" TargetType="Button">
            <Setter Property="Background" Value="#AEC6CF"/>
            <Setter Property="Foreground" Value="#1F2937"/>
            <Setter Property="Height" Value="30"/>
            <Setter Property="MinWidth" Value="90"/>
            <Setter Property="Margin" Value="4,0,0,0"/>
            <Setter Property="Template">
                <Setter.Value>
                    <ControlTemplate TargetType="Button">
                        <Border x:Name="bd" Background="{TemplateBinding Background}" CornerRadius="3" Padding="12,0">
                            <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
                        </Border>
                        <ControlTemplate.Triggers>
                            <Trigger Property="IsMouseOver" Value="True">
                                <Setter TargetName="bd" Property="Opacity" Value="0.82"/>
                            </Trigger>
                        </ControlTemplate.Triggers>
                    </ControlTemplate>
                </Setter.Value>
            </Setter>
        </Style>
        <Style x:Key="Lbl" TargetType="TextBlock">
            <Setter Property="FontSize" Value="10"/>
            <Setter Property="FontWeight" Value="Bold"/>
            <Setter Property="Foreground" Value="#1F2937"/>
            <Setter Property="Margin" Value="0,0,0,3"/>
        </Style>
    </Window.Resources>
    <Grid>
        <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="*"/>
            <RowDefinition Height="Auto"/>
        </Grid.RowDefinitions>

        <Border Grid.Row="0" Background="#4A7B9D" Height="34">
            <TextBlock x:Name="tbInfo" Text="Number Views" FontWeight="Bold" Foreground="White"
                       VerticalAlignment="Center" Margin="16,0"/>
        </Border>

        <Border Grid.Row="1" Background="#E6EDF3" BorderBrush="#C5D3DE" BorderThickness="1" Margin="12,12,12,6" Padding="12">
            <Grid>
                <Grid.ColumnDefinitions>
                    <ColumnDefinition Width="*"/>
                    <ColumnDefinition Width="12"/>
                    <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <Grid.RowDefinitions>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="Auto"/>
                </Grid.RowDefinitions>

                <StackPanel Grid.Row="0" Grid.Column="0" Margin="0,0,0,10">
                    <TextBlock Text="START AT" Style="{StaticResource Lbl}"/>
                    <TextBox x:Name="tbStart" Text="1" Height="26" VerticalContentAlignment="Center" TextChanged="params_changed"/>
                </StackPanel>
                <StackPanel Grid.Row="0" Grid.Column="2" Margin="0,0,0,10">
                    <TextBlock Text="STEP" Style="{StaticResource Lbl}"/>
                    <TextBox x:Name="tbStep" Text="1" Height="26" VerticalContentAlignment="Center" TextChanged="params_changed"/>
                </StackPanel>

                <StackPanel Grid.Row="1" Grid.Column="0" Margin="0,0,0,10">
                    <TextBlock Text="DIGITS (zero padding, 2 = 01, 02...)" Style="{StaticResource Lbl}"/>
                    <TextBox x:Name="tbDigits" Text="2" Height="26" VerticalContentAlignment="Center" TextChanged="params_changed"/>
                </StackPanel>
                <StackPanel Grid.Row="1" Grid.Column="2" Margin="0,0,0,10">
                    <TextBlock Text="NUMBER FORMAT  ({n} = number)" Style="{StaticResource Lbl}"/>
                    <TextBox x:Name="tbFormat" Text="{}{n}" Height="26" VerticalContentAlignment="Center" TextChanged="params_changed"/>
                </StackPanel>

                <StackPanel Grid.Row="2" Grid.Column="0" Margin="0,0,0,10">
                    <TextBlock Text="INSERT POSITION" Style="{StaticResource Lbl}"/>
                    <ComboBox x:Name="cbMode" Height="26" SelectedIndex="0" SelectionChanged="params_changed">
                        <ComboBoxItem Content="Prefix (start of name)"/>
                        <ComboBoxItem Content="Suffix (end of name)"/>
                        <ComboBoxItem Content="At character position"/>
                        <ComboBoxItem Content="After specific text"/>
                        <ComboBoxItem Content="Before specific text"/>
                        <ComboBoxItem Content="Replace placeholder text"/>
                    </ComboBox>
                </StackPanel>
                <StackPanel Grid.Row="2" Grid.Column="2" Margin="0,0,0,10">
                    <TextBlock x:Name="tbParamLbl" Text="SEPARATOR" Style="{StaticResource Lbl}"/>
                    <TextBox x:Name="tbParam" Text=". " Height="26" VerticalContentAlignment="Center" TextChanged="params_changed"/>
                </StackPanel>

                <StackPanel Grid.Row="3" Grid.Column="0" Grid.ColumnSpan="3">
                    <TextBlock x:Name="tbHint" Foreground="#5B6B7C" FontSize="10.5" TextWrapping="Wrap"/>
                    <CheckBox x:Name="chkRestart" Content="Restart numbering per View Type" Margin="0,8,0,0" Checked="params_changed" Unchecked="params_changed"/>
                </StackPanel>
            </Grid>
        </Border>

        <Border Grid.Row="2" Background="White" BorderBrush="#AEC6CF" BorderThickness="1" Margin="12,6,12,6">
            <DataGrid x:Name="dgPreview" AutoGenerateColumns="False" IsReadOnly="True" HeadersVisibility="Column"
                      GridLinesVisibility="Horizontal" HorizontalGridLinesBrush="#DDE5EC"
                      AlternatingRowBackground="#F7F9FB" BorderThickness="0" CanUserAddRows="False">
                <DataGrid.ColumnHeaderStyle>
                    <Style TargetType="DataGridColumnHeader">
                        <Setter Property="Background" Value="#DCE6EE"/>
                        <Setter Property="Foreground" Value="#1F2937"/>
                        <Setter Property="Padding" Value="6,4"/>
                    </Style>
                </DataGrid.ColumnHeaderStyle>
                <DataGrid.Columns>
                    <DataGridTextColumn Header="#" Binding="{Binding Idx}" Width="40"/>
                    <DataGridTextColumn Header="Current name" Binding="{Binding Old}" Width="*"/>
                    <DataGridTextColumn Header="New name (preview)" Binding="{Binding New}" Width="*"/>
                    <DataGridTextColumn Header="Status" Binding="{Binding Status}" Width="90"/>
                </DataGrid.Columns>
            </DataGrid>
        </Border>

        <StackPanel Grid.Row="3" Orientation="Horizontal" HorizontalAlignment="Right" Margin="12,6,12,12">
            <Button Content="Apply" Style="{StaticResource Btn}" Background="#4A7B9D" Foreground="White" FontWeight="Bold" Click="btn_apply"/>
            <Button Content="Cancel" Style="{StaticResource Btn}" Click="btn_cancel"/>
        </StackPanel>
    </Grid>
</Window>
"""

RENAME_XAML = u"""<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Batch Rename" Width="620" Height="600" MinWidth="520" MinHeight="520"
        WindowStartupLocation="CenterOwner" Background="#F0F4F8"
        FontFamily="Segoe UI" FontSize="12" >
    <Window.Resources>
        <Style x:Key="Btn" TargetType="Button">
            <Setter Property="Background" Value="#AEC6CF"/>
            <Setter Property="Foreground" Value="#1F2937"/>
            <Setter Property="Height" Value="30"/>
            <Setter Property="MinWidth" Value="90"/>
            <Setter Property="Margin" Value="4,0,0,0"/>
            <Setter Property="Template">
                <Setter.Value>
                    <ControlTemplate TargetType="Button">
                        <Border x:Name="bd" Background="{TemplateBinding Background}" CornerRadius="3" Padding="12,0">
                            <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
                        </Border>
                        <ControlTemplate.Triggers>
                            <Trigger Property="IsMouseOver" Value="True">
                                <Setter TargetName="bd" Property="Opacity" Value="0.82"/>
                            </Trigger>
                        </ControlTemplate.Triggers>
                    </ControlTemplate>
                </Setter.Value>
            </Setter>
        </Style>
        <Style x:Key="Lbl" TargetType="TextBlock">
            <Setter Property="FontSize" Value="10"/>
            <Setter Property="FontWeight" Value="Bold"/>
            <Setter Property="Foreground" Value="#1F2937"/>
            <Setter Property="Margin" Value="0,0,0,3"/>
        </Style>
    </Window.Resources>
    <Grid>
        <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="*"/>
            <RowDefinition Height="Auto"/>
        </Grid.RowDefinitions>
        <Border Grid.Row="0" Background="#4A7B9D" Height="34">
            <TextBlock x:Name="tbInfo" Text="Batch Rename" FontWeight="Bold" Foreground="White"
                       VerticalAlignment="Center" Margin="16,0"/>
        </Border>
        <Border Grid.Row="1" Background="#E6EDF3" BorderBrush="#C5D3DE" BorderThickness="1" Margin="12,12,12,6" Padding="12">
            <Grid>
                <Grid.ColumnDefinitions>
                    <ColumnDefinition Width="*"/>
                    <ColumnDefinition Width="12"/>
                    <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <Grid.RowDefinitions>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="Auto"/>
                </Grid.RowDefinitions>
                <StackPanel Grid.Row="0" Grid.Column="0" Margin="0,0,0,10">
                    <TextBlock Text="PREFIX" Style="{StaticResource Lbl}"/>
                    <TextBox x:Name="tbPrefix" Height="26" VerticalContentAlignment="Center" TextChanged="params_changed"/>
                </StackPanel>
                <StackPanel Grid.Row="0" Grid.Column="2" Margin="0,0,0,10">
                    <TextBlock Text="SUFFIX" Style="{StaticResource Lbl}"/>
                    <TextBox x:Name="tbSuffix" Height="26" VerticalContentAlignment="Center" TextChanged="params_changed"/>
                </StackPanel>
                <StackPanel Grid.Row="1" Grid.Column="0">
                    <TextBlock Text="FIND" Style="{StaticResource Lbl}"/>
                    <TextBox x:Name="tbFind" Height="26" VerticalContentAlignment="Center" TextChanged="params_changed"/>
                </StackPanel>
                <StackPanel Grid.Row="1" Grid.Column="2">
                    <TextBlock Text="REPLACE WITH" Style="{StaticResource Lbl}"/>
                    <TextBox x:Name="tbReplace" Height="26" VerticalContentAlignment="Center" TextChanged="params_changed"/>
                </StackPanel>
            </Grid>
        </Border>
        <Border Grid.Row="2" Background="White" BorderBrush="#AEC6CF" BorderThickness="1" Margin="12,6,12,6">
            <DataGrid x:Name="dgPreview" AutoGenerateColumns="False" IsReadOnly="True" HeadersVisibility="Column"
                      GridLinesVisibility="Horizontal" HorizontalGridLinesBrush="#DDE5EC"
                      AlternatingRowBackground="#F7F9FB" BorderThickness="0" CanUserAddRows="False">
                <DataGrid.ColumnHeaderStyle>
                    <Style TargetType="DataGridColumnHeader">
                        <Setter Property="Background" Value="#DCE6EE"/>
                        <Setter Property="Foreground" Value="#1F2937"/>
                        <Setter Property="Padding" Value="6,4"/>
                    </Style>
                </DataGrid.ColumnHeaderStyle>
                <DataGrid.Columns>
                    <DataGridTextColumn Header="Current name" Binding="{Binding Old}" Width="*"/>
                    <DataGridTextColumn Header="New name (preview)" Binding="{Binding New}" Width="*"/>
                    <DataGridTextColumn Header="Status" Binding="{Binding Status}" Width="90"/>
                </DataGrid.Columns>
            </DataGrid>
        </Border>
        <StackPanel Grid.Row="3" Orientation="Horizontal" HorizontalAlignment="Right" Margin="12,6,12,12">
            <Button Content="Apply" Style="{StaticResource Btn}" Background="#4A7B9D" Foreground="White" FontWeight="Bold" Click="btn_apply"/>
            <Button Content="Cancel" Style="{StaticResource Btn}" Click="btn_cancel"/>
        </StackPanel>
    </Grid>
</Window>
"""


# ----------------------------------------------------------------- helpers
class Row(object):
    def __init__(self):
        self.ViewName = ""
        self.ViewType = ""
        self.Level = ""
        self.Template = "None"
        self.Scale = ""
        self.DetailLevel = "N/A"
        self.TitleOnSheet = ""
        self.Sheet = "N/A"
        self.View = None


class PreviewRow(object):
    def __init__(self, idx, old, new, status):
        self.Idx = idx
        self.Old = old
        self.New = new
        self.Status = status


def type_label(v):
    if isinstance(v, DB.ViewSheet):
        return "Sheet"
    vt = v.ViewType
    mapping = {
        DB.ViewType.Legend: "Legend",
        DB.ViewType.ThreeD: "3D View",
        DB.ViewType.FloorPlan: "Floor Plan",
        DB.ViewType.CeilingPlan: "Ceiling Plan",
        DB.ViewType.EngineeringPlan: "Structural Plan",
        DB.ViewType.AreaPlan: "Area Plan",
        DB.ViewType.Elevation: "Elevation",
        DB.ViewType.Section: "Section",
        DB.ViewType.Detail: "Detail",
        DB.ViewType.DraftingView: "Drafting",
        DB.ViewType.Schedule: "Schedule",
        DB.ViewType.Rendering: "Rendering",
        DB.ViewType.Walkthrough: "Walkthrough",
    }
    return mapping.get(vt, str(vt))


def get_sheet_map():
    """view id (int) -> 'SheetNumber - SheetName'"""
    res = {}
    for vp in DB.FilteredElementCollector(doc).OfClass(DB.Viewport):
        sh = doc.GetElement(vp.SheetId)
        if sh:
            res[eid(vp.ViewId)] = "{} - {}".format(sh.SheetNumber, sh.Name)
    # legends / schedules placed on sheets
    for ss in DB.FilteredElementCollector(doc).OfClass(DB.ScheduleSheetInstance):
        sh = doc.GetElement(ss.OwnerViewId)
        if sh:
            res[eid(ss.ScheduleId)] = "{} - {}".format(sh.SheetNumber, sh.Name)
    return res


def collect_rows():
    sheet_map = get_sheet_map()
    rows = []
    for v in DB.FilteredElementCollector(doc).OfClass(DB.View):
        try:
            if v.IsTemplate or v.ViewType in SKIP_TYPES:
                continue
        except Exception:
            continue
        r = Row()
        r.View = v
        r.ViewName = v.Name
        r.ViewType = type_label(v)
        try:
            lvl = v.GenLevel
            r.Level = lvl.Name if lvl else ""
        except Exception:
            r.Level = ""
        try:
            tid = v.ViewTemplateId
            if tid and tid != DB.ElementId.InvalidElementId:
                t = doc.GetElement(tid)
                r.Template = t.Name if t else "None"
        except Exception:
            pass
        try:
            r.Scale = str(v.Scale)
        except Exception:
            r.Scale = "1"
        try:
            r.DetailLevel = str(v.DetailLevel)
        except Exception:
            r.DetailLevel = "N/A"
        try:
            p = v.get_Parameter(DB.BuiltInParameter.VIEW_DESCRIPTION)
            if p and p.HasValue:
                r.TitleOnSheet = p.AsString() or ""
        except Exception:
            pass
        if isinstance(v, DB.ViewSheet):
            r.Sheet = "N/A"
        else:
            r.Sheet = sheet_map.get(eid(v.Id), "N/A")
        rows.append(r)
    return rows


def existing_names(exclude_ids):
    names = set()
    for v in DB.FilteredElementCollector(doc).OfClass(DB.View):
        if eid(v.Id) in exclude_ids:
            continue
        names.add(v.Name)
    return names


def safe_name(name):
    # Revit khong cho phep cac ky tu: \ : { } [ ] | ; < > ? ` ~
    return re.sub(r'[\\:{}\[\]|;<>?`~]', '_', name)


def apply_renames(pairs, title):
    """pairs: list of (view, new_name). Tra ve (ok, loi). Xu ly trung ten
    bang cach doi ten tam truoc."""
    import uuid
    ids = set(eid(v.Id) for v, _ in pairs)
    others = existing_names(ids)
    final = {}
    for v, n in pairs:
        if n in others or n in final.values() or not n.strip():
            continue
        final[eid(v.Id)] = n
    ok, fail = 0, []
    with revit.Transaction(title):
        # pass 1: ten tam
        for v, n in pairs:
            if eid(v.Id) in final and v.Name != n:
                try:
                    v.Name = "__tmp_" + uuid.uuid4().hex
                except Exception:
                    pass
        # pass 2: ten cuoi
        for v, n in pairs:
            if eid(v.Id) not in final:
                fail.append((v.Name, n))
                continue
            try:
                v.Name = n
                ok += 1
            except Exception as ex:
                fail.append((n, str(ex)))
    return ok, fail


def fmt_number(n, digits, fmt):
    s = str(n).zfill(max(digits, 0))
    try:
        return fmt.replace("{n}", s)
    except Exception:
        return s


MODE_PREFIX, MODE_SUFFIX, MODE_POS, MODE_AFTER, MODE_BEFORE, MODE_PLACEHOLDER = range(6)


def insert_number(old, num, mode, param):
    if mode == MODE_PREFIX:
        return num + param + old
    if mode == MODE_SUFFIX:
        return old + param + num
    if mode == MODE_POS:
        try:
            i = max(int(param) - 1, 0)
        except Exception:
            return None
        return old[:i] + num + old[i:]
    if mode in (MODE_AFTER, MODE_BEFORE):
        if not param or param not in old:
            return None
        i = old.index(param)
        if mode == MODE_AFTER:
            i += len(param)
        return old[:i] + num + old[i:]
    if mode == MODE_PLACEHOLDER:
        if not param or param not in old:
            return None
        return old.replace(param, num, 1)
    return None


# ----------------------------------------------------------------- dialogs
class NumberDialog(forms.WPFWindow):
    HINTS = [
        "Them so vao dau ten. Dau phan cach (vd '. ' hoac ' - ') nam sau so.",
        "Them so vao cuoi ten. Dau phan cach (vd ' - ') nam truoc so.",
        "Chen so vao vi tri ky tu thu N (1 = dau ten). Nhap N vao o ben phai.",
        "Chen so ngay SAU doan text chi dinh (vd 'STANDARD ').",
        "Chen so ngay TRUOC doan text chi dinh (vd '(WALL)').",
        "Thay doan text chi dinh (vd '##') trong ten view bang so.",
    ]
    LABELS = ["SEPARATOR", "SEPARATOR", "CHARACTER POSITION (1 = start)",
              "AFTER TEXT", "BEFORE TEXT", "PLACEHOLDER TEXT"]
    DEFAULTS = [". ", " - ", "1", "", "", "##"]

    def __init__(self, xaml, rows):
        self._ready = False
        forms.WPFWindow.__init__(self, xaml, literal_string=True)
        self.rows = rows
        self.result = []
        self.tbInfo.Text = "Number Views - {} view(s) selected (theo thu tu dang hien thi)".format(len(rows))
        self._last_mode = 0
        self._ready = True
        self.refresh()

    @safe
    def params_changed(self, sender, args):
        if not self._ready:
            return
        mode = self.cbMode.SelectedIndex
        if mode != self._last_mode:
            self._last_mode = mode
            self._ready = False
            self.tbParam.Text = self.DEFAULTS[mode]
            self._ready = True
        self.refresh()

    def refresh(self):
        mode = self.cbMode.SelectedIndex
        self.tbParamLbl.Text = self.LABELS[mode]
        self.tbHint.Text = self.HINTS[mode]
        try:
            start = int(self.tbStart.Text)
            step = int(self.tbStep.Text)
            digits = int(self.tbDigits.Text)
        except Exception:
            self.dgPreview.ItemsSource = None
            return
        fmt = self.tbFormat.Text or "{n}"
        param = self.tbParam.Text
        restart = bool(self.chkRestart.IsChecked)

        counters = {}
        out = []
        pairs = []
        for i, r in enumerate(self.rows):
            key = r.ViewType if restart else "_all"
            n = counters.get(key, start)
            counters[key] = n + step
            num = fmt_number(n, digits, fmt)
            new = insert_number(r.ViewName, num, mode, param)
            status = "OK"
            if new is None:
                status = "Skip"
                new = r.ViewName
            else:
                new = safe_name(new)
            out.append(PreviewRow(i + 1, r.ViewName, new, status))
            if status == "OK":
                pairs.append((r.View, new))
        # kiem tra trung ten
        ids = set(eid(r.View.Id) for r in self.rows)
        others = existing_names(ids)
        seen = set()
        for p, (v, n) in zip([o for o in out if o.Status == "OK"], pairs):
            if n in others or n in seen:
                p.Status = "Duplicate"
            seen.add(n)
        self.preview = out
        self.dgPreview.ItemsSource = preview_view(out)

    @safe
    def btn_apply(self, sender, args):
        bad = [p for p in self.preview if p.Status == "Duplicate"]
        if bad:
            forms.alert("{} ten bi trung. Hay doi format/so bat dau.".format(len(bad)),
                        title="Number Views")
            return
        self.result = [(r.View, p.New) for r, p in zip(self.rows, self.preview)
                       if p.Status == "OK" and p.New != r.ViewName]
        self.Close()

    @safe
    def btn_cancel(self, sender, args):
        self.result = []
        self.Close()


class RenameDialog(forms.WPFWindow):
    def __init__(self, xaml, rows):
        self._ready = False
        forms.WPFWindow.__init__(self, xaml, literal_string=True)
        self.rows = rows
        self.result = []
        self.tbInfo.Text = "Batch Rename - {} view(s) selected".format(len(rows))
        self._ready = True
        self.refresh()

    @safe
    def params_changed(self, sender, args):
        if self._ready:
            self.refresh()

    def refresh(self):
        pre, suf = self.tbPrefix.Text, self.tbSuffix.Text
        f, rp = self.tbFind.Text, self.tbReplace.Text
        out = []
        seen = set()
        others = existing_names(set(eid(r.View.Id) for r in self.rows))
        for r in self.rows:
            n = r.ViewName
            if f:
                n = n.replace(f, rp)
            n = safe_name(pre + n + suf)
            st = "OK" if n != r.ViewName else "No change"
            if n in others or n in seen:
                st = "Duplicate"
            seen.add(n)
            out.append(PreviewRow(0, r.ViewName, n, st))
        self.preview = out
        self.dgPreview.ItemsSource = preview_view(out)

    @safe
    def btn_apply(self, sender, args):
        if any(p.Status == "Duplicate" for p in self.preview):
            forms.alert("Co ten bi trung, hay kiem tra lai.", title="Batch Rename")
            return
        self.result = [(r.View, p.New) for r, p in zip(self.rows, self.preview)
                       if p.Status == "OK"]
        self.Close()

    @safe
    def btn_cancel(self, sender, args):
        self.result = []
        self.Close()


# ----------------------------------------------------------------- main window
class ViewManager(forms.WPFWindow):
    def __init__(self, xaml):
        self._ready = False
        forms.WPFWindow.__init__(self, xaml, literal_string=True)
        self.all_rows = []
        self.cbType.Items.Add("All Types")
        self.cbType.SelectedIndex = 0
        self._ready = True
        self.load()

    # --- data
    def load(self):
        self._ready = False
        self.all_rows = collect_rows()
        cur = self.cbType.SelectedItem
        self.cbType.Items.Clear()
        self.cbType.Items.Add("All Types")
        types = sorted(set(r.ViewType for r in self.all_rows))
        for t in types:
            self.cbType.Items.Add(t)
        if cur in self.cbType.Items:
            self.cbType.SelectedItem = cur
        else:
            self.cbType.SelectedIndex = 0
        self.tbCategories.Text = str(len(types))
        self._ready = True
        self.apply_filter()

    def apply_filter(self):
        if not self._ready:
            return
        txt = (self.tbSearch.Text or "").lower()
        typ = self.cbType.SelectedItem
        tpl = self.cbTemplate.SelectedIndex
        shs = self.cbSheets.SelectedIndex
        active = False
        out = []
        for r in self.all_rows:
            if txt and txt not in r.ViewName.lower():
                continue
            if typ and typ != "All Types" and r.ViewType != typ:
                continue
            has_t = r.Template != "None"
            if tpl == 1 and not has_t:
                continue
            if tpl == 2 and has_t:
                continue
            on_s = r.Sheet != "N/A"
            if shs == 1 and not on_s:
                continue
            if shs == 2 and on_s:
                continue
            out.append(r)
        active = bool(txt) or (typ not in (None, "All Types")) or tpl != 0 or shs != 0
        self.view_rows = out
        self.dgViews.ItemsSource = make_view(
            ROW_COLS, [(self.all_rows.index(r), r.ViewName, r.ViewType, r.Level, r.Template,
                        r.Scale, r.DetailLevel, r.TitleOnSheet, r.Sheet) for r in out])
        self.tbTotal.Text = str(len(out))
        self.tbFilters.Text = "Active" if active else "None"
        self.update_selected()

    def displayed_rows(self):
        """Cac dong dang hien thi (theo thu tu sap xep tren luoi)."""
        return [self.all_rows[int(x["Idx"])] for x in self.dgViews.Items]

    def selected_rows(self):
        """Cac dong da chon, theo thu tu hien thi tren luoi."""
        sel = set(int(x["Idx"]) for x in self.dgViews.SelectedItems)
        return [self.all_rows[int(x["Idx"])] for x in self.dgViews.Items
                if int(x["Idx"]) in sel]

    def update_selected(self):
        n = self.dgViews.SelectedItems.Count
        self.tbSelected.Text = str(n)
        self.btnEdit.IsEnabled = (n == 1)

    # --- events
    @safe
    def filter_changed(self, sender, args):
        self.apply_filter()

    @safe
    def grid_selection_changed(self, sender, args):
        self.update_selected()

    @safe
    def btn_select_all(self, sender, args):
        self.dgViews.SelectAll()

    @safe
    def btn_clear_all(self, sender, args):
        self.dgViews.UnselectAll()

    @safe
    def btn_refresh(self, sender, args):
        self.load()

    @safe
    def btn_close(self, sender, args):
        self.Close()

    @safe
    def btn_help(self, sender, args):
        forms.alert(
            "View Manager v1.0 - by Tran The Anh\n\n"
            "- Chon nhieu view: Ctrl/Shift + Click.\n"
            "- Number...: danh so thu tu cho cac view da chon theo thu tu dang hien thi "
            "(click header cot de sap xep truoc). Co the chen so o dau, cuoi, vi tri bat ky, "
            "truoc/sau mot doan text, hoac thay cho placeholder (vd ##).\n"
            "- Batch Rename: prefix/suffix/find-replace.\n"
            "- Duplicate / Delete: tren cac view da chon.\n"
            "- Excel: xuat danh sach ra file CSV mo bang Excel.",
            title="View Manager")

    def need_selection(self):
        rows = self.selected_rows()
        if not rows:
            forms.alert("Hay chon it nhat 1 view.", title="View Manager")
        return rows

    @safe
    def btn_number(self, sender, args):
        rows = self.need_selection()
        if not rows:
            return
        dlg = NumberDialog(NUMBER_XAML, rows)
        dlg.Owner = self
        dlg.ShowDialog()
        if dlg.result:
            ok, fail = apply_renames(dlg.result, "Number Views")
            self.report(ok, fail)
            self.load()

    @safe
    def btn_batch_rename(self, sender, args):
        rows = self.need_selection()
        if not rows:
            return
        dlg = RenameDialog(RENAME_XAML, rows)
        dlg.Owner = self
        dlg.ShowDialog()
        if dlg.result:
            ok, fail = apply_renames(dlg.result, "Batch Rename Views")
            self.report(ok, fail)
            self.load()

    @safe
    def btn_edit(self, sender, args):
        rows = self.selected_rows()
        if len(rows) != 1:
            return
        r = rows[0]
        new = forms.ask_for_string(default=r.ViewName, prompt="Ten view moi:",
                                   title="Edit view name")
        if new and new != r.ViewName:
            ok, fail = apply_renames([(r.View, safe_name(new))], "Rename View")
            self.report(ok, fail)
            self.load()

    @safe
    def btn_duplicate(self, sender, args):
        rows = self.need_selection()
        if not rows:
            return
        opts = ["Duplicate", "Duplicate with Detailing", "Duplicate as Dependent"]
        pick = forms.SelectFromList.show(opts, title="Duplicate option", button_name="OK")
        if not pick:
            return
        mp = {"Duplicate": DB.ViewDuplicateOption.Duplicate,
              "Duplicate with Detailing": DB.ViewDuplicateOption.WithDetailing,
              "Duplicate as Dependent": DB.ViewDuplicateOption.AsDependent}
        cnt, errs = 0, []
        with revit.Transaction("Duplicate Views"):
            for r in rows:
                try:
                    r.View.Duplicate(mp[pick])
                    cnt += 1
                except Exception as ex:
                    errs.append((r.ViewName, str(ex)))
        self.report(cnt, errs)
        self.load()

    @safe
    def btn_delete(self, sender, args):
        rows = self.need_selection()
        if not rows:
            return
        if not forms.alert("Xoa {} view da chon?\nThao tac co the Undo trong Revit.".format(len(rows)),
                           title="Delete", yes=True, no=True):
            return
        cnt, errs = 0, []
        with revit.Transaction("Delete Views"):
            for r in rows:
                try:
                    doc.Delete(r.View.Id)
                    cnt += 1
                except Exception as ex:
                    errs.append((r.ViewName, str(ex)))
        self.report(cnt, errs)
        self.load()

    @safe
    def btn_excel(self, sender, args):
        rows = self.displayed_rows()
        path = forms.save_file(file_ext="csv", default_name="ViewList")
        if not path:
            return
        def q(s):
            return '"' + (s or "").replace('"', '""') + '"'
        head = ["View Name", "Type", "Level", "View Template", "Scale",
                "Detail Level", "Title on Sheet", "Sheet"]
        with io.open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write(u",".join(head) + u"\r\n")
            for r in rows:
                vals = [r.ViewName, r.ViewType, r.Level, r.Template, r.Scale,
                        r.DetailLevel, r.TitleOnSheet, r.Sheet]
                f.write(u",".join(q(v) for v in vals) + u"\r\n")
        forms.alert("Da xuat {} view:\n{}".format(len(rows), path), title="Excel")

    def report(self, ok, fail):
        msg = "Thanh cong: {}".format(ok)
        if fail:
            msg += "\nBo qua / loi: {}".format(len(fail))
            for a, b in fail[:10]:
                msg += "\n - {}  ({})".format(a, b)
        forms.alert(msg, title="View Manager")


try:
    ViewManager(UI_XAML).ShowDialog()
except Exception:
    forms.alert(traceback.format_exc(), title="View Manager - Error")
