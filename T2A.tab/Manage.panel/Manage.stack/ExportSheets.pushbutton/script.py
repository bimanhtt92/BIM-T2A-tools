# -*- coding: utf-8 -*-
__title__ = "Sheet\nExporter"
__author__ = "SheetTools"
__doc__ = (
    "Export sheets / views to PDF, DWG, DGN, DWF, NWC, IFC and images.\n"
    "Three-step window: Selection > Formats > Create.\n"
    "File names are customised per row or with a naming rule such as "
    "{project_number}_{number}_{name}_{revision}."
)

import os
import re
import json
import shutil
import uuid
import datetime
import traceback
import tempfile

import clr
clr.AddReference('System')
clr.AddReference('System.ObjectModel')   # ObservableCollection
clr.AddReference('WindowsBase')          # Dispatcher
clr.AddReference('PresentationCore')
clr.AddReference('PresentationFramework')
from System import Action
from System.Collections.Generic import List
from System.Collections.ObjectModel import ObservableCollection
from System.Windows import Visibility
from System.Windows.Threading import DispatcherPriority

from pyrevit import revit, DB, forms, script

doc = revit.doc
uidoc = revit.uidoc

LOG_FILE = os.path.join(tempfile.gettempdir(), "SheetExporter.log")


def log(msg):
    try:
        with open(LOG_FILE, "a") as f:
            f.write("{}  {}\n".format(datetime.datetime.now().strftime("%H:%M:%S"), msg))
    except Exception:
        pass


def report_error(where):
    text = traceback.format_exc()
    log("ERROR in {}\n{}".format(where, text))
    try:
        forms.alert("Error in {}:\n\n{}\n(saved to {})".format(where, text[-1400:], LOG_FILE),
                    title="Sheet Exporter")
    except Exception:
        pass


def safe(fn):
    """Show errors from event handlers in a dialog instead of failing silently."""
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:
            try:
                args[0]._running = False
            except Exception:
                pass
            report_error(fn.__name__)
    wrapper.__name__ = fn.__name__
    return wrapper


FT_TO_MM = 304.8
FORMATS = ["PDF", "DWG", "DGN", "DWF", "NWC", "IFC", "IMG"]
INVALID_CHARS = r'[\\/:*?"<>|]'
DEFAULT_RULES = {"sheets": "{number}", "views": "{name}"}

TOKEN_HELP = (
    "Tokens (use inside curly braces):\n"
    "  {number}          Sheet number (views: view type)\n"
    "  {name}            Sheet / view name\n"
    "  {revision}        Current revision (sheets)\n"
    "  {rev_date}        Current revision date (sheets)\n"
    "  {project_number}  Project Number\n"
    "  {project_name}    Project Name\n"
    "  {date}            Export date (YYYYMMDD)\n"
    "  {time}            Export time (HHMM)\n"
    "  {index}           Running number (001, 002, ...)\n"
    "  {Any Parameter}   Any sheet/view or Project Information parameter\n\n"
    "Example: {project_number}_{number}_{name}_R{revision}"
)

# label, width mm, height mm (short side first), ExportPaperFormat member
PAPERS = [
    ("A0", 841, 1189, "ISO_A0"), ("A1", 594, 841, "ISO_A1"),
    ("A2", 420, 594, "ISO_A2"), ("A3", 297, 420, "ISO_A3"),
    ("A4", 210, 297, "ISO_A4"),
    ("ISO B1", 707, 1000, "ISO_B1"), ("ISO B2", 500, 707, "ISO_B2"),
    ("ISO B3", 353, 500, "ISO_B3"), ("ISO B4", 250, 353, "ISO_B4"),
    ("ANSI A", 216, 279, "ANSI_A"), ("ANSI B", 279, 432, "ANSI_B"),
    ("ANSI C", 432, 559, "ANSI_C"), ("ANSI D", 559, 864, "ANSI_D"),
    ("ANSI E", 864, 1118, "ANSI_E"),
    ("ARCH A", 229, 305, "ARCH_A"), ("ARCH B", 305, 457, "ARCH_B"),
    ("ARCH C", 457, 610, "ARCH_C"), ("ARCH D", 610, 914, "ARCH_D"),
    ("ARCH E", 914, 1219, "ARCH_E"), ("ARCH E1", 762, 1067, "ARCH_E1"),
    ("ARCH E2", 660, 965, "ARCH_E2"), ("ARCH E3", 686, 991, "ARCH_E3"),
]
PAPER_BY_LABEL = dict((p[0], p) for p in PAPERS)

# (control name, kind) - saved in / restored from profiles
CONTROLS = [
    ("chk_fmt_pdf", "check"), ("chk_fmt_dwg", "check"), ("chk_fmt_dgn", "check"),
    ("chk_fmt_dwf", "check"), ("chk_fmt_nwc", "check"), ("chk_fmt_ifc", "check"),
    ("chk_fmt_img", "check"),
    ("pdf_center", "check"), ("pdf_offset", "check"), ("cb_pdf_margin", "index"),
    ("tb_pdf_x", "text"), ("tb_pdf_y", "text"),
    ("pdf_vector", "check"), ("pdf_raster", "check"),
    ("pdf_fit", "check"), ("pdf_zoom", "check"), ("tb_pdf_zoom", "text"),
    ("pdf_separate", "check"), ("pdf_combine", "check"),
    ("chk_pdf_crop", "check"), ("chk_pdf_scope", "check"),
    ("chk_pdf_refplanes", "check"), ("chk_pdf_viewtags", "check"),
    ("chk_pdf_bluelinks", "check"),
    ("cb_dwg_setup", "combo_text"), ("chk_dwg_xref", "check"),
    ("tb_dgn_seed", "text"),
    ("chk_dwf_props", "check"), ("chk_dwf_texture", "check"),
    ("cb_dwf_quality", "index"), ("dwf_separate", "check"), ("dwf_combine", "check"),
    ("chk_nwc_props", "check"), ("chk_nwc_links", "check"),
    ("chk_nwc_rooms", "check"), ("chk_nwc_levels", "check"),
    ("cb_nwc_coords", "index"),
    ("cb_ifc_version", "index"), ("chk_ifc_quantities", "check"),
    ("cb_img_type", "index"), ("cb_img_res", "index"), ("tb_img_pixels", "text"),
    ("tb_path", "text"), ("rb_same_folder", "check"), ("rb_split_folder", "check"),
    ("chk_open_folder", "check"),
]


