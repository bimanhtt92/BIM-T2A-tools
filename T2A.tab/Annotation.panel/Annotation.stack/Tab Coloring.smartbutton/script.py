# -*- coding: utf-8 -*-
"""Does its best at visually separating open documents."""
#pylint: disable=import-error,invalid-name,broad-except,superfluous-parens
from pyrevit import EXEC_PARAMS
from pyrevit.coreutils.ribbon import ICON_MEDIUM
from pyrevit import script
from pyrevit.userconfig import user_config
from pyrevit.revit import tabs
from pyrevit import forms
from pyrevit.revit import ui
import pyrevit.extensions as exts

try:
    from pyrevit.runtime import types as rt_types
except Exception:
    rt_types = None


logger = script.get_logger()

# ---------------------------------------------------------------------------
# Bang mau mo rong: 32 mau, sap xep xen ke sac do de 2 tab canh nhau
# luon khac han nhau. Tat ca deu du dam de chu trang doc ro.
# ---------------------------------------------------------------------------
EXTENDED_PALETTE = [
    "#D32F2F", "#1976D2", "#388E3C", "#F57C00",
    "#7B1FA2", "#0097A7", "#C2185B", "#5D4037",
    "#303F9F", "#689F38", "#E64A19", "#00796B",
    "#512DA8", "#AFB42B", "#455A64", "#FBC02D",
    "#0288D1", "#880E4F", "#1B5E20", "#BF360C",
    "#4A148C", "#006064", "#827717", "#3E2723",
    "#FF6F00", "#01579B", "#AD1457", "#2E7D32",
    "#6A1B9A", "#00838F", "#9E9D24", "#37474F",
]

COLOR_TAG_STYLE_TEMPLATE = \
    '.doc-color-tag{0} {{ '\
    'background-color: #{1}; '\
    'color: white; '\
    'padding: 1px 5px 1px 5px;'\
    ' }}'
COLOR_TAG_HTML_TEMPLATE = '<a title="{0}" class="doc-color-tag{1}">{0}</a>'

OPT_LIST = "List Document Colors"
OPT_EXTEND = "Extend Color Palette (32 colors)"
OPT_RESET = "Reset Theme"


# ---------------------------------------------------------------------------
# Icon
# ---------------------------------------------------------------------------
def __selfinit__(script_cmp, ui_button_cmp, __rvt__):
    try:
        on_icon = ui.resolve_icon_file(script_cmp.directory,
                                       exts.DEFAULT_ON_ICON_FILE)
        off_icon = ui.resolve_icon_file(script_cmp.directory,
                                        exts.DEFAULT_OFF_ICON_FILE)
        icon = on_icon if user_config.colorize_docs else off_icon
        button_icon = script_cmp.get_bundle_file(icon) if icon else None
        if button_icon:
            ui_button_cmp.set_icon(button_icon, icon_size=ICON_MEDIUM)
    except Exception as ex:
        # khong de loi icon lam hong ca nut khi khoi dong pyRevit
        logger.debug("Tab Coloring icon init failed: %s", ex)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _norm_hex(value):
    """'#AARRGGBB' / '#RRGGBB' -> 'RRGGBB' (upper)."""
    return str(value).strip().lstrip('#')[-6:].upper()


def _hex_to_brush(color_hex):
    if hasattr(tabs, 'hex_to_brush'):
        return tabs.hex_to_brush(color_hex)
    from System.Windows import Media
    return Media.SolidColorBrush(
        Media.ColorConverter.ConvertFromString(color_hex))


def _get_theme():
    """Lay theme hien tai (uu tien theme dang chay trong runtime)."""
    theme = None
    if rt_types is not None:
        theme = getattr(rt_types.DocumentTabEventUtils,
                        'TabColoringTheme', None)
    if theme is None and hasattr(tabs, 'get_tabcoloring_theme'):
        theme = tabs.get_tabcoloring_theme(user_config)
    return theme


def _apply_theme(theme):
    """Ap theme vao runtime + luu vao pyRevit config."""
    if rt_types is not None:
        try:
            rt_types.DocumentTabEventUtils.TabColoringTheme = theme
        except Exception as ex:
            logger.debug("Cannot set runtime theme: %s", ex)
    if hasattr(tabs, 'set_tabcoloring_theme'):
        try:
            tabs.set_tabcoloring_theme(user_config, theme)
            user_config.save_changes()
        except Exception as ex:
            logger.debug("Cannot persist theme: %s", ex)


