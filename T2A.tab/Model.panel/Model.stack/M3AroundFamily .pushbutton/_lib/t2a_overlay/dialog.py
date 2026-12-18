# -*- coding: utf-8 -*-
"""WPF window of the Overlay Ctx tool (UI only; Revit API lives in overlay.py)."""
import os
from pyrevit import forms
from t2a_overlay import overlay
from t2a_overlay.errors import report

TITLE = u"Overlay Ctx"
_XAML = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'Overlay.xaml')


def _num(text, default):
    try:
        v = float((text or u"").replace(u",", u"."))
        return v if v > 0 else default
    except Exception:
        return default


def _guard(fn):
    """Handler errors do not pass through run_tool → catch them and show a dialog."""
    def wrapper(self, sender=None, e=None):
        try:
            return fn(self, sender, e)
        except Exception as exc:
            report(TITLE, exc)
    wrapper.__name__ = fn.__name__
    return wrapper


class OverlayWindow(forms.WPFWindow):
    def __init__(self, uiapp):
        forms.WPFWindow.__init__(self, _XAML)
        self._uiapp = uiapp
        self._uidoc = uiapp.ActiveUIDocument
        self._famdoc = self._uidoc.Document
        self._builders = {}          # combobox label → function returning an Anchor
        self._fill_anchors()

    # ------------------------------------------------------------ family anchor
    def _add_anchor(self, label, builder):
        self._builders[label] = builder
        self.cmb_anchor.Items.Add(label)

    def _fill_anchors(self):
        app = self._uiapp.Application
        cands = overlay.find_candidates(app, self._famdoc)
        sel = overlay.selected_candidate(cands)
        ordered = ([sel] if sel is not None else []) + [c for c in cands if c is not sel]
        for c in ordered:
            d, fi = c
            label = overlay.describe(d, fi)
            if c is sel:
                label += u"  (selected)"
            self._add_anchor(label, lambda d=d, fi=fi: overlay.anchor_from_instance(d, fi))

        docs = overlay.project_docs(app)
        for d in docs:
            t = d.Title
            self._add_anchor(u"Selected element in {} (not rotated)".format(t),
                             lambda d=d: self._anchor_selected(d))
            self._add_anchor(u"Origin (0,0,0) of {}".format(t),
                             lambda d=d: overlay.anchor_from_origin(d))
            self._add_anchor(u"Pick another family instance in {}…".format(t),
                             lambda d=d: self._anchor_pick(d))

        if cands:
            self.txt_info.Text = u"Found {} instance(s) of family \"{}\".".format(
                len(cands), overlay.family_name(self._famdoc))
        else:
            self.txt_info.Text = overlay.diagnose(app, self._famdoc)
        if self.cmb_anchor.Items.Count > 0:
            self.cmb_anchor.SelectedIndex = 0
        else:
            self.btn_build.IsEnabled = False
            self.txt_status.Text = u"No project is open — open the family with Edit Family from a project."

    def _anchor_selected(self, d):
        e = overlay.selected_element(d)
        if e is None:
            forms.alert(u"Project \"{}\" has no element selected (or the selection could not be read).\n"
                        u"Switch to the project, select an element and run again.".format(d.Title), title=TITLE)
            return None
        a = overlay.anchor_from_element(d, e)
        if a is None:
            forms.alert(u"The selected element has no bounding box.", title=TITLE)
        return a

    def _anchor_pick(self, d):
        items = overlay.list_instances(d)
        if not items:
            forms.alert(u"The project has no family instances.", title=TITLE)
            return None
        labels = dict(items)
        pick = forms.SelectFromList.show(sorted(labels.keys()), title=TITLE, multiselect=False,
                                         button_name=u"Use as anchor")
        return overlay.anchor_from_instance(d, labels[pick]) if pick else None

    # ------------------------------------------------------------ handler
    def title_mousedown(self, sender, e):
        try:
            self.DragMove()
        except Exception:
            pass

    def close_clicked(self, sender, e):
        self.Close()

    @_guard
    def btn_build_clicked(self, sender, e):
        label = self.cmb_anchor.SelectedItem
        if label is None:
            self.txt_status.Text = u"No anchor selected."
            return
        anchor = self._builders[label]()
        if anchor is None:
            return
        margin = _num(self.txt_margin.Text, 1000.0)
        max_n = int(_num(self.txt_max.Text, 400.0))
        res = overlay.collect(anchor, margin, bool(self.chk_links.IsChecked), max_n)
        if not res.solids:
            self.txt_status.Text = u"No geometry within {:.0f} mm of the anchor.".format(margin)
            return
        ok, made, failed = overlay.build_overlay(self._famdoc, res.solids)
        if not ok:
            self.txt_status.Text = u"Revit rolled the transaction back — overlay not created."
            return
        msg = u"Created {} ghost solid(s) from {} element(s).".format(made, res.elements)
        if failed:
            msg += u" {} solid(s) rejected by Revit.".format(failed)
        if res.truncated:
            msg += u" Reached the {}-element limit — reduce the range if something is missing.".format(max_n)
        self.txt_status.Text = msg

    @_guard
    def btn_clear_clicked(self, sender, e):
        ok, n = overlay.clear_overlay(self._famdoc)
        self.txt_status.Text = (u"Removed {} ghost solid(s).".format(n) if ok
                                else u"Clear failed.")

    @_guard
    def btn_pick_clicked(self, sender, e):
        if not overlay.has_overlay(self._famdoc):
            self.txt_status.Text = u"No overlay yet — click Create overlay first."
            return
        as_ext = bool(self.rb_ext.IsChecked)
        is_solid = bool(self.rb_solid.IsChecked)
        inward = self.cmb_dir.SelectedIndex == 0
        depth = _num(self.txt_depth.Text, 100.0)
        count, note = 0, u""
        self.Hide()                       # hide the form while picking, always shown again in finally
        try:
            while True:
                try:
                    face = overlay.pick_face(self._uidoc)
                except ValueError as ex:
                    note = u"{}".format(ex)
                    break
                if face is None:          # Esc
                    break
                if as_ext:
                    ok, _ = overlay.face_to_extrusion(self._famdoc, face, depth, is_solid, inward)
                else:
                    ok, _ = overlay.face_to_model_lines(self._famdoc, face)
                if ok:
                    count += 1
        finally:
            self.Show()
        self.txt_status.Text = (u"Created {} profile(s). ".format(count) + note).strip()


def show(uiapp):
    uidoc = uiapp.ActiveUIDocument
    if uidoc is None or not uidoc.Document.IsFamilyDocument:
        forms.alert(u"This tool runs in the Family Editor.\n"
                    u"Open a family (Edit Family) from a project that has a placed instance, then run again.", title=TITLE)
        return
    OverlayWindow(uiapp).ShowDialog()