XAML = r'''<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Sheet Exporter" Width="1100" Height="840" MinWidth="920" MinHeight="620"
        WindowStartupLocation="CenterScreen" FontFamily="Segoe UI" FontSize="12"
        Background="#EFF3F8" UseLayoutRounding="True" Closing="window_closing">

    <Window.Resources>
        <SolidColorBrush x:Key="AccentBrush" Color="#4A7A9B"/>
        <SolidColorBrush x:Key="HeaderBrush" Color="#4A7A9B"/>
        <SolidColorBrush x:Key="PanelBrush" Color="#E3EAF1"/>
        <SolidColorBrush x:Key="GridHeaderBrush" Color="#DCE6EF"/>
        <SolidColorBrush x:Key="BorderSoft" Color="#C5D1DC"/>

        <!-- Grey navigation button -->
        <Style x:Key="NavButton" TargetType="Button">
            <Setter Property="Width" Value="125"/>
            <Setter Property="Height" Value="32"/>
            <Setter Property="Margin" Value="8,0,0,0"/>
            <Setter Property="Background" Value="#B3C5D4"/>
            <Setter Property="BorderBrush" Value="#9FB4C5"/>
            <Setter Property="Foreground" Value="#1F3547"/>
            <Setter Property="Template">
                <Setter.Value>
                    <ControlTemplate TargetType="Button">
                        <Border x:Name="bd" Background="{TemplateBinding Background}"
                                BorderBrush="{TemplateBinding BorderBrush}" BorderThickness="1">
                            <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
                        </Border>
                        <ControlTemplate.Triggers>
                            <Trigger Property="IsMouseOver" Value="True">
                                <Setter TargetName="bd" Property="Opacity" Value="0.85"/>
                            </Trigger>
                            <Trigger Property="IsEnabled" Value="False">
                                <Setter TargetName="bd" Property="Opacity" Value="0.45"/>
                                <Setter Property="Foreground" Value="#808080"/>
                            </Trigger>
                        </ControlTemplate.Triggers>
                    </ControlTemplate>
                </Setter.Value>
            </Setter>
        </Style>

        <!-- Gold primary button -->
        <Style x:Key="PrimaryButton" TargetType="Button" BasedOn="{StaticResource NavButton}">
            <Setter Property="Background" Value="{StaticResource AccentBrush}"/>
            <Setter Property="BorderBrush" Value="#3B6684"/>
            <Setter Property="Foreground" Value="White"/>
            <Setter Property="FontWeight" Value="SemiBold"/>
        </Style>

        <!-- Format "page" card (radio button with gold underline when active) -->
        <Style x:Key="FormatCard" TargetType="RadioButton">
            <Setter Property="Cursor" Value="Hand"/>
            <Setter Property="Template">
                <Setter.Value>
                    <ControlTemplate TargetType="RadioButton">
                        <StackPanel Width="56" Background="Transparent">
                            <Grid Width="46" Height="56" HorizontalAlignment="Center">
                                <Path Data="M0,0 L34,0 L46,12 L46,56 L0,56 Z" Fill="White" Stroke="#9FB4C5" StrokeThickness="1"/>
                                <Path Data="M34,0 L34,12 L46,12" Fill="#DCE6EF" Stroke="#9FB4C5" StrokeThickness="1"/>
                                <TextBlock Text="{TemplateBinding Content}" FontWeight="Bold" FontSize="13"
                                           Foreground="{StaticResource AccentBrush}"
                                           HorizontalAlignment="Center" VerticalAlignment="Bottom" Margin="0,0,0,10"/>
                            </Grid>
                            <Rectangle x:Name="underline" Height="3" Margin="0,6,0,0"
                                       Fill="{StaticResource AccentBrush}" Visibility="Hidden"/>
                        </StackPanel>
                        <ControlTemplate.Triggers>
                            <Trigger Property="IsChecked" Value="True">
                                <Setter TargetName="underline" Property="Visibility" Value="Visible"/>
                            </Trigger>
                        </ControlTemplate.Triggers>
                    </ControlTemplate>
                </Setter.Value>
            </Setter>
        </Style>


        <Style TargetType="DataGridColumnHeader">
            <Setter Property="Background" Value="{StaticResource GridHeaderBrush}"/>
            <Setter Property="Foreground" Value="#1F3547"/>
            <Setter Property="Padding" Value="6,4"/>
            <Setter Property="BorderBrush" Value="#C5D1DC"/>
            <Setter Property="BorderThickness" Value="0,0,1,1"/>
        </Style>
        <Style TargetType="DataGrid">
            <Setter Property="AlternatingRowBackground" Value="#F6F9FC"/>
            <Setter Property="RowBackground" Value="White"/>
        </Style>
        <Style TargetType="TabItem">
            <Setter Property="Background" Value="#E3EAF1"/>
            <Setter Property="Foreground" Value="#1F3547"/>
        </Style>

        <Style TargetType="GroupBox">
            <Setter Property="Margin" Value="0,0,12,12"/>
            <Setter Property="Padding" Value="8,6,8,8"/>
            <Setter Property="BorderBrush" Value="#C5D1DC"/>
        </Style>
    </Window.Resources>

    <Grid>
        <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="*"/>
            <RowDefinition Height="Auto"/>
        </Grid.RowDefinitions>

        <!-- ================= TITLE ================= -->
        <TextBlock Grid.Row="0" Text="Sheet Exporter" FontSize="22" FontWeight="SemiBold"
                   Foreground="#B8CAD8" Margin="14,8,14,8"/>

        <!-- ================= BANNER ================= -->
        <Border Grid.Row="1" Background="{StaticResource HeaderBrush}" Padding="14,0" Height="30">
            <TextBlock Text="Sheet Exporter v1.0.0" Foreground="White" FontWeight="Bold"
                       FontSize="13" VerticalAlignment="Center"/>
        </Border>

        <!-- ================= FOOTER ================= -->
        <Border Grid.Row="3" Background="{StaticResource HeaderBrush}" Height="26">
            <TextBlock Text="(c) 2026 Tran The Anh - All Rights Reserved" Foreground="White"
                       FontSize="10" HorizontalAlignment="Center" VerticalAlignment="Center"/>
        </Border>

        <Grid Grid.Row="2" Margin="12,10,12,10">
        <Grid.RowDefinitions>
            <RowDefinition Height="*"/>
            <RowDefinition Height="Auto"/>
        </Grid.RowDefinitions>

        <TabControl x:Name="tabs" Grid.Row="0" SelectionChanged="tab_changed">

            <!-- ================= SELECTION ================= -->
            <TabItem x:Name="tab_selection" Header="Selection" Padding="22,4">
                <Grid Margin="10,8,10,8" Background="White">
                    <Grid.RowDefinitions>
                        <RowDefinition Height="Auto"/>
                        <RowDefinition Height="*"/>
                    </Grid.RowDefinitions>

                    <Grid Grid.Row="0" Margin="4,4,4,8">
                        <Grid.ColumnDefinitions>
                            <ColumnDefinition Width="*"/>
                            <ColumnDefinition Width="Auto"/>
                        </Grid.ColumnDefinitions>

                        <StackPanel Orientation="Horizontal" VerticalAlignment="Bottom" Margin="0,0,0,2">
                            <RadioButton x:Name="rb_sheets" Content="Sheets" GroupName="mode" IsChecked="True"
                                         VerticalAlignment="Center" Margin="0,0,12,0" Checked="mode_changed"/>
                            <RadioButton x:Name="rb_views" Content="Views" GroupName="mode"
                                         VerticalAlignment="Center" Checked="mode_changed"/>
                            <ComboBox x:Name="cb_filter" Width="140" Height="24" Margin="14,0,0,0"
                                      SelectionChanged="filter_changed"/>
                            <TextBlock Text="View/Sheet Set" VerticalAlignment="Center" Margin="14,0,6,0"/>
                            <ComboBox x:Name="cb_set" Width="170" Height="24" SelectionChanged="set_changed"/>
                            <TextBox x:Name="tb_search" Width="150" Height="24" Margin="14,0,0,0"
                                     VerticalContentAlignment="Center" ToolTip="Filter by number or name"
                                     TextChanged="search_changed"/>
                            <TextBlock Text="&#x1F50D;" VerticalAlignment="Center" Margin="6,0,0,0"/>
                        </StackPanel>

                        <GroupBox Grid.Column="1" Header="Profile" Margin="12,0,0,0" Padding="6,4,6,4">
                            <StackPanel Orientation="Horizontal">
                                <ComboBox x:Name="cb_profile" Width="170" Height="24" SelectionChanged="profile_changed"/>
                                <Button x:Name="btn_profile_save" Content="&#x1F4BE;" Width="26" Height="24" Margin="6,0,0,0"
                                        ToolTip="Save the current settings as a profile" Click="profile_save_click"/>
                                <Button x:Name="btn_profile_delete" Content="&#x2715;" Width="26" Height="24" Margin="4,0,0,0"
                                        ToolTip="Delete the selected profile" Click="profile_delete_click"/>
                            </StackPanel>
                        </GroupBox>
                    </Grid>

                    <DataGrid x:Name="dg_items" Grid.Row="1" AutoGenerateColumns="False" CanUserAddRows="False"
                              CanUserDeleteRows="False" CanUserResizeRows="False" HeadersVisibility="Column"
                              GridLinesVisibility="All" HorizontalGridLinesBrush="#E3EAF1" VerticalGridLinesBrush="#E3EAF1"
                              RowHeight="24" SelectionMode="Single" SelectionUnit="FullRow" Background="White"
                              EnableRowVirtualization="True" BorderBrush="#C5D1DC">
                        <DataGrid.Columns>
                            <DataGridTemplateColumn Width="32" CanUserResize="False" CanUserSort="False">
                                <DataGridTemplateColumn.Header>
                                    <CheckBox HorizontalAlignment="Center"
                                              ToolTip="Tick / untick all listed items"/>
                                </DataGridTemplateColumn.Header>
                                <DataGridTemplateColumn.CellTemplate>
                                    <DataTemplate>
                                        <CheckBox IsChecked="{Binding IsChecked, Mode=TwoWay, UpdateSourceTrigger=PropertyChanged}"
                                                  HorizontalAlignment="Center" VerticalAlignment="Center"/>
                                    </DataTemplate>
                                </DataGridTemplateColumn.CellTemplate>
                            </DataGridTemplateColumn>
                            <DataGridTextColumn Header="Sheet Number" Binding="{Binding Number}" IsReadOnly="True" Width="115"/>
                            <DataGridTextColumn Header="Sheet Name" Binding="{Binding Name}" IsReadOnly="True" Width="220"/>
                            <DataGridTextColumn Header="Revision" Binding="{Binding Revision}" IsReadOnly="True" Width="85"/>
                            <DataGridTextColumn Header="Size" Binding="{Binding Size}" IsReadOnly="True" Width="75"/>
                            <DataGridTextColumn Header="Orientation" Binding="{Binding Orientation}" IsReadOnly="True" Width="95"/>
                            <DataGridTextColumn Binding="{Binding CustomName, Mode=TwoWay}" Width="*">
                                <DataGridTextColumn.Header>
                                    <DockPanel LastChildFill="True">
                                        <Button DockPanel.Dock="Right" Content="&#x270E;" Width="22" Height="20" Margin="8,0,0,0"
                                                ToolTip="Set a naming rule for all names in this list (tokens such as {number}, {name}, {revision})"/>
                                        <TextBlock Text="Custom Sheet Name" VerticalAlignment="Center"/>
                                    </DockPanel>
                                </DataGridTextColumn.Header>
                            </DataGridTextColumn>
                        </DataGrid.Columns>
                    </DataGrid>
                </Grid>
            </TabItem>

            <!-- ================= FORMATS ================= -->
            <TabItem x:Name="tab_formats" Header="Formats" Padding="22,4">
                <Grid Margin="10,12,10,8" Background="White">
                    <Grid.RowDefinitions>
                        <RowDefinition Height="Auto"/>
                        <RowDefinition Height="*"/>
                    </Grid.RowDefinitions>

                    <StackPanel Grid.Row="0" Orientation="Horizontal" Margin="4,0,0,14">
                        <Grid Width="82">
                            <RadioButton x:Name="rb_fmt_pdf" Style="{StaticResource FormatCard}" Content="PDF" GroupName="fmt"
                                         IsChecked="True" Margin="14,10,0,0" HorizontalAlignment="Left" Checked="fmt_card_checked"/>
                            <CheckBox x:Name="chk_fmt_pdf" IsChecked="True" VerticalAlignment="Top" HorizontalAlignment="Left"
                                      Margin="2,2,0,0" Click="fmt_checked_click"/>
                        </Grid>
                        <Grid Width="82">
                            <RadioButton x:Name="rb_fmt_dwg" Style="{StaticResource FormatCard}" Content="DWG" GroupName="fmt"
                                         Margin="14,10,0,0" HorizontalAlignment="Left" Checked="fmt_card_checked"/>
                            <CheckBox x:Name="chk_fmt_dwg" VerticalAlignment="Top" HorizontalAlignment="Left"
                                      Margin="2,2,0,0" Click="fmt_checked_click"/>
                        </Grid>
                        <Grid Width="82">
                            <RadioButton x:Name="rb_fmt_dgn" Style="{StaticResource FormatCard}" Content="DGN" GroupName="fmt"
                                         Margin="14,10,0,0" HorizontalAlignment="Left" Checked="fmt_card_checked"/>
                            <CheckBox x:Name="chk_fmt_dgn" VerticalAlignment="Top" HorizontalAlignment="Left"
                                      Margin="2,2,0,0" Click="fmt_checked_click"/>
                        </Grid>
                        <Grid Width="82">
                            <RadioButton x:Name="rb_fmt_dwf" Style="{StaticResource FormatCard}" Content="DWF" GroupName="fmt"
                                         Margin="14,10,0,0" HorizontalAlignment="Left" Checked="fmt_card_checked"/>
                            <CheckBox x:Name="chk_fmt_dwf" VerticalAlignment="Top" HorizontalAlignment="Left"
                                      Margin="2,2,0,0" Click="fmt_checked_click"/>
                        </Grid>
                        <Grid Width="82">
                            <RadioButton x:Name="rb_fmt_nwc" Style="{StaticResource FormatCard}" Content="NWC" GroupName="fmt"
                                         Margin="14,10,0,0" HorizontalAlignment="Left" Checked="fmt_card_checked"/>
                            <CheckBox x:Name="chk_fmt_nwc" VerticalAlignment="Top" HorizontalAlignment="Left"
                                      Margin="2,2,0,0" Click="fmt_checked_click"/>
                        </Grid>
                        <Grid Width="82">
                            <RadioButton x:Name="rb_fmt_ifc" Style="{StaticResource FormatCard}" Content="IFC" GroupName="fmt"
                                         Margin="14,10,0,0" HorizontalAlignment="Left" Checked="fmt_card_checked"/>
                            <CheckBox x:Name="chk_fmt_ifc" VerticalAlignment="Top" HorizontalAlignment="Left"
                                      Margin="2,2,0,0" Click="fmt_checked_click"/>
                        </Grid>
                        <Grid Width="82">
                            <RadioButton x:Name="rb_fmt_img" Style="{StaticResource FormatCard}" Content="IMG" GroupName="fmt"
                                         Margin="14,10,0,0" HorizontalAlignment="Left" Checked="fmt_card_checked"/>
                            <CheckBox x:Name="chk_fmt_img" VerticalAlignment="Top" HorizontalAlignment="Left"
                                      Margin="2,2,0,0" Click="fmt_checked_click"/>
                        </Grid>
                    </StackPanel>

                    <Border Grid.Row="1" BorderBrush="#C5D1DC" BorderThickness="1" Padding="12,12,0,0" Margin="0,0,0,0">
                        <ScrollViewer VerticalScrollBarVisibility="Auto" HorizontalScrollBarVisibility="Auto">
                            <Grid>

                                <!-- PDF -->
                                <Grid x:Name="panel_pdf" Visibility="Visible">
                                    <Grid.ColumnDefinitions>
                                        <ColumnDefinition Width="*" MinWidth="380"/>
                                        <ColumnDefinition Width="*" MinWidth="380"/>
                                    </Grid.ColumnDefinitions>
                                    <Grid.RowDefinitions>
                                        <RowDefinition Height="Auto"/>
                                        <RowDefinition Height="Auto"/>
                                        <RowDefinition Height="Auto"/>
                                        <RowDefinition Height="Auto"/>
                                    </Grid.RowDefinitions>

                                    <GroupBox Grid.Row="0" Grid.Column="0" Header="Paper Size" MinHeight="110">
                                        <TextBlock TextWrapping="Wrap" Foreground="#4F6678"
                                                   Text="Set the paper size in the Create tab. Sheets keep auto-detected values from the title block."/>
                                    </GroupBox>
                                    <GroupBox Grid.Row="0" Grid.Column="1" Header="Orientation" MinHeight="110">
                                        <TextBlock TextWrapping="Wrap" Foreground="#4F6678"
                                                   Text="Views use the orientation selected in the list. Sheets keep the title block orientation automatically."/>
                                    </GroupBox>

                                    <GroupBox Grid.Row="1" Grid.Column="0" Header="Paper Placement">
                                        <StackPanel>
                                            <RadioButton x:Name="pdf_center" Content="Center" GroupName="pdf_place" IsChecked="True" Checked="ui_changed"/>
                                            <StackPanel Orientation="Horizontal" Margin="0,8,0,0">
                                                <RadioButton x:Name="pdf_offset" Content="Offset from corner" GroupName="pdf_place"
                                                             VerticalAlignment="Center" Checked="ui_changed"/>
                                                <ComboBox x:Name="cb_pdf_margin" Width="120" Margin="12,0,0,0" SelectedIndex="0"
                                                          SelectionChanged="ui_changed">
                                                    <ComboBoxItem Content="No Margin"/>
                                                    <ComboBoxItem Content="User Defined"/>
                                                </ComboBox>
                                            </StackPanel>
                                            <StackPanel Orientation="Horizontal" Margin="0,8,0,0">
                                                <TextBlock Text="X =" VerticalAlignment="Center" Margin="0,0,6,0"/>
                                                <TextBox x:Name="tb_pdf_x" Width="70" Text="0" VerticalContentAlignment="Center"/>
                                                <TextBlock Text="Y =" VerticalAlignment="Center" Margin="14,0,6,0"/>
                                                <TextBox x:Name="tb_pdf_y" Width="70" Text="0" VerticalContentAlignment="Center"/>
                                                <TextBlock Text="mm" VerticalAlignment="Center" Margin="6,0,0,0" Foreground="#6B8294"/>
                                            </StackPanel>
                                        </StackPanel>
                                    </GroupBox>
                                    <GroupBox Grid.Row="1" Grid.Column="1" Header="Hide Line Views">
                                        <StackPanel>
                                            <TextBlock Text="Using"/>
                                            <RadioButton x:Name="pdf_vector" Content="Vector Processing" GroupName="pdf_hlr" IsChecked="True" Margin="0,6,0,0"/>
                                            <RadioButton x:Name="pdf_raster" Content="Raster Processing" GroupName="pdf_hlr" Margin="0,6,0,0"/>
                                        </StackPanel>
                                    </GroupBox>

                                    <GroupBox Grid.Row="2" Grid.Column="0" Header="Zoom">
                                        <StackPanel>
                                            <RadioButton x:Name="pdf_fit" Content="Fit to page" GroupName="pdf_zoom_mode" IsChecked="True" Checked="ui_changed"/>
                                            <StackPanel Orientation="Horizontal" Margin="0,8,0,0">
                                                <RadioButton x:Name="pdf_zoom" Content="Zoom" GroupName="pdf_zoom_mode"
                                                             VerticalAlignment="Center" Checked="ui_changed"/>
                                                <TextBox x:Name="tb_pdf_zoom" Width="70" Text="100" Margin="12,0,0,0" VerticalContentAlignment="Center"/>
                                                <TextBlock Text="%" VerticalAlignment="Center" Margin="6,0,0,0" Foreground="#6B8294"/>
                                            </StackPanel>
                                        </StackPanel>
                                    </GroupBox>
                                    <GroupBox Grid.Row="2" Grid.Column="1" Header="File">
                                        <StackPanel>
                                            <StackPanel Orientation="Horizontal">
                                                <RadioButton x:Name="pdf_separate" Content="Create separate files" GroupName="pdf_file"
                                                             IsChecked="True" Checked="ui_changed"/>
                                                <RadioButton x:Name="pdf_combine" Content="Combine multiple views/sheets into a single file"
                                                             GroupName="pdf_file" Margin="16,0,0,0" Checked="ui_changed"/>
                                            </StackPanel>
                                            <TextBlock Text="File Name" Margin="0,10,0,4"/>
                                            <TextBox x:Name="tb_pdf_filename" Text="Combined" Height="24" VerticalContentAlignment="Center"/>
                                        </StackPanel>
                                    </GroupBox>

                                    <GroupBox Grid.Row="3" Grid.Column="0" Grid.ColumnSpan="2" Header="Options">
                                        <WrapPanel>
                                            <CheckBox x:Name="chk_pdf_crop" Content="Hide crop boundaries" IsChecked="True" Margin="0,0,24,0"/>
                                            <CheckBox x:Name="chk_pdf_scope" Content="Hide scope boxes" IsChecked="True" Margin="0,0,24,0"/>
                                            <CheckBox x:Name="chk_pdf_refplanes" Content="Hide ref/work planes" IsChecked="True" Margin="0,0,24,0"/>
                                            <CheckBox x:Name="chk_pdf_viewtags" Content="Hide unreferenced view tags" IsChecked="True" Margin="0,0,24,0"/>
                                            <CheckBox x:Name="chk_pdf_bluelinks" Content="View links in blue" Margin="0,0,24,0"/>
                                        </WrapPanel>
                                    </GroupBox>
                                </Grid>

                                <!-- DWG -->
                                <StackPanel x:Name="panel_dwg" Visibility="Collapsed" MaxWidth="560" HorizontalAlignment="Left">
                                    <GroupBox Header="DWG Export Setup">
                                        <StackPanel>
                                            <TextBlock Text="Predefined setup (from Revit's Export Setups)" Margin="0,0,0,4"/>
                                            <ComboBox x:Name="cb_dwg_setup" Height="24"/>
                                        </StackPanel>
                                    </GroupBox>
                                    <GroupBox Header="Views on Sheets">
                                        <CheckBox x:Name="chk_dwg_xref" Content="Export views on sheets and links as external references (one DWG per view)"/>
                                    </GroupBox>
                                    <TextBlock TextWrapping="Wrap" Foreground="#6B8294" Margin="0,0,12,0"
                                               Text="Each sheet/view is exported to its own DWG file named after the Custom Sheet Name."/>
                                </StackPanel>

                                <!-- DGN -->
                                <StackPanel x:Name="panel_dgn" Visibility="Collapsed" MaxWidth="560" HorizontalAlignment="Left">
                                    <GroupBox Header="Seed file">
                                        <StackPanel>
                                            <TextBlock Text="Optional MicroStation seed file (leave empty for Revit's default)" Margin="0,0,0,4"/>
                                            <DockPanel LastChildFill="True">
                                                <Button x:Name="btn_dgn_seed" DockPanel.Dock="Right" Content="..." Width="30" Height="24"
                                                        Margin="6,0,0,0" Click="dgn_seed_click"/>
                                                <TextBox x:Name="tb_dgn_seed" Height="24" VerticalContentAlignment="Center"/>
                                            </DockPanel>
                                        </StackPanel>
                                    </GroupBox>
                                    <TextBlock TextWrapping="Wrap" Foreground="#6B8294" Margin="0,0,12,0"
                                               Text="Each sheet/view is exported to its own DGN file named after the Custom Sheet Name."/>
                                </StackPanel>

                                <!-- DWF -->
                                <StackPanel x:Name="panel_dwf" Visibility="Collapsed" MaxWidth="560" HorizontalAlignment="Left">
                                    <GroupBox Header="Content">
                                        <StackPanel>
                                            <CheckBox x:Name="chk_dwf_props" Content="Export element properties" IsChecked="True"/>
                                            <CheckBox x:Name="chk_dwf_texture" Content="Export textures" Margin="0,6,0,0"/>
                                            <StackPanel Orientation="Horizontal" Margin="0,10,0,0">
                                                <TextBlock Text="Image quality" VerticalAlignment="Center" Margin="0,0,10,0"/>
                                                <ComboBox x:Name="cb_dwf_quality" Width="120" SelectedIndex="0">
                                                    <ComboBoxItem Content="Lossless"/>
                                                    <ComboBoxItem Content="Low"/>
                                                    <ComboBoxItem Content="Medium"/>
                                                    <ComboBoxItem Content="High"/>
                                                </ComboBox>
                                            </StackPanel>
                                        </StackPanel>
                                    </GroupBox>
                                    <GroupBox Header="File">
                                        <StackPanel>
                                            <StackPanel Orientation="Horizontal">
                                                <RadioButton x:Name="dwf_separate" Content="Create separate files" GroupName="dwf_file"
                                                             IsChecked="True" Checked="ui_changed"/>
                                                <RadioButton x:Name="dwf_combine" Content="Combine into a single file"
                                                             GroupName="dwf_file" Margin="16,0,0,0" Checked="ui_changed"/>
                                            </StackPanel>
                                            <TextBlock Text="File Name" Margin="0,10,0,4"/>
                                            <TextBox x:Name="tb_dwf_filename" Text="Combined" Height="24" VerticalContentAlignment="Center"/>
                                        </StackPanel>
                                    </GroupBox>
                                </StackPanel>

                                <!-- NWC -->
                                <StackPanel x:Name="panel_nwc" Visibility="Collapsed" MaxWidth="560" HorizontalAlignment="Left">
                                    <GroupBox Header="Navisworks options">
                                        <StackPanel>
                                            <CheckBox x:Name="chk_nwc_props" Content="Convert element properties" IsChecked="True"/>
                                            <CheckBox x:Name="chk_nwc_links" Content="Export linked files" Margin="0,6,0,0"/>
                                            <CheckBox x:Name="chk_nwc_rooms" Content="Export room geometry" Margin="0,6,0,0"/>
                                            <CheckBox x:Name="chk_nwc_levels" Content="Divide file into levels" Margin="0,6,0,0"/>
                                            <StackPanel Orientation="Horizontal" Margin="0,10,0,0">
                                                <TextBlock Text="Coordinates" VerticalAlignment="Center" Margin="0,0,10,0"/>
                                                <ComboBox x:Name="cb_nwc_coords" Width="140" SelectedIndex="0">
                                                    <ComboBoxItem Content="Shared"/>
                                                    <ComboBoxItem Content="Internal"/>
                                                </ComboBox>
                                            </StackPanel>
                                        </StackPanel>
                                    </GroupBox>
                                    <TextBlock TextWrapping="Wrap" Foreground="#6B8294" Margin="0,0,12,0"
                                               Text="Requires the Navisworks exporter add-in. Only 3D views are exported; sheets and other views are skipped."/>
                                </StackPanel>

                                <!-- IFC -->
                                <StackPanel x:Name="panel_ifc" Visibility="Collapsed" MaxWidth="560" HorizontalAlignment="Left">
                                    <GroupBox Header="IFC options">
                                        <StackPanel>
                                            <StackPanel Orientation="Horizontal">
                                                <TextBlock Text="IFC version" VerticalAlignment="Center" Margin="0,0,10,0"/>
                                                <ComboBox x:Name="cb_ifc_version" Width="240" SelectedIndex="0">
                                                    <ComboBoxItem Content="IFC 2x3 Coordination View 2.0"/>
                                                    <ComboBoxItem Content="IFC 4 Reference View"/>
                                                    <ComboBoxItem Content="IFC 4 Design Transfer View"/>
                                                    <ComboBoxItem Content="IFC 2x3"/>
                                                </ComboBox>
                                            </StackPanel>
                                            <CheckBox x:Name="chk_ifc_quantities" Content="Export base quantities" Margin="0,10,0,0"/>
                                        </StackPanel>
                                    </GroupBox>
                                    <TextBlock TextWrapping="Wrap" Foreground="#6B8294" Margin="0,0,12,0"
                                               Text="Only 3D views are exported (the model is filtered by the view); sheets and other views are skipped."/>
                                </StackPanel>

                                <!-- IMG -->
                                <StackPanel x:Name="panel_img" Visibility="Collapsed" MaxWidth="560" HorizontalAlignment="Left">
                                    <GroupBox Header="Image options">
                                        <StackPanel>
                                            <StackPanel Orientation="Horizontal">
                                                <TextBlock Text="File type" Width="90" VerticalAlignment="Center"/>
                                                <ComboBox x:Name="cb_img_type" Width="140" SelectedIndex="0">
                                                    <ComboBoxItem Content="PNG"/>
                                                    <ComboBoxItem Content="JPG"/>
                                                    <ComboBoxItem Content="BMP"/>
                                                    <ComboBoxItem Content="TIFF"/>
                                                </ComboBox>
                                            </StackPanel>
                                            <StackPanel Orientation="Horizontal" Margin="0,8,0,0">
                                                <TextBlock Text="Resolution" Width="90" VerticalAlignment="Center"/>
                                                <ComboBox x:Name="cb_img_res" Width="140" SelectedIndex="1">
                                                    <ComboBoxItem Content="72 DPI"/>
                                                    <ComboBoxItem Content="150 DPI"/>
                                                    <ComboBoxItem Content="300 DPI"/>
                                                    <ComboBoxItem Content="600 DPI"/>
                                                </ComboBox>
                                            </StackPanel>
                                            <StackPanel Orientation="Horizontal" Margin="0,8,0,0">
                                                <TextBlock Text="Pixel size" Width="90" VerticalAlignment="Center"/>
                                                <TextBox x:Name="tb_img_pixels" Width="70" Text="2048" VerticalContentAlignment="Center"/>
                                                <TextBlock Text="px (longest side)" VerticalAlignment="Center" Margin="6,0,0,0" Foreground="#6B8294"/>
                                            </StackPanel>
                                        </StackPanel>
                                    </GroupBox>
                                </StackPanel>

                            </Grid>
                        </ScrollViewer>
                    </Border>
                </Grid>
            </TabItem>

            <!-- ================= CREATE ================= -->
            <TabItem x:Name="tab_create" Header="Create" Padding="22,4">
                <Grid Margin="10,10,10,8" Background="White">
                    <Grid.RowDefinitions>
                        <RowDefinition Height="Auto"/>
                        <RowDefinition Height="Auto"/>
                        <RowDefinition Height="*"/>
                    </Grid.RowDefinitions>

                    <Grid Grid.Row="0" Margin="0,0,0,10">
                        <Grid.ColumnDefinitions>
                            <ColumnDefinition Width="*"/>
                            <ColumnDefinition Width="340"/>
                        </Grid.ColumnDefinitions>

                        <GroupBox Grid.Column="0" Header="Export Rules" Padding="8,8,8,8">
                            <StackPanel>
                                <DockPanel LastChildFill="True">
                                    <Button x:Name="btn_browse" DockPanel.Dock="Right" Content="..." Width="30" Height="26"
                                            Margin="6,0,0,0" Click="browse_click"/>
                                    <TextBox x:Name="tb_path" Height="26" VerticalContentAlignment="Center"
                                             Text="%documents%\Sheet Exports\%Y%m%d"/>
                                </DockPanel>
                                <TextBlock Margin="0,6,0,8" Foreground="#6B8294" TextWrapping="Wrap"
                                           Text="Supports native variables like %UserProfile%, %documents%, %Y, %m, %d, %H, %M and %S."/>
                                <RadioButton x:Name="rb_same_folder" Content="Save all files in the same folder location" GroupName="folders"/>
                                <RadioButton x:Name="rb_split_folder" Content="Save and split files by file format" GroupName="folders"
                                             IsChecked="True" Margin="0,6,0,0"/>
                                <CheckBox x:Name="chk_open_folder" Content="Open the output folder when finished" IsChecked="True" Margin="0,10,0,0"/>
                            </StackPanel>
                        </GroupBox>

                        <GroupBox Grid.Column="1" Header="Progress" Margin="0,0,0,12" Padding="8,8,8,8">
                            <StackPanel>
                                <ProgressBar x:Name="progress_bar" Height="18" Minimum="0" Maximum="100" Value="0"
                                             Foreground="{StaticResource AccentBrush}"/>
                                <TextBlock x:Name="txt_progress_title" Text="Idle." FontWeight="Bold" Margin="0,8,0,0"/>
                                <TextBlock x:Name="txt_progress_msg" Text="Start Create to see live export progress."
                                           Foreground="#6B8294" TextWrapping="Wrap" Margin="0,2,0,0"/>
                            </StackPanel>
                        </GroupBox>
                    </Grid>

                    <Button x:Name="btn_paper" Grid.Row="1" Content="Paper Size and Orientation" HorizontalAlignment="Left"
                            Padding="14,6" Margin="0,0,0,10" Click="paper_click"
                            ToolTip="Set paper size / orientation for the ticked rows"/>

                    <DataGrid x:Name="dg_create" Grid.Row="2" AutoGenerateColumns="False" CanUserAddRows="False"
                              CanUserDeleteRows="False" CanUserResizeRows="False" HeadersVisibility="Column"
                              GridLinesVisibility="All" HorizontalGridLinesBrush="#E3EAF1" VerticalGridLinesBrush="#E3EAF1"
                              RowHeight="24" SelectionMode="Single" SelectionUnit="FullRow" Background="White"
                              EnableRowVirtualization="True" IsReadOnly="False" BorderBrush="#C5D1DC">
                        <DataGrid.Columns>
                            <DataGridTemplateColumn Width="32" CanUserResize="False" CanUserSort="False">
                                <DataGridTemplateColumn.Header>
                                    <CheckBox IsChecked="True" HorizontalAlignment="Center"/>
                                </DataGridTemplateColumn.Header>
                                <DataGridTemplateColumn.CellTemplate>
                                    <DataTemplate>
                                        <CheckBox IsChecked="{Binding IsChecked, Mode=TwoWay, UpdateSourceTrigger=PropertyChanged}"
                                                  HorizontalAlignment="Center" VerticalAlignment="Center"/>
                                    </DataTemplate>
                                </DataGridTemplateColumn.CellTemplate>
                            </DataGridTemplateColumn>
                            <DataGridTextColumn Header="View/Sheet Number" Binding="{Binding Number}" IsReadOnly="True" Width="150"/>
                            <DataGridTextColumn Header="View/Sheet Name" Binding="{Binding Name}" IsReadOnly="True" Width="300"/>
                            <DataGridTextColumn Header="Format" Binding="{Binding Format}" IsReadOnly="True" Width="90"/>
                            <DataGridTextColumn Header="Size" Binding="{Binding Size}" IsReadOnly="True" Width="90"/>
                            <DataGridTextColumn Header="Orientation" Binding="{Binding Orientation}" IsReadOnly="True" Width="110"/>
                            <DataGridTextColumn Header="Progress" Binding="{Binding Progress}" IsReadOnly="True" Width="*"/>
                        </DataGrid.Columns>
                    </DataGrid>
                </Grid>
            </TabItem>
        </TabControl>

        <!-- ================= BOTTOM BAR ================= -->
        <Grid Grid.Row="1" Margin="0,10,0,0">
            <Grid.ColumnDefinitions>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="Auto"/>
            </Grid.ColumnDefinitions>
            <StackPanel Grid.Column="0" VerticalAlignment="Center">
                <TextBlock x:Name="tb_status1" Text="0 sheets and 0 views selected. Total: 0"/>
                <TextBlock x:Name="tb_status2" Foreground="#6B8294" Margin="0,2,0,0"
                           Text="Select at least one sheet/view in Selection before using Create."/>
            </StackPanel>
            <StackPanel Grid.Column="1" Orientation="Horizontal">
                <Button x:Name="btn_back" Content="Back" Style="{StaticResource NavButton}" Click="back_click"/>
                <Button x:Name="btn_next" Content="Next" Style="{StaticResource NavButton}" Click="next_click"/>
                <Button x:Name="btn_cancel" Content="Cancel" Style="{StaticResource NavButton}" Visibility="Collapsed" Click="cancel_click"/>
                <Button x:Name="btn_create" Content="Create" Style="{StaticResource PrimaryButton}" Visibility="Collapsed" Click="create_click"/>
            </StackPanel>
        </Grid>
        </Grid>
    </Grid>
</Window>
'''