def _make_rule(brush, sample_rule=None):
    if rt_types is not None and hasattr(rt_types, 'TabColoringRule'):
        return rt_types.TabColoringRule(brush)
    if sample_rule is not None:
        return type(sample_rule)(brush)
    raise Exception("TabColoringRule type not found")


def _restart_colorizer():
    """Reset slot va bat lai de mau moi co hieu luc ngay."""
    try:
        was_active = tabs.get_doc_colorizer_state()
        tabs.reset_doc_colorizer()
        if was_active:
            tabs.toggle_doc_colorizer()     # tat
            tabs.toggle_doc_colorizer()     # bat lai
    except Exception as ex:
        logger.debug("Restart colorizer failed: %s", ex)


def _save_state(is_active):
    """Luu trang thai bat/tat de lan mo Revit sau giu nguyen."""
    try:
        user_config.colorize_docs = bool(is_active)
        user_config.save_changes()
    except Exception as ex:
        logger.debug("Cannot save colorize_docs: %s", ex)


# ---------------------------------------------------------------------------
# Features
# ---------------------------------------------------------------------------
def extend_palette(restart=True):
    """Them cac mau trong EXTENDED_PALETTE chua co vao theme.
    Tra ve (so mau them moi, tong so mau)."""
    theme = _get_theme()
    if theme is None:
        logger.warning("Khong tim thay Tab Coloring theme cua pyRevit.")
        return 0, 0

    rules = theme.TabOrderRules
    existing = set()
    sample = None
    for rule in rules:
        sample = sample or rule
        try:
            existing.add(_norm_hex(tabs.hex_from_brush(rule.Brush)))
        except Exception:
            pass

    added = 0
    for color_hex in EXTENDED_PALETTE:
        if _norm_hex(color_hex) in existing:
            continue
        rules.Add(_make_rule(_hex_to_brush(color_hex), sample))
        existing.add(_norm_hex(color_hex))
        added += 1

    if added:
        theme.TabOrderRules = rules
        _apply_theme(theme)
        if restart:
            _restart_colorizer()
    return added, rules.Count


def print_slots():
    """Print currently used colors on doc colorizer"""
    output = script.get_output()
    print("Active: %s" % tabs.get_doc_colorizer_state())

    theme = _get_theme()
    if theme is not None:
        print("Palette size: %s colors" % theme.TabOrderRules.Count)

    style_slots = list(tabs.get_styled_slots() or [])
    if not style_slots:
        print("No styled document tabs yet.")
        return

    print("Count: %s" % len(style_slots))
    for index, slot in enumerate(style_slots):
        color = _norm_hex(tabs.hex_from_brush(slot.Rule.Brush))
        output.add_style(COLOR_TAG_STYLE_TEMPLATE.format(index, color))
        color_tag = COLOR_TAG_HTML_TEMPLATE.format(color, index)
        output.print_html(
            'Slot: {} Id: {} with {}{}'.format(
                index,
                slot.Id,
                color_tag,
                ' (Family)' if slot.IsFamily else ''
                )
            )


def reset_slots():
    """Reset doc colorizer"""
    tabs.reset_doc_colorizer()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
if __name__ == '__main__':
    if EXEC_PARAMS.config_mode:
        selected_option = forms.CommandSwitchWindow.show(
            [OPT_LIST, OPT_EXTEND, OPT_RESET],
            message="Select option:"
            )
        if selected_option == OPT_LIST:
            print_slots()
        elif selected_option == OPT_EXTEND:
            new_count, total = extend_palette()
            forms.alert(
                "Added {} colors. Palette now has {} colors.".format(
                    new_count, total),
                title="Tab Coloring")
        elif selected_option == OPT_RESET:
            reset_slots()
    else:
        currently_active = tabs.get_doc_colorizer_state()
        if not currently_active:
            # bat len: dam bao bang mau du rong truoc khi to mau
            try:
                extend_palette(restart=False)
            except Exception as ex:
                logger.debug("Extend palette failed: %s", ex)
        is_active = tabs.toggle_doc_colorizer()
        _save_state(is_active)
        script.toggle_icon(is_active)