# ============================================================ helpers
def id_val(eid):
    try:
        return eid.Value            # Revit 2024+
    except AttributeError:
        return eid.IntegerValue


def sanitize(text):
    text = re.sub(INVALID_CHARS, "-", text or "")
    text = re.sub(r"\s+", " ", text).strip().rstrip(".")
    return text


def pretty_enum(text):
    return re.sub(r"(?<!^)(?=[A-Z])", " ", str(text))


def param_text(elem, name):
    try:
        p = elem.LookupParameter(name)
    except Exception:
        return None
    if p is None:
        return None
    try:
        if p.StorageType == DB.StorageType.String:
            return p.AsString() or ""
        return p.AsValueString() or ""
    except Exception:
        return ""


def builtin_text(elem, bip):
    try:
        p = elem.get_Parameter(bip)
        if p is None:
            return ""
        if p.StorageType == DB.StorageType.String:
            return p.AsString() or ""
        return p.AsValueString() or ""
    except Exception:
        return ""


def match_paper(w, h):
    short_side, long_side = sorted((w, h))
    for label, pw, ph, _ in PAPERS:
        if abs(short_side - pw) <= 4 and abs(long_side - ph) <= 4:
            return label
    return "{}x{}".format(int(round(short_side)), int(round(long_side)))


def expand_path(text):
    """Expand %UserProfile%, %documents%, %Y %m %d %H %M %S and %ENV% variables."""
    now = datetime.datetime.now()
    profile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    docs = os.path.join(profile, "Documents")
    try:
        import System
        docs = (System.Environment.GetFolderPath(
            System.Environment.SpecialFolder.MyDocuments) or docs)
    except Exception:
        pass
    out = text or ""
    out = re.sub(r"%userprofile%", lambda m: profile, out, flags=re.I)
    out = re.sub(r"%documents%", lambda m: docs, out, flags=re.I)
    out = re.sub(r"%([YmdHMS])", lambda m: now.strftime("%" + m.group(1)), out)
    out = os.path.expandvars(out)
    return os.path.normpath(out)


def profiles_file():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "SheetTools")
    if not os.path.isdir(folder):
        os.makedirs(folder)
    return os.path.join(folder, "profiles.json")


def load_profiles():
    try:
        with open(profiles_file(), "r") as f:
            return json.load(f)
    except Exception:
        return {}


def save_profiles(data):
    try:
        with open(profiles_file(), "w") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


def build_name(rule, item, index, now):
    info = doc.ProjectInformation
    elem = item.elem
    tokens = {
        "number": item.Number,
        "name": item.Name,
        "revision": item.Revision,
        "rev_date": (builtin_text(elem, DB.BuiltInParameter.SHEET_CURRENT_REVISION_DATE)
                     if not item.is_view else ""),
        "project_number": info.Number or "",
        "project_name": info.Name or "",
        "date": now.strftime("%Y%m%d"),
        "time": now.strftime("%H%M"),
        "index": "{:03d}".format(index),
    }

    def repl(m):
        key = m.group(1)
        if key.lower() in tokens:
            return tokens[key.lower()]
        val = param_text(elem, key)
        if val is None:
            val = param_text(info, key)
        return val if val is not None else ""

    name = sanitize(re.sub(r"\{([^{}]+)\}", repl, rule))
    return name or sanitize(item.Number) or sanitize(item.Name)


def _parameter_number(elem, names):
    """Read a numeric parameter without asking Revit for view geometry."""
    for name in names:
        try:
            p = elem.LookupParameter(name)
            if p and p.HasValue:
                try:
                    return p.AsDouble()
                except Exception:
                    try:
                        return float(p.AsValueString())
                    except Exception:
                        pass
        except Exception:
            pass
    return None


def _sheet_revision(sheet):
    """Read revision text from sheet parameters; no sheet graphics are accessed."""
    for enum_name in ("SHEET_CURRENT_REVISION", "SHEET_CURRENT_REVISION_NUM"):
        try:
            bip = getattr(DB.BuiltInParameter, enum_name)
            value = builtin_text(sheet, bip)
            if value:
                return value
        except Exception:
            pass
    # Fallback to revision ids. This is parameter/element access only.
    try:
        ids = list(sheet.GetAllRevisionIds())
        if ids:
            rev = doc.GetElement(ids[-1])
            if rev:
                try:
                    return rev.RevisionNumber or ""
                except Exception:
                    return param_text(rev, "Revision Number") or ""
    except Exception:
        pass
    return ""


def _collect_titleblock_metadata():
    """Collect title blocks once for the whole document, not once per sheet view.

    A document-wide collector avoids FilteredElementCollector(doc, sheet.Id),
    which can force Revit to generate graphics for each sheet.
    """
    result = {}
    try:
        collector = (DB.FilteredElementCollector(doc)
                     .OfCategory(DB.BuiltInCategory.OST_TitleBlocks)
                     .WhereElementIsNotElementType())
        for tb in collector:
            try:
                owner_id = tb.OwnerViewId
                key = id_val(owner_id)
                symbol = doc.GetElement(tb.GetTypeId())
                # Width/height are read from family type parameters. No BoundingBox,
                # Outline, geometry extraction or view-scoped collector is used.
                w = _parameter_number(symbol, ("Sheet Width", "SHEET_WIDTH", "Width")) if symbol else None
                h = _parameter_number(symbol, ("Sheet Height", "SHEET_HEIGHT", "Height")) if symbol else None
                if w is None or h is None:
                    w = _parameter_number(tb, ("Sheet Width", "SHEET_WIDTH", "Width"))
                    h = _parameter_number(tb, ("Sheet Height", "SHEET_HEIGHT", "Height"))
                if w is None or h is None or w <= 0 or h <= 0:
                    continue
                old = result.get(key)
                if old is None or (w * h) > (old[0] * old[1]):
                    result[key] = (w, h)
            except Exception as ex:
                log("Skip titleblock metadata: {}".format(ex))
    except Exception as ex:
        log("Titleblock metadata collector unavailable: {}".format(ex))
    return result


# ============================================================ data items
class Item(forms.Reactive):
    """One sheet or view in the Selection tab."""

    def __init__(self, owner, elem, is_view, number, name, revision, size, orient):
        self._owner = owner
        self.elem = elem
        self.is_view = is_view
        self._number = number
        self._name = name
        self._revision = revision
        self._size = size
        self._orient = orient
        self._custom = number
        self._checked = False
        self.size_user = False        # True once size was chosen manually
        self.UniqueId = elem.UniqueId

    @property
    def Number(self):
        return self._number

    @property
    def Name(self):
        return self._name

    @property
    def Revision(self):
        return self._revision

    @property
    def SheetVis(self):
        return Visibility.Collapsed if self.is_view else Visibility.Visible

    @property
    def ViewVis(self):
        return Visibility.Visible if self.is_view else Visibility.Collapsed

    @forms.reactive
    def IsChecked(self):
        return self._checked

    @IsChecked.setter
    def IsChecked(self, value):
        self._checked = bool(value)
        self._owner.on_check_changed()

    @forms.reactive
    def Size(self):
        return self._size

    @Size.setter
    def Size(self, value):
        self._size = value

    @forms.reactive
    def Orientation(self):
        return self._orient

    @Orientation.setter
    def Orientation(self, value):
        self._orient = value

    @forms.reactive
    def CustomName(self):
        return self._custom

    @CustomName.setter
    def CustomName(self, value):
        self._custom = value


class ExportRow(forms.Reactive):
    """One (item, format) row in the Create tab."""

    def __init__(self, item, fmt, supported, note):
        self.item = item
        self._fmt = fmt
        self._checked = bool(supported)
        self._size = item.Size
        self._orient = item.Orientation
        self._progress = "" if supported else note
        self.supported = supported

    @property
    def Number(self):
        return self.item.Number

    @property
    def Name(self):
        return self.item.Name

    @property
    def Format(self):
        return self._fmt

    @forms.reactive
    def IsChecked(self):
        return self._checked

    @IsChecked.setter
    def IsChecked(self, value):
        self._checked = bool(value)

    @forms.reactive
    def Size(self):
        return self._size

    @Size.setter
    def Size(self, value):
        self._size = value

    @forms.reactive
    def Orientation(self):
        return self._orient

    @Orientation.setter
    def Orientation(self, value):
        self._orient = value

    @forms.reactive
    def Progress(self):
        return self._progress

    @Progress.setter
    def Progress(self, value):
        self._progress = value


# ============================================================ custom naming rule dialog
NAMING_XAML = r'''<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
 xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" Title="Setup Naming Rules"
 Width="960" Height="650" MinWidth="820" MinHeight="560"
 WindowStartupLocation="CenterOwner" FontFamily="Segoe UI" FontSize="12" Background="#EFF3F8">
 <Grid Margin="10">
  <Grid.RowDefinitions><RowDefinition Height="Auto"/><RowDefinition Height="*"/><RowDefinition Height="Auto"/><RowDefinition Height="Auto"/></Grid.RowDefinitions>
  <TextBlock Grid.Row="0" Text="Select fields for file name rules. Each exported file name is generated from top to bottom." Margin="0,0,0,10"/>
  <Grid Grid.Row="1">
   <Grid.ColumnDefinitions><ColumnDefinition Width="260"/><ColumnDefinition Width="60"/><ColumnDefinition Width="*"/></Grid.ColumnDefinitions>
   <DockPanel Grid.Column="0">
    <StackPanel DockPanel.Dock="Top">
     <TextBlock Text="Parameter Type:" Margin="0,0,0,4"/>
     <ComboBox x:Name="cb_type" Height="26" Margin="0,0,0,8" SelectionChanged="type_changed"/>
    </StackPanel>
    <ListBox x:Name="lb_parameters"/>
   </DockPanel>
   <StackPanel Grid.Column="1" VerticalAlignment="Center" HorizontalAlignment="Center">
    <Button x:Name="btn_add" Content="→" Width="42" Height="30" Margin="0,0,0,8" Click="add_click"/>
    <Button x:Name="btn_remove" Content="←" Width="42" Height="30" Click="remove_click"/>
   </StackPanel>
   <DockPanel Grid.Column="2">
    <TextBlock DockPanel.Dock="Top" Text="Name Parameters (In Order)" Margin="0,0,0,5"/>
    <DataGrid x:Name="dg_rules" AutoGenerateColumns="False" CanUserAddRows="False" CanUserDeleteRows="False"
      SelectionMode="Single" SelectionUnit="FullRow" HeadersVisibility="Column" RowHeight="26"
      GridLinesVisibility="All" Background="White" EnableRowVirtualization="True">
     <DataGrid.Columns>
      <DataGridTextColumn Header="Name" Binding="{Binding Name}" IsReadOnly="True" Width="*"/>
      <DataGridTextColumn Header="Prefix" Binding="{Binding Prefix, UpdateSourceTrigger=PropertyChanged}" Width="100"/>
      <DataGridTextColumn Header="Sample Value" Binding="{Binding Sample}" IsReadOnly="True" Width="125"/>
      <DataGridTextColumn Header="Suffix" Binding="{Binding Suffix, UpdateSourceTrigger=PropertyChanged}" Width="100"/>
      <DataGridTextColumn Header="Separator" Binding="{Binding Separator, UpdateSourceTrigger=PropertyChanged}" Width="90"/>
     </DataGrid.Columns>
    </DataGrid>
   </DockPanel>
  </Grid>
  <Grid Grid.Row="2" Margin="0,10,0,0">
   <Grid.ColumnDefinitions><ColumnDefinition Width="*"/><ColumnDefinition Width="Auto"/></Grid.ColumnDefinitions>
   <StackPanel Grid.Column="0">
    <StackPanel Orientation="Horizontal">
     <TextBlock Text="Custom text" VerticalAlignment="Center" Margin="0,0,8,0"/>
     <TextBox x:Name="tb_custom" Width="198" Height="26" VerticalContentAlignment="Center"/>
     <Button x:Name="btn_custom" Content="Add" Width="48" Height="26" Margin="8,0,0,0" Click="custom_click"/>
    </StackPanel>
    <StackPanel Orientation="Horizontal" Margin="0,10,0,0">
     <TextBlock Text="Preview of value:" VerticalAlignment="Center" Margin="0,0,10,0"/>
     <TextBox x:Name="tb_preview" Height="26" IsReadOnly="True" VerticalContentAlignment="Center"/>
    </StackPanel>
   </StackPanel>
   <WrapPanel Grid.Column="1" VerticalAlignment="Bottom" HorizontalAlignment="Right">
    <Button x:Name="btn_top" Content="Top" Width="48" Height="28" Margin="4" Click="top_click"/>
    <Button x:Name="btn_up" Content="Up" Width="48" Height="28" Margin="4" Click="up_click"/>
    <Button x:Name="btn_down" Content="Down" Width="54" Height="28" Margin="4" Click="down_click"/>
    <Button x:Name="btn_bottom" Content="Bottom" Width="58" Height="28" Margin="4" Click="bottom_click"/>
    <Button x:Name="btn_clear" Content="Clear" Width="52" Height="28" Margin="4" Click="clear_click"/>
    <Button x:Name="btn_reset" Content="Reset" Width="54" Height="28" Margin="4" Click="reset_click"/>
   </WrapPanel>
  </Grid>
  <Grid Grid.Row="3" Margin="0,10,0,0">
   <Grid.ColumnDefinitions><ColumnDefinition Width="*"/><ColumnDefinition Width="Auto"/></Grid.ColumnDefinitions>
   <StackPanel Grid.Column="0" Orientation="Horizontal" VerticalAlignment="Center">
    <CheckBox x:Name="chk_date" Content="Append date suffix" Margin="0,0,18,0"/>
    <CheckBox x:Name="chk_time" Content="Append time suffix"/>
   </StackPanel>
   <StackPanel Grid.Column="1" Orientation="Horizontal" HorizontalAlignment="Right">
    <Button x:Name="btn_ok" Content="OK" Width="88" Height="30" Margin="0,0,8,0" IsDefault="True" Click="ok_click"/>
    <Button x:Name="btn_cancel" Content="Cancel" Width="88" Height="30" IsCancel="True"/>
   </StackPanel>
  </Grid>
 </Grid>
</Window>'''

class NameRuleRow(forms.Reactive):
    def __init__(self, name, key, sample="", prefix="", suffix="", separator=""):
        self.Name, self.Key, self.Sample = name, key, sample
        self._prefix, self._suffix, self._separator = prefix, suffix, separator
    @forms.reactive
    def Prefix(self): return self._prefix
    @Prefix.setter
    def Prefix(self, v): self._prefix = v or ""
    @forms.reactive
    def Suffix(self): return self._suffix
    @Suffix.setter
    def Suffix(self, v): self._suffix = v or ""
    @forms.reactive
    def Separator(self): return self._separator
    @Separator.setter
    def Separator(self, v): self._separator = v or ""

class NamingRuleWindow(forms.WPFWindow):
    def __init__(self, owner, items, mode, initial_rule):
        forms.WPFWindow.__init__(self, NAMING_XAML, literal_string=True)
        self.Owner = owner
        self.items = items
        self.mode = mode
        self.result_rule = None
        self.rows = ObservableCollection[object]()
        self._loading = True
        self.cb_type.Items.Add("Sheets")
        self.cb_type.Items.Add("Views")
        self.cb_type.SelectedIndex = 0 if mode == "sheets" else 1
        self.dg_rules.ItemsSource = self.rows
        self._populate_parameters()
        self._load_initial(initial_rule)
        self._loading = False
        self._preview()

    def _sample_element(self):
        return self.items[0].elem if self.items else None

    def _populate_parameters(self):
        self.lb_parameters.Items.Clear()
        elem = self._sample_element()
        names = set(["Name", "Sheet Number" if self.mode == "sheets" else "View Type"])
        if elem:
            try:
                for p in elem.Parameters:
                    try:
                        if p.Definition and p.Definition.Name:
                            names.add(p.Definition.Name)
                    except Exception: pass
            except Exception: pass
        for n in sorted(names, key=lambda x: x.lower()):
            self.lb_parameters.Items.Add(n)

    def _value_for(self, item, key):
        if key == "__custom__": return ""
        if key == "Name": return item.Name
        if key == "Sheet Number": return item.Number if not item.is_view else ""
        if key == "View Type": return item.Number if item.is_view else ""
        val = param_text(item.elem, key)
        if val is None and key in ("Current Revision", "Revision"):
            # Revision is deliberately not populated during startup. Resolve it
            # only when the user explicitly adds this parameter to a naming rule.
            try:
                return param_text(item.elem, key) or ""
            except Exception:
                return ""
        if val is None:
            val = param_text(doc.ProjectInformation, key)
        return val or ""

    def _load_initial(self, rule):
        # Accept both the original token rule and the new component-based profile format.
        if isinstance(rule, dict) and "components" in rule:
            for d in rule.get("components", []):
                key = d.get("key", "")
                sample = d.get("name", "") if key == "__custom__" else (self._value_for(self.items[0], key) if self.items else "")
                self.rows.Add(NameRuleRow(d.get("name", key), key, sample,
                    d.get("prefix", ""), d.get("suffix", ""), d.get("separator", "")))
            self.chk_date.IsChecked = bool(rule.get("date"))
            self.chk_time.IsChecked = bool(rule.get("time"))
        else:
            self.rows.Add(NameRuleRow("Custom rule", "__legacy__", rule or "{number}", "", "", ""))
            self.chk_date.IsChecked = False
            self.chk_time.IsChecked = False

    def _preview(self):
        try:
            self.dg_rules.CommitEdit()
            self.dg_rules.CommitEdit()
        except Exception: pass
        item = self.items[0] if self.items else None
        parts = []
        for r in self.rows:
            if r.Key == "__legacy__":
                val = build_name(r.Sample, item, 1, datetime.datetime.now()) if item else r.Sample
            else:
                val = self._value_for(item, r.Key) if item else r.Sample
            if val or r.Prefix or r.Suffix:
                parts.append((r.Separator or "") + (r.Prefix or "") + (val or "") + (r.Suffix or ""))
        result = "".join(parts)
        if self.chk_date.IsChecked: result += "_" + datetime.datetime.now().strftime("%Y%m%d")
        if self.chk_time.IsChecked: result += "_" + datetime.datetime.now().strftime("%H%M")
        self.tb_preview.Text = sanitize(result)

    def _add(self, name, key):
        if any(r.Key == key for r in self.rows): return
        sample = self._value_for(self.items[0], key) if self.items else ""
        self.rows.Add(NameRuleRow(name, key, sample))
        self._preview()

    def type_changed(self, sender, args):
        if not self._loading: self._populate_parameters()
    def add_click(self, sender, args):
        if self.lb_parameters.SelectedItem is not None:
            name = str(self.lb_parameters.SelectedItem)
            key = "number" if name in ("Sheet Number", "View Type") else name.lower() if name == "Name" else name
            if name == "Sheet Number": key = "Sheet Number"
            if name == "View Type": key = "View Type"
            self._add(name, key)
    def remove_click(self, sender, args):
        i = self.dg_rules.SelectedIndex
        if i >= 0: self.rows.RemoveAt(i); self._preview()
    def custom_click(self, sender, args):
        val = (self.tb_custom.Text or "").strip()
        if val: self._add(val, "__custom__"); self.tb_custom.Clear()
    def _move(self, target):
        i = self.dg_rules.SelectedIndex
        if i < 0 or i >= self.rows.Count: return
        row = self.rows[i]; self.rows.RemoveAt(i); target = max(0, min(target, self.rows.Count))
        self.rows.Insert(target, row); self.dg_rules.SelectedIndex = target
    def top_click(self, s, a): self._move(0)
    def up_click(self, s, a): self._move(self.dg_rules.SelectedIndex - 1)
    def down_click(self, s, a): self._move(self.dg_rules.SelectedIndex + 1)
    def bottom_click(self, s, a): self._move(self.rows.Count - 1)
    def clear_click(self, s, a): self.rows.Clear(); self._preview()
    def reset_click(self, s, a):
        self.rows.Clear(); self._add("Sheet Number" if self.mode == "sheets" else "Name", "Sheet Number" if self.mode == "sheets" else "name")
    def ok_click(self, sender, args):
        self._preview()
        rule = []
        for r in self.rows:
            rule.append({"name": r.Name, "key": r.Key, "prefix": r.Prefix,
                         "suffix": r.Suffix, "separator": r.Separator})
        self.result_rule = {"components": rule, "date": bool(self.chk_date.IsChecked),
                            "time": bool(self.chk_time.IsChecked)}
        self.DialogResult = True
        self.Close()


def build_component_name(rule, item, index, now):
    if not isinstance(rule, dict) or "components" not in rule:
        return build_name(rule, item, index, now)
    parts = []
    for c in rule.get("components", []):
        key = c.get("key", "")
        if key == "__custom__": value = c.get("name", "")
        elif key == "__legacy__": value = build_name(c.get("name", "{number}"), item, index, now)
        elif key == "Sheet Number": value = item.Number if not item.is_view else ""
        elif key == "View Type": value = item.Number if item.is_view else ""
        elif key == "name": value = item.Name
        elif key == "number": value = item.Number
        else:
            value = param_text(item.elem, key)
            if value is None: value = param_text(doc.ProjectInformation, key)
            if value is None: value = ""
        chunk = (c.get("prefix", "") or "") + (value or "") + (c.get("suffix", "") or "")
        if chunk: parts.append((c.get("separator", "") or "") + chunk)
    result = "".join(parts)
    if rule.get("date"): result += "_" + now.strftime("%Y%m%d")
    if rule.get("time"): result += "_" + now.strftime("%H%M")
    return sanitize(result) or sanitize(item.Number) or sanitize(item.Name)

# ============================================================ window
class ExporterWindow(forms.WPFWindow):
    _ready = False
    _busy = False
    _bulk = False
    _running = False
    _cancel = False

    def __init__(self):
        forms.WPFWindow.__init__(self, XAML, literal_string=True)
        self._set_window_icon()
        self._wire_header_events()
        log('xaml loaded')

        self.mode = "sheets"
        self.active_format = "PDF"
        self.rules = dict(DEFAULT_RULES)
        self.combined_names = {"PDF": "Combined", "DWF": "Combined"}
        self.sheet_items = []
        self.view_items = None
        self.visible_items = []
        self.create_rows = None
        self.set_ids = {}

        self.panels = {}
        for f in FORMATS:
            self.panels[f] = getattr(self, "panel_" + f.lower())

        self._busy = True
        self._load_sheets()
        self._load_sets()
        self._load_dwg_setups()
        self._reload_profile_list()
        self.populate_filter()
        self._busy = False

        last = load_profiles().get("__last__")
        if last:
            self.apply_state(last, with_selection=False)

        log('data loaded')
        self._ready = True
        self.fmt_card_checked(None, None)
        self.ui_changed(None, None)
        self.refresh_list()
        self.update_status()

    def _wire_header_events(self):
        """Events of controls inside DataGrid headers cannot be declared in XAML."""
        try:
            from System.Windows.Controls import Button
            self.dg_items.Columns[0].Header.Click += self.chk_all_click
            self.dg_create.Columns[0].Header.Click += self.chk_create_all_click
            for ch in self.dg_items.Columns[6].Header.Children:
                if isinstance(ch, Button):
                    ch.Click += self.rule_click
        except Exception:
            report_error("_wire_header_events")

    def _set_window_icon(self):
        """Use icon.png (next to this script) as the window icon, if present."""
        try:
            path = script.get_bundle_file("icon.png")
            if path and os.path.exists(path):
                from System import Uri
                from System.Windows.Media.Imaging import BitmapImage, BitmapCacheOption
                bmp = BitmapImage()
                bmp.BeginInit()
                bmp.UriSource = Uri(path)
                bmp.CacheOption = BitmapCacheOption.OnLoad
                bmp.EndInit()
                self.Icon = bmp
        except Exception:
            pass

    # ------------------------------------------------------- loading data
    def _load_sheets(self):
        """Load sheet identity and lightweight metadata without generating sheet graphics.

        The collector is document-wide. Revision comes from sheet/revision parameters;
        paper size and orientation come from title-block type parameters. The method
        deliberately never accesses Outline, BoundingBox, Geometry or a sheet-scoped
        FilteredElementCollector.
        """
        col = (DB.FilteredElementCollector(doc)
               .OfClass(DB.ViewSheet)
               .WhereElementIsNotElementType())

        # One document-wide pass for all title blocks, instead of one collector per sheet.
        titleblock_data = _collect_titleblock_metadata()
        items = []
        for sheet in col:
            try:
                number = sheet.SheetNumber
                name = sheet.Name
                revision = _sheet_revision(sheet)
                size, orient = "", ""
                dims = titleblock_data.get(id_val(sheet.Id))
                if dims:
                    w_mm = dims[0] * FT_TO_MM
                    h_mm = dims[1] * FT_TO_MM
                    size = match_paper(w_mm, h_mm)
                    orient = "Landscape" if w_mm >= h_mm else "Portrait"
                items.append(Item(self, sheet, False, number, name,
                                  revision, size, orient))
            except Exception as ex:
                log("Skip sheet while reading metadata: {}".format(ex))
        items.sort(key=lambda item: item.Number)
        self.sheet_items = items
        self.apply_rule(items, self.rules["sheets"])

    def _load_views(self):
        """Load view names only when the user switches to the Views mode."""
        if self.view_items is not None:
            return
        skip = set(["ProjectBrowser", "SystemBrowser", "Internal", "Undefined", "DrawingSheet"])
        items = []
        col = DB.FilteredElementCollector(doc).OfClass(DB.View).WhereElementIsNotElementType()
        for view in col:
            try:
                if view.IsTemplate or isinstance(view, DB.ViewSheet):
                    continue
                view_type = str(view.ViewType)
                if view_type in skip:
                    continue
                # CanBePrinted is intentionally not queried during listing;
                # it is not needed to display a view's name/type.
                items.append(Item(self, view, True, pretty_enum(view_type),
                                  view.Name, "", "A3", "Landscape"))
            except Exception as ex:
                log("Skip view while reading basic data: {}".format(ex))
        items.sort(key=lambda item: (item.Number, item.Name))
        self.view_items = items
        self.apply_rule(items, self.rules["views"])

    def _load_sets(self):
        self.cb_set.Items.Clear()
        self.cb_set.Items.Add("<None>")
        try:
            sets = list(DB.FilteredElementCollector(doc).OfClass(DB.ViewSheetSet))
        except Exception:
            sets = []
        for s in sorted(sets, key=lambda x: x.Name):
            self.cb_set.Items.Add(s.Name)
            try:
                self.set_ids[s.Name] = set(id_val(v.Id) for v in s.Views)
            except Exception:
                self.set_ids[s.Name] = set()
        self.cb_set.SelectedIndex = 0

    def _load_dwg_setups(self):
        self.cb_dwg_setup.Items.Clear()
        self.cb_dwg_setup.Items.Add("<Default>")
        try:
            names = list(DB.BaseExportOptions.GetPredefinedSetupNames(doc))
        except Exception:
            names = []
        for n in sorted(names):
            self.cb_dwg_setup.Items.Add(n)
        self.cb_dwg_setup.SelectedIndex = 0

    def _reload_profile_list(self, select=None):
        profiles = load_profiles()
        self.cb_profile.Items.Clear()
        for name in sorted(k for k in profiles.keys() if k != "__last__"):
            self.cb_profile.Items.Add(name)
        self.cb_profile.SelectedIndex = -1
        if select:
            for i in range(self.cb_profile.Items.Count):
                if str(self.cb_profile.Items[i]) == select:
                    self.cb_profile.SelectedIndex = i

    # ------------------------------------------------------- pump / misc
    def pump(self):
        """Let WPF repaint and process input during long loops."""
        try:
            self.Dispatcher.Invoke(Action(lambda: None), DispatcherPriority.Background)
        except Exception:
            pass

    def current_source(self):
        return self.sheet_items if self.mode == "sheets" else (self.view_items or [])

    def apply_rule(self, items, rule):
        now = datetime.datetime.now()
        for i, it in enumerate(items):
            it.CustomName = build_component_name(rule, it, i + 1, now)

    def checked_items(self):
        out = [i for i in self.sheet_items if i.IsChecked]
        out += [i for i in (self.view_items or []) if i.IsChecked]
        return out

    def selected_formats(self):
        return [f for f in FORMATS if getattr(self, "chk_fmt_" + f.lower()).IsChecked]

    # ------------------------------------------------------- selection tab
    def populate_filter(self):
        busy = self._busy
        self._busy = True
        self.cb_filter.Items.Clear()
        if self.mode == "sheets":
            options = ["All", "Selected in Revit", "Checked", "Unchecked"]
        else:
            if self.view_items is None:
                self._load_views()
            types = sorted(set(i.Number for i in self.view_items))
            options = ["All", "Checked", "Unchecked"] + types
        for o in options:
            self.cb_filter.Items.Add(o)
        self.cb_filter.SelectedIndex = 0
        self._busy = busy

    def update_headers(self):
        cols = self.dg_items.Columns
        if self.mode == "sheets":
            cols[1].Header = "Sheet Number"
            cols[2].Header = "Sheet Name"
        else:
            cols[1].Header = "View Type"
            cols[2].Header = "View Name"

    def refresh_list(self):
        src = self.current_source()
        text = (self.tb_search.Text or "").strip().lower()
        flt = str(self.cb_filter.SelectedItem) if self.cb_filter.SelectedItem is not None else "All"
        sel_ids = None
        if flt == "Selected in Revit":
            try:
                sel_ids = set(id_val(e) for e in uidoc.Selection.GetElementIds())
            except Exception:
                sel_ids = set()
        out = ObservableCollection[object]()
        shown = []
        # When a View/Sheet Set is selected, restrict the visible list to
        # members of that set. "<None>" shows the full list.
        set_ids = None
        try:
            if self.cb_set.SelectedIndex > 0:
                set_name = str(self.cb_set.SelectedItem)
                set_ids = self.set_ids.get(set_name, set())
        except Exception:
            set_ids = None

        for it in src:
            if set_ids is not None and id_val(it.elem.Id) not in set_ids:
                continue
            if text and text not in (it.Number + " " + it.Name).lower():
                continue
            if flt == "Checked" and not it.IsChecked:
                continue
            if flt == "Unchecked" and it.IsChecked:
                continue
            if sel_ids is not None and id_val(it.elem.Id) not in sel_ids:
                continue
            if self.mode == "views" and flt not in ("All", "Checked", "Unchecked", "Selected in Revit"):
                if it.Number != flt:
                    continue
            out.Add(it)
            shown.append(it)
        self.visible_items = shown
        self.dg_items.ItemsSource = out

    @safe
    def mode_changed(self, sender, args):
        if not self._ready or self._busy:
            return
        self.mode = "views" if self.rb_views.IsChecked else "sheets"
        self.populate_filter()
        self.update_headers()
        self.refresh_list()

    @safe
    def filter_changed(self, sender, args):
        if not self._ready or self._busy:
            return
        self.refresh_list()

    @safe
    def search_changed(self, sender, args):
        if not self._ready or self._busy:
            return
        self.refresh_list()

    @safe
    def set_changed(self, sender, args):
        if not self._ready or self._busy:
            return

        # A selected set filters the grid to its members and checks those
        # members. Selecting "<None>" removes the filter without changing
        # the existing check state.
        if self.cb_set.SelectedIndex > 0:
            ids = self.set_ids.get(str(self.cb_set.SelectedItem), set())
            self._bulk = True
            try:
                for it in self.current_source():
                    it.IsChecked = id_val(it.elem.Id) in ids
            finally:
                self._bulk = False
            self.on_check_changed()

        self.refresh_list()

    def chk_all_click(self, sender, args):
        state = bool(sender.IsChecked)
        self._bulk = True
        for it in self.visible_items:
            it.IsChecked = state
        self._bulk = False
        self.on_check_changed()

    def rule_click(self, sender, args):
        source = self.current_source()
        if not source:
            forms.alert("No sheets/views are available for naming rules.", title="Setup Naming Rules")
            return
        dlg = NamingRuleWindow(self, source, self.mode, self.rules[self.mode])
        if dlg.ShowDialog():
            self.rules[self.mode] = dlg.result_rule
            self.apply_rule(source, self.rules[self.mode])
            self.refresh_list()

    def on_check_changed(self):
        if self._bulk or not self._ready:
            return
        self.update_status()

    def update_status(self):
        ns = sum(1 for i in self.sheet_items if i.IsChecked)
        nv = sum(1 for i in (self.view_items or []) if i.IsChecked)
        self.tb_status1.Text = "{} sheets and {} views selected. Total: {}".format(ns, nv, ns + nv)
        self.tb_status2.Text = ("" if ns + nv else
                                "Select at least one sheet/view in Selection before using Create.")
        self.update_nav()

    def update_nav(self):
        if self._running:
            return
        total = len(self.checked_items())
        has_fmt = len(self.selected_formats()) > 0
        idx = self.tabs.SelectedIndex
        self.btn_back.IsEnabled = idx > 0
        self.btn_back.Visibility = Visibility.Visible
        self.btn_next.Visibility = Visibility.Visible if idx < 2 else Visibility.Collapsed
        self.btn_cancel.Visibility = Visibility.Visible if idx == 2 else Visibility.Collapsed
        self.btn_create.Visibility = Visibility.Visible if idx == 2 else Visibility.Collapsed
        self.btn_next.IsEnabled = (idx == 0 and total > 0) or (idx == 1 and total > 0 and has_fmt)
        self.tab_create.IsEnabled = total > 0 and has_fmt
        self.btn_create.IsEnabled = total > 0 and has_fmt

    # ------------------------------------------------------- profiles
    def collect_state(self, with_selection=True):
        st = {"controls": {}, "rules": dict(self.rules),
              "combined": {"PDF": self.combined_name("PDF"), "DWF": self.combined_name("DWF")},
              "active_format": self.active_format}
        for name, kind in CONTROLS:
            c = getattr(self, name)
            if kind == "check":
                st["controls"][name] = bool(c.IsChecked)
            elif kind == "text":
                st["controls"][name] = c.Text
            elif kind == "index":
                st["controls"][name] = c.SelectedIndex
            elif kind == "combo_text":
                st["controls"][name] = str(c.SelectedItem) if c.SelectedItem is not None else ""
        if with_selection:
            st["sheets"] = [i.Number for i in self.sheet_items if i.IsChecked]
            st["views"] = [i.UniqueId for i in (self.view_items or []) if i.IsChecked]
        return st

    def apply_state(self, st, with_selection=True):
        busy = self._busy
        self._busy = True
        for name, val in st.get("controls", {}).items():
            c = getattr(self, name, None)
            if c is None:
                continue
            try:
                kind = dict(CONTROLS).get(name)
                if kind == "check":
                    c.IsChecked = bool(val)
                elif kind == "text":
                    c.Text = val
                elif kind == "index":
                    c.SelectedIndex = int(val)
                elif kind == "combo_text":
                    for i in range(c.Items.Count):
                        if str(c.Items[i]) == val:
                            c.SelectedIndex = i
                            break
            except Exception:
                pass
        for k, v in st.get("combined", {}).items():
            self.combined_names[k] = v
        for k, v in st.get("rules", {}).items():
            if k in self.rules:
                self.rules[k] = v
        fmt = st.get("active_format")
        if fmt in FORMATS:
            getattr(self, "rb_fmt_" + fmt.lower()).IsChecked = True
        if with_selection:
            self._bulk = True
            wanted_sheets = set(st.get("sheets", []))
            for it in self.sheet_items:
                it.IsChecked = it.Number in wanted_sheets
            wanted_views = set(st.get("views", []))
            if wanted_views and self.view_items is None:
                self._load_views()
            for it in (self.view_items or []):
                it.IsChecked = it.UniqueId in wanted_views
            self._bulk = False
        self._busy = busy
        if self._ready:
            self.ui_changed(None, None)
            self.update_status()
            self.refresh_list()

    @safe
    def profile_changed(self, sender, args):
        if not self._ready or self._busy or self.cb_profile.SelectedIndex < 0:
            return
        st = load_profiles().get(str(self.cb_profile.SelectedItem))
        if st:
            self.apply_state(st, with_selection=True)

    @safe
    def profile_save_click(self, sender, args):
        name = forms.ask_for_string(default="", prompt="Profile name:", title="Save profile")
        if not name:
            return
        name = name.strip()
        if not name or name == "__last__":
            return
        profiles = load_profiles()
        profiles[name] = self.collect_state(with_selection=True)
        save_profiles(profiles)
        self._busy = True
        self._reload_profile_list(select=name)
        self._busy = False

    @safe
    def profile_delete_click(self, sender, args):
        if self.cb_profile.SelectedIndex < 0:
            return
        name = str(self.cb_profile.SelectedItem)
        if not forms.alert("Delete profile '{}'?".format(name), yes=True, no=True):
            return
        profiles = load_profiles()
        profiles.pop(name, None)
        save_profiles(profiles)
        self._busy = True
        self._reload_profile_list()
        self._busy = False

    # ------------------------------------------------------- formats tab
    @safe
    def fmt_card_checked(self, sender, args):
        if not self._ready:
            return
        for f in FORMATS:
            if getattr(self, "rb_fmt_" + f.lower()).IsChecked:
                self.active_format = f
        for f, panel in self.panels.items():
            panel.Visibility = Visibility.Visible if f == self.active_format else Visibility.Collapsed

    @safe
    def fmt_checked_click(self, sender, args):
        self.update_nav()

    def preview_name(self):
        items = self.checked_items()
        return items[0].CustomName if items else "<Custom Sheet Name>"

    def combined_name(self, key):
        tb = self.tb_pdf_filename if key == "PDF" else self.tb_dwf_filename
        return tb.Text if tb.IsEnabled else self.combined_names[key]

    def _sync_name_box(self, key, combine, tb):
        if combine:
            if not tb.IsEnabled:
                tb.IsEnabled = True
                tb.Text = self.combined_names[key]
        else:
            if tb.IsEnabled:
                self.combined_names[key] = tb.Text
            tb.IsEnabled = False
            tb.Text = self.preview_name() + ".[selected format]"

    @safe
    def ui_changed(self, sender, args):
        if not self._ready or self._busy:
            return
        offset = bool(self.pdf_offset.IsChecked)
        self.cb_pdf_margin.IsEnabled = offset
        user_def = offset and self.cb_pdf_margin.SelectedIndex == 1
        self.tb_pdf_x.IsEnabled = user_def
        self.tb_pdf_y.IsEnabled = user_def
        self.tb_pdf_zoom.IsEnabled = bool(self.pdf_zoom.IsChecked)
        self._sync_name_box("PDF", bool(self.pdf_combine.IsChecked), self.tb_pdf_filename)
        self._sync_name_box("DWF", bool(self.dwf_combine.IsChecked), self.tb_dwf_filename)

    @safe
    def dgn_seed_click(self, sender, args):
        path = forms.pick_file(file_ext="dgn")
        if path:
            self.tb_dgn_seed.Text = path

    # ------------------------------------------------------- navigation
    @safe
    def tab_changed(self, sender, args):
        if not self._ready:
            return
        if not self.tabs.Equals(args.OriginalSource):
            return                      # ignore bubbled ComboBox/DataGrid events
        idx = self.tabs.SelectedIndex
        if idx == 1:
            self.ui_changed(None, None)
        elif idx == 2:
            self.build_create_rows()
        self.update_nav()

    @safe
    def back_click(self, sender, args):
        if self.tabs.SelectedIndex > 0:
            self.tabs.SelectedIndex = self.tabs.SelectedIndex - 1

    @safe
    def next_click(self, sender, args):
        if self.tabs.SelectedIndex < 2:
            self.tabs.SelectedIndex = self.tabs.SelectedIndex + 1

    @safe
    def cancel_click(self, sender, args):
        if self._running:
            self._cancel = True
            self.txt_progress_msg.Text = "Cancelling after the current file..."
        else:
            self.Close()

    @safe
    def window_closing(self, sender, args):
        if self._running:
            args.Cancel = True
            return
        try:
            save = load_profiles()
            save["__last__"] = self.collect_state(with_selection=False)
            save_profiles(save)
        except Exception:
            pass

    # ------------------------------------------------------- create tab
    def build_create_rows(self):
        formats = self.selected_formats()
        rows = ObservableCollection[object]()
        for it in self.checked_items():
            for f in formats:
                supported, note = True, ""
                if f in ("NWC", "IFC"):
                    if it.is_view and isinstance(it.elem, DB.View3D):
                        pass
                    else:
                        supported, note = False, "3D view required"
                rows.Add(ExportRow(it, f, supported, note))
        self.create_rows = rows
        self.dg_create.ItemsSource = rows
        self.progress_bar.Value = 0
        self.txt_progress_title.Text = "Idle."
        self.txt_progress_msg.Text = "Start Create to see live export progress."

    def chk_create_all_click(self, sender, args):
        state = bool(sender.IsChecked)
        for r in (self.create_rows or []):
            if r.supported:
                r.IsChecked = state

    @safe
    def browse_click(self, sender, args):
        folder = forms.pick_folder(title="Select the output folder")
        if folder:
            self.tb_path.Text = folder

    @safe
    def paper_click(self, sender, args):
        rows = [r for r in (self.create_rows or []) if r.IsChecked]
        if not rows:
            forms.alert("No rows are ticked.")
            return
        size = forms.SelectFromList.show(
            ["Auto (title block)"] + [p[0] for p in PAPERS],
            title="Paper size for {} ticked rows".format(len(rows)),
            multiselect=False, button_name="Next")
        if not size:
            return
        orient = forms.SelectFromList.show(
            ["Auto", "Landscape", "Portrait"], title="Orientation",
            multiselect=False, button_name="Apply")
        if not orient:
            return
        for r in rows:
            it = r.item
            if size != "Auto (title block)":
                it.Size = size
                it.size_user = True
                r.Size = size
            if orient != "Auto":
                it.Orientation = orient
                r.Orientation = orient

    # ------------------------------------------------------- export core
    def set_progress(self, done, total, title, msg):
        self.progress_bar.Maximum = max(total, 1)
        self.progress_bar.Value = done
        self.txt_progress_title.Text = title
        self.txt_progress_msg.Text = msg
        self.pump()

    def file_stem(self, item, used, folder, ext):
        base = sanitize(item.CustomName) or sanitize(item.Number) or "export"
        stem, n = base, 1
        while (os.path.join(folder, stem + ext).lower() in used):
            n += 1
            stem = "{}_{}".format(base, n)
        used.add(os.path.join(folder, stem + ext).lower())
        return stem

    def combined_stem(self, key):
        text = self.combined_name(key)
        text = re.sub(r"\.?\[selected format\]", "", text or "")
        text = re.sub(r"\.(pdf|dwf)$", "", text, flags=re.I)
        return sanitize(text) or "Combined"

    @safe
    def create_click(self, sender, args):
        rows = [r for r in (self.create_rows or []) if r.IsChecked and r.supported]
        if not rows:
            forms.alert("Nothing to export: tick at least one row.")
            return
        root = expand_path(self.tb_path.Text)
        if not root:
            forms.alert("Enter an output folder in Export Rules.")
            return
        try:
            if not os.path.isdir(root):
                os.makedirs(root)
        except Exception as ex:
            forms.alert("Cannot create the output folder:\n{}\n\n{}".format(root, ex))
            return

        split = bool(self.rb_split_folder.IsChecked)
        used = set()
        jobs = self.build_jobs(rows, root, split, used)

        self._running = True
        self._cancel = False
        self.btn_create.IsEnabled = False
        self.btn_back.IsEnabled = False
        self.btn_paper.IsEnabled = False
        self.tab_selection.IsEnabled = False
        self.tab_formats.IsEnabled = False
        for r in rows:
            r.Progress = "Waiting"

        ok_rows, failed_rows, done = 0, 0, 0
        total = len(rows)
        self.set_progress(0, total, "Exporting...", "Starting")
        for job in jobs:
            if self._cancel:
                break
            fmt, jrows, folder, stem = job
            label = jrows[0].item.Number if len(jrows) == 1 else "{} files".format(len(jrows))
            self.set_progress(done, total, "Exporting {}/{}".format(done + 1, total),
                              "{}  ({})".format(label, fmt))
            for r in jrows:
                r.Progress = "Exporting..."
            self.pump()
            try:
                if not os.path.isdir(folder):
                    os.makedirs(folder)
                result = self.run_job(fmt, jrows, folder, stem)
                for r in jrows:
                    r.Progress = result or "Done"
                ok_rows += len(jrows)
            except Exception as ex:
                for r in jrows:
                    r.Progress = "Failed: {}".format(str(ex)[:120])
                failed_rows += len(jrows)
            done += len(jrows)
            try:
                self.dg_create.ScrollIntoView(jrows[-1])
            except Exception:
                pass
            self.set_progress(done, total, "Exporting {}/{}".format(done, total), "")

        self._running = False
        for r in rows:
            if r.Progress == "Waiting":
                r.Progress = "Cancelled"
        title = "Cancelled" if self._cancel else ("Completed" if not failed_rows else "Completed with errors")
        self.set_progress(done, total, title,
                          "{} succeeded, {} failed.  Output: {}".format(ok_rows, failed_rows, root))
        self.btn_back.IsEnabled = True
        self.btn_paper.IsEnabled = True
        self.tab_selection.IsEnabled = True
        self.tab_formats.IsEnabled = True
        self.update_nav()
        if self.chk_open_folder.IsChecked and ok_rows:
            try:
                os.startfile(root)
            except Exception:
                pass

    def build_jobs(self, rows, root, split, used):
        """Group rows into jobs: (format, rows, folder, file stem)."""
        jobs = []
        combine = {"PDF": bool(self.pdf_combine.IsChecked), "DWF": bool(self.dwf_combine.IsChecked)}
        for f in FORMATS:
            frows = [r for r in rows if r.Format == f]
            if not frows:
                continue
            folder = os.path.join(root, f) if split else root
            ext = ".png" if f == "IMG" else "." + f.lower()
            if f in combine and combine[f]:
                stem = self.combined_stem(f)
                used.add(os.path.join(folder, stem + ext).lower())
                jobs.append((f, frows, folder, stem))
            else:
                for r in frows:
                    jobs.append((f, [r], folder, self.file_stem(r.item, used, folder, ext)))
        # keep the item order of the grid (stable by first row index)
        order = dict((id(r), i) for i, r in enumerate(rows))
        jobs.sort(key=lambda j: order[id(j[1][0])])
        return jobs

    def run_job(self, fmt, jrows, folder, stem):
        elems = [r.item.elem for r in jrows]
        ids = List[DB.ElementId]([e.Id for e in elems])
        if fmt == "PDF":
            return self.export_pdf(jrows, ids, folder, stem)
        if fmt == "DWG":
            return self.export_dwg(ids, folder, stem)
        if fmt == "DGN":
            return self.export_dgn(ids, folder, stem)
        if fmt == "DWF":
            return self.export_dwf(elems, folder, stem)
        if fmt == "NWC":
            return self.export_nwc(elems[0], folder, stem)
        if fmt == "IFC":
            return self.export_ifc(elems[0], folder, stem)
        if fmt == "IMG":
            return self.export_img(elems[0], folder, stem)
        raise Exception("Unknown format " + fmt)

    # ------------------------------------------------------- exporters
    def export_pdf(self, jrows, ids, folder, stem):
        o = DB.PDFExportOptions()
        o.Combine = True               # single file with our own name
        o.FileName = stem
        try:
            o.PaperPlacement = (DB.PaperPlacementType.Center if self.pdf_center.IsChecked
                                else DB.PaperPlacementType.LowerLeft)
            if self.pdf_offset.IsChecked and self.cb_pdf_margin.SelectedIndex == 1:
                o.OriginOffsetX = float(self.tb_pdf_x.Text or 0) / FT_TO_MM    # stored in feet
                o.OriginOffsetY = float(self.tb_pdf_y.Text or 0) / FT_TO_MM
            else:
                o.OriginOffsetX = 0.0
                o.OriginOffsetY = 0.0
        except Exception:
            pass
        try:
            if self.pdf_zoom.IsChecked:
                o.ZoomType = DB.ZoomType.Zoom
                o.ZoomPercentage = max(int(float(self.tb_pdf_zoom.Text or 100)), 1)
            else:
                o.ZoomType = DB.ZoomType.FitToPage
        except Exception:
            pass
        for attr, ctl in (("AlwaysUseRaster", self.pdf_raster),
                          ("HideCropBoundaries", self.chk_pdf_crop),
                          ("HideScopeBoxes", self.chk_pdf_scope),
                          ("HideReferencePlane", self.chk_pdf_refplanes),
                          ("HideUnreferencedViewTags", self.chk_pdf_viewtags),
                          ("ViewLinksInBlue", self.chk_pdf_bluelinks)):
            try:
                setattr(o, attr, bool(ctl.IsChecked))
            except Exception:
                pass

        # paper size / orientation: explicit for views and manual overrides,
        # otherwise let Revit follow the sheet's title block
        o.PaperFormat = DB.ExportPaperFormat.Default
        o.PaperOrientation = DB.PageOrientationType.Auto
        if len(jrows) == 1:
            it = jrows[0].item
            if it.is_view or it.size_user:
                p = PAPER_BY_LABEL.get(it.Size)
                if p is not None:
                    o.PaperFormat = getattr(DB.ExportPaperFormat, p[3], DB.ExportPaperFormat.Default)
            if it.Orientation in ("Landscape", "Portrait") and (it.is_view or it.size_user):
                o.PaperOrientation = getattr(DB.PageOrientationType, it.Orientation)
        if not doc.Export(folder, ids, o):
            raise Exception("Revit reported a failed PDF export")
        return "Done"

    def _remove_pcp(self, folder, stem):
        pcp = os.path.join(folder, stem + ".pcp")
        if os.path.exists(pcp):
            try:
                os.remove(pcp)
            except Exception:
                pass

    def export_dwg(self, ids, folder, stem):
        setup = str(self.cb_dwg_setup.SelectedItem) if self.cb_dwg_setup.SelectedItem is not None else "<Default>"
        o = None
        if setup != "<Default>":
            try:
                o = DB.DWGExportOptions.GetPredefinedOptions(doc, setup)
            except Exception:
                o = None
        if o is None:
            o = DB.DWGExportOptions()
        o.MergedViews = not bool(self.chk_dwg_xref.IsChecked)
        ok = doc.Export(folder, stem, ids, o)
        self._remove_pcp(folder, stem)
        if not ok:
            raise Exception("Revit reported a failed DWG export")
        return "Done"

    def export_dgn(self, ids, folder, stem):
        o = DB.DGNExportOptions()
        seed = (self.tb_dgn_seed.Text or "").strip()
        if seed:
            try:
                o.SeedName = seed
            except Exception:
                pass
        if not doc.Export(folder, stem, ids, o):
            raise Exception("Revit reported a failed DGN export")
        return "Done"

    def export_dwf(self, elems, folder, stem):
        vs = DB.ViewSet()
        for e in elems:
            vs.Insert(e)
        o = DB.DWFExportOptions()
        o.ExportObjectData = bool(self.chk_dwf_props.IsChecked)
        o.ExportTexture = bool(self.chk_dwf_texture.IsChecked)
        o.MergedViews = bool(self.dwf_combine.IsChecked)
        q = self.cb_dwf_quality.SelectedIndex
        try:
            if q == 0:
                o.ImageFormat = DB.DWFImageFormat.Lossless
            else:
                o.ImageFormat = DB.DWFImageFormat.Lossy
                o.ImageQuality = [None, DB.DWFImageQuality.Low,
                                  DB.DWFImageQuality.Medium, DB.DWFImageQuality.High][q]
        except Exception:
            pass
        if not doc.Export(folder, stem, vs, o):
            raise Exception("Revit reported a failed DWF export")
        return "Done"

    def export_nwc(self, view, folder, stem):
        o = DB.NavisworksExportOptions()
        o.ExportScope = DB.NavisworksExportScope.View
        o.ViewId = view.Id
        o.ConvertElementProperties = bool(self.chk_nwc_props.IsChecked)
        o.ExportLinks = bool(self.chk_nwc_links.IsChecked)
        o.ExportRoomGeometry = bool(self.chk_nwc_rooms.IsChecked)
        o.DivideFileIntoLevels = bool(self.chk_nwc_levels.IsChecked)
        o.Coordinates = (DB.NavisworksCoordinates.Shared if self.cb_nwc_coords.SelectedIndex == 0
                         else DB.NavisworksCoordinates.Internal)
        if not doc.Export(folder, stem, o):
            raise Exception("Revit reported a failed NWC export (is the Navisworks exporter installed?)")
        return "Done"

    def export_ifc(self, view, folder, stem):
        o = DB.IFCExportOptions()
        versions = ["IFC2x3CV2", "IFC4RV", "IFC4DTV", "IFC2x3"]
        try:
            o.FileVersion = getattr(DB.IFCVersion, versions[self.cb_ifc_version.SelectedIndex])
        except Exception:
            pass
        o.ExportBaseQuantities = bool(self.chk_ifc_quantities.IsChecked)
        try:
            o.FilterViewId = view.Id
        except Exception:
            pass
        t = DB.Transaction(doc, "IFC export")
        t.Start()
        try:
            ok = doc.Export(folder, stem, o)
        finally:
            t.RollBack()
        if not ok:
            raise Exception("Revit reported a failed IFC export")
        return "Done"

    def export_img(self, elem, folder, stem):
        types = [("PNG", ".png"), ("JPEGLossless", ".jpg"), ("BMP", ".bmp"), ("TIFF", ".tif")]
        ftype, ext = types[self.cb_img_type.SelectedIndex]
        res = ["DPI_72", "DPI_150", "DPI_300", "DPI_600"][self.cb_img_res.SelectedIndex]
        tmp = os.path.join(folder, ".tmp_" + uuid.uuid4().hex[:8])
        os.makedirs(tmp)
        try:
            o = DB.ImageExportOptions()
            o.ExportRange = DB.ExportRange.SetOfViews
            o.SetViewsAndSheets(List[DB.ElementId]([elem.Id]))
            o.FilePath = os.path.join(tmp, "img")
            o.HLRandWFViewsFileType = getattr(DB.ImageFileType, ftype)
            o.ShadowViewsFileType = getattr(DB.ImageFileType, ftype)
            o.ImageResolution = getattr(DB.ImageResolution, res)
            o.ZoomType = DB.ZoomFitType.FitToPage
            try:
                o.PixelSize = max(int(float(self.tb_img_pixels.Text or 2048)), 64)
            except Exception:
                pass
            doc.ExportImage(o)
            produced = [f for f in os.listdir(tmp)]
            if not produced:
                raise Exception("Revit did not produce an image")
            src = os.path.join(tmp, produced[0])
            real_ext = os.path.splitext(produced[0])[1] or ext
            dest = os.path.join(folder, stem + real_ext)
            if os.path.exists(dest):
                os.remove(dest)
            shutil.move(src, dest)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return "Done"


def main():
    log("--- start ---")
    try:
        if doc.IsFamilyDocument:
            forms.alert("Open a project (not a family) first.", exitscript=True)
        if not hasattr(DB, "PDFExportOptions"):
            forms.alert("PDF export needs Revit 2022 or newer. DWG/DGN/DWF/IMG will still work, "
                        "but PDF rows will fail on this version.", title="Sheet Exporter")
        win = ExporterWindow()
        log("window created, showing")
        win.ShowDialog()
        log("dialog closed")
    except Exception:
        report_error("startup")


main()
