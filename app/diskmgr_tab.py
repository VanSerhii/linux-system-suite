# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Диск Менеджер». Этап 1: просмотр (панель операций пока неактивна)."""
from __future__ import annotations

import os
import shutil
import threading

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from core import apfs_logic
from core.disk_logic import PlanError
from core.bootusb import boot_reason, disk_kind, is_boot_usb
from core.disk_model import Disk, Part, human, matches_filter, read_disks

from . import diskops
from . import queueops as qo
from .opqueue import OpQueue
from .i18n import tr
from .runner import DONE
from .widgets import ProportionalBar
from .window import Tab

OPS = [  # (ключ перевода, иконка)
    ("op_create", "list-add-symbolic"), ("op_resize", "view-fullscreen-symbolic"),
    ("op_clone", "edit-copy-symbolic"), ("op_move", "go-next-symbolic"), ("op_merge", "view-restore-symbolic"),
    ("op_split", "edit-cut-symbolic"), ("op_label", "document-edit-symbolic"),
    ("op_active", "media-playback-start-symbolic"), ("op_convert", "object-flip-horizontal-symbolic"),
    ("op_mount", "drive-removable-media-symbolic"), ("op_format", "drive-harddisk-symbolic"),
    ("op_delete", "user-trash-symbolic"), ("op_hide", "view-conceal-symbolic"),
    ("op_browse", "folder-open-symbolic"), ("op_check", "emblem-default-symbolic"),
    ("op_trim", "emblem-synchronizing-symbolic"), ("op_wipe", "edit-clear-all-symbolic"),
    ("op_usbwipe", "media-removable-symbolic"),
    ("bk_img_clone", "edit-copy-symbolic"), ("dm_diskinfo", "dialog-information-symbolic"),
    ("op_diag", "utilities-system-monitor-symbolic"),
]
COLS = [("col_vol", 0, True), ("col_cap", 85, False), ("col_free", 95, False),
        ("col_type", 150, False), ("col_fs", 65, False), ("col_status", 140, False)]


def icon_button(text: str, icon: str, css=("btn-std",)) -> Gtk.Button:
    box = Gtk.Box(spacing=8)
    box.append(Gtk.Image(icon_name=icon))
    box.append(Gtk.Label(label=text, ellipsize=3, xalign=0))
    b = Gtk.Button(css_classes=list(css))
    b.set_child(box)
    return b


def boot_flag(d) -> bool:
    return is_boot_usb(d)


def free_info(p: Part):
    """(текст «свободно», доля занятого или None). Только то, что известно точно."""
    if p.used_b is not None and p.size_b > 0:
        frac = max(0.0, min(1.0, p.used_b / p.size_b))
        return (human(p.free_b) if p.free_b is not None else "—"), frac
    return "—", None


def status_text(p: Part) -> str:
    if p.pending:
        return tr("st_pending", k=tr("q_" + p.pending))
    if p.hidden:
        return tr("st_hidden")
    if p.protected:
        return tr("st_system")
    return tr("st_mounted") if p.mounts else tr("st_unmounted")


def stripe_class(p: Part) -> str:
    fs = p.fstype.lower()
    if fs in ("apfs", "hfsplus", "hfs"):
        return "acr-stripe-mac"
    if p.mountpoint in ("/", "/boot/efi") or "EFI" in p.parttype:
        return "acr-stripe-pri"
    return "acr-stripe-log"


class DiskManagerTab(Tab):
    key = "tab_diskmgr"
    icon = "drive-multidisk-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.disks: list[Disk] = []
        self.queue = OpQueue([])
        self._applying = False
        self._qfailed = False
        self.selected: str | None = None      # путь выбранного раздела
        self._widgets: dict[str, tuple] = {}  # path -> (строка таблицы, блок карты, Part)
        self._loaded = False
        self._busy = False
        self._filter = 0
        self._loop = bool(os.environ.get("SUITE_SHOW_LOOP"))

    # --- каркас ---
    def build(self):
        self._host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._build_content()
        GLib.idle_add(self._first_load)
        return self._host

    def _first_load(self):
        self.refresh()
        return False

    def retranslate(self):
        child = self._host.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._host.remove(child)
            child = nxt
        self._build_content()
        if self._loaded:
            self._render()

    @property
    def view(self):
        """Что показываем и над чем строим операции: виртуальные диски, если в очереди что-то есть."""
        return self.queue.virtual() if len(self.queue) else self.disks

    def status(self):
        if not self._loaded:
            return ""
        return tr("dm_count", n=len(self.view), p=sum(len(d.parts) for d in self.view))

    def _build_content(self):
        soon = tr("soon")
        # верхняя панель
        tb = Gtk.Box(spacing=10, margin_top=8, margin_bottom=8, margin_start=12, margin_end=12,
                     css_classes=["top-bar"])
        self.btn_apply = icon_button(tr("btn_apply", n=0), "object-select-symbolic", ("btn-accent",))
        self.btn_apply.connect("clicked", lambda *_: self._apply_queue())
        self.btn_undo = Gtk.Button(icon_name="edit-undo-symbolic", css_classes=["btn-std"],
                                   tooltip_text=tr("btn_undo"))
        self.btn_undo.connect("clicked", lambda *_: self._undo_op())
        self.btn_cancelq = icon_button(tr("btn_cancelq"), "edit-clear-all-symbolic", ("btn-std",))
        self.btn_cancelq.connect("clicked", lambda *_: self._cancel_queue())
        btn_backup = icon_button(f"{tr('btn_backup')} ({self._backup_count()})", "document-revert-symbolic", ("btn-std",))
        self.btn_backup = btn_backup
        btn_backup.connect("clicked", lambda *_: self._backup_dialog())
        for b in (self.btn_apply, self.btn_undo, self.btn_cancelq, btn_backup):
            tb.append(b)
        self.flt = Gtk.DropDown.new_from_strings([tr("flt_all"), tr("flt_linux"), tr("flt_win"), tr("flt_mac")])
        self.flt.set_selected(self._filter)
        self.flt.connect("notify::selected", self._on_filter)
        tb.append(self.flt)
        self.hint = Gtk.Label(label=tr("dm_select"), xalign=1, hexpand=True, ellipsize=3,
                              css_classes=["val-cyan"])
        tb.append(self.hint)
        loop = Gtk.CheckButton(label="loop", active=self._loop, tooltip_text=tr("dm_loop"))
        loop.connect("toggled", self._on_loop)
        tb.append(loop)
        rb = icon_button(tr("btn_refresh"), "view-refresh-symbolic")
        rb.connect("clicked", lambda *_: self._refresh_clicked())
        tb.append(rb)
        self._host.append(tb)
        self._host.append(Gtk.Label(label=tr("dm_check_hint"), xalign=0, wrap=True, margin_start=14, margin_bottom=4,
                                    css_classes=["dim-label"]))

        main = Gtk.Box(vexpand=True)
        self._host.append(main)
        # левая панель операций
        side_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["acr-side"])
        side_box.append(Gtk.Label(label=tr("dm_ops"), xalign=0, css_classes=["sec-badge"], margin_bottom=4))
        self._side = {}
        for key, icon in OPS:
            b = icon_button(tr(key), icon, ("btn-std", "acr-op-btn"))
            self._side[key] = b
            handler = getattr(self, "_" + key, None)
            if handler:
                b.connect("clicked", lambda _b, h=handler: h())
            else:
                b.set_sensitive(False)
                b.set_tooltip_text(soon)
            side_box.append(b)
        main.append(Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=side_box,
                                       width_request=250))
        # правая часть
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        main.append(right)
        hdr = Gtk.Box(spacing=8, css_classes=["acr-table-hdr"])
        for key, w, exp in COLS:
            lbl = Gtk.Label(label=tr(key), xalign=0, hexpand=exp)
            if not exp:
                lbl.set_size_request(w, -1)
            hdr.append(lbl)
        right.append(hdr)
        self.table = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        right.append(Gtk.ScrolledWindow(min_content_height=170, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                        child=self.table))
        self.maps = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=8,
                            margin_bottom=8, margin_start=12, margin_end=12)
        right.append(Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.maps))
        leg = Gtk.Box(spacing=16, css_classes=["status-bar"])
        for color, key in (("#22c55e", "lg_sys"), ("#38bdf8", "lg_data"), ("#a855f7", "lg_mac")):
            dot = Gtk.Label()
            dot.set_markup(f"<span foreground='{color}'>■</span> {GLib.markup_escape_text(tr(key))}")
            leg.append(dot)
        right.append(leg)
        self._update_queue_ui()
        self._update_side()

    def _update_side(self):
        """Левая панель: видны только операции, которые для выбранного раздела или диска действительно сработают."""
        if not getattr(self, "_side", None):
            return
        sel = self._selected_pair()
        disk = sel[0] if sel else self._disk_by_path(getattr(self, "selected_disk", None)) if \
            getattr(self, "selected_disk", None) else None
        if disk is None:
            for k, b in self._side.items():          # ничего не выбрано: всё на месте, но нажать нельзя (кроме диагностики)
                b.set_visible(True)
                if getattr(self, "_" + k, None):
                    b.set_sensitive(k == "op_diag")
                    b.set_tooltip_text(None if k == "op_diag" else tr("dm_select"))
            return
        avail = diskops.available_ops(disk, sel[1], self.view) if sel else set()
        if sel and sel[1].fstype.lower() in ("apfs", "hfsplus", "hfs"):
            avail &= self.MAC_OPS
        if any(dd.path == disk.path for dd, _sg in diskops.free_segments(self.view)):
            avail.add("op_create")
        if not sel:                  # операции над диском целиком - только когда выделен сам диск, а не его раздел
            if diskops.disk_can_convert(disk):
                avail.add("op_convert")
            if diskops.usbwipe_ok(disk):
                avail.add("op_usbwipe")
            avail |= {"bk_img_clone", "dm_diskinfo"}
        avail.add("op_diag")
        for k, b in self._side.items():      # кнопки всегда на своих местах: недоступные просто серые, с пояснением
            ok = k in avail and bool(getattr(self, "_" + k, None))
            b.set_visible(True)
            b.set_sensitive(ok)
            b.set_tooltip_text(None if ok else tr("dm_na"))

    # --- события ---
    def _on_filter(self, dd, _p):
        self._filter = dd.get_selected()
        if self._loaded:
            self._render()

    def _on_loop(self, chk):
        if chk.get_active() == self._loop:
            return
        if len(self.queue):
            chk.set_active(self._loop)
            return self._info(tr("q_reset_first"))
        self._loop = chk.get_active()
        self.refresh()

    def _refresh_clicked(self):
        if not len(self.queue):
            return self.refresh()
        d = self._dialog(tr("btn_refresh"), tr("q_reset_refresh", n=len(self.queue)), destructive=False)
        d.connect("response", lambda _d, r: (self.queue.clear(), self.refresh()) if r == "yes" else None)
        d.present()

    def on_disks_changed(self):
        """Подключили/отключили диск: список обновляется сам, если нет отложенных операций."""
        if self._busy or self._applying:
            return
        if len(self.queue):
            if self.win.stack.get_visible_child_name() == self.key:
                self.win.set_status(tr("dm_changed"))
            return
        self.refresh()

    # --- данные ---
    def refresh(self):
        if self._busy:
            return
        self._busy = True
        if self.win.stack.get_visible_child_name() == self.key:
            self.win.set_status(tr("dm_reading"))
        want_loop = self._loop

        def work():
            try:
                disks, err = read_disks(include_loop=want_loop), None
                for d in disks:                      # точное «свободно» только для смонтированных
                    for p in d.parts:
                        if p.mounts:
                            try:
                                du = shutil.disk_usage(p.mounts[0])
                                p.used_b, p.free_b = du.used, du.free
                            except OSError:
                                pass
            except Exception as ex:   # noqa: BLE001 - показываем пользователю как есть
                disks, err = [], str(ex)
            GLib.idle_add(self._loaded_cb, disks, err)
        threading.Thread(target=work, daemon=True).start()

    def _loaded_cb(self, disks, err):
        self._busy = False
        self.disks, self._loaded = disks, True
        self.queue.set_base(disks)
        self._render(err)
        self._update_queue_ui()
        self._update_backup_label()
        if self.win.stack.get_visible_child_name() == self.key:
            self.win.set_status(self.status() or tr("status_ready"))
        return False

    # --- отрисовка ---
    @staticmethod
    def _clear(box):
        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

    def _render(self, err=None):
        self._clear(self.table)
        self._clear(self.maps)
        self._widgets = {}
        self._disk_widgets = {}
        shown = [(i, d) for i, d in enumerate(self.view, 1) if matches_filter(d, self._filter)]
        if err or not shown:
            self.maps.append(Gtk.Label(label=(tr("dm_err") + ": " + err) if err else tr("dm_nodisks"),
                                       css_classes=["empty-state"], vexpand=True))
        for idx, d in shown:
            self._add_disk(idx, d)
        self._select(self.selected if self.selected in self._widgets else None)
        if self.selected is None and getattr(self, "selected_disk", None) in self._disk_widgets:
            self._select_disk(self.selected_disk)
        else:
            self.selected_disk = None

    def _add_disk(self, idx: int, d: Disk):
        pt = (d.pttype or "?").upper()
        gb = human(d.size_b)
        head = Gtk.Box(spacing=8, css_classes=["acr-row"])
        head.append(Gtk.Label(label=f"{tr('disk_n', n=idx)} ({pt}) — {d.model} [{d.path}] • {gb}" + (" • USB" if d.usb else "") + (f" • {tr('dm_boot')}" if boot_flag(d) else ""),
                              xalign=0, hexpand=True, ellipsize=3, css_classes=["val-cyan"]))
        target = "MBR" if d.pttype == "gpt" else "GPT"
        cb = icon_button(tr("conv_to", t=target), "emblem-synchronizing-symbolic")
        cb.connect("clicked", lambda _b, dd=d: self._convert_disk(dd))
        head.append(cb)
        self.table.append(head)
        self._wire_disk(d, head)

        card = Gtk.Box(spacing=10, css_classes=["dash-box"])
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER,
                       width_request=170, css_classes=["acr-block"])
        kind = disk_kind(d)
        rows = [(tr("disk_n", n=idx), "heading"), (tr("dm_k_" + kind), "val-green"),
                (f"{tr('dm_basic')} • {pt}", "val-cyan"), (gb, "val-green")]
        for text, css in rows:
            info.append(Gtk.Label(label=text, xalign=0, css_classes=[css], margin_start=12, margin_end=12,
                                  margin_top=2, margin_bottom=2))
        card.append(info)
        self._wire_disk(d, info, head)
        bar = ProportionalBar(height=80)
        card.append(bar)
        self.maps.append(card)

        for seg in d.segments():
            if seg.kind == "free":
                blk = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["acr-unalloc"])
                blk.append(Gtk.Label(label=tr("dm_free"), xalign=0, ellipsize=3, css_classes=["heading"]))
                blk.append(Gtk.Label(label=human(seg.size_b), xalign=0, ellipsize=3, css_classes=["dim-label"]))
                blk.set_tooltip_text(f"{tr('dm_free')}: {human(seg.size_b)}")
                self._right_click(blk, lambda dd=d, sg=seg: [[(tr("op_create"), lambda: self._op_create((dd, sg)))]])
                bar.add(blk, seg.size_b)
                continue
            p = seg.part
            name = p.label or p.parttype or p.name
            fs = (p.fstype or "raw").upper()
            free_s, frac = free_info(p)
            st = status_text(p)
            # строка таблицы
            row = Gtk.Box(spacing=8, css_classes=["acr-row"] + (["acr-row-pending"] if p.pending else []))
            cells = [f"  └ {name} ({p.name})", human(p.size_b), free_s,
                     p.parttype or pt, fs, st]
            for (key, w, exp), text in zip(COLS, cells):
                lbl = Gtk.Label(label=text, xalign=0, hexpand=exp, ellipsize=3, tooltip_text=text)
                if not exp:
                    lbl.set_size_request(w, -1)
                row.append(lbl)
            self.table.append(row)
            # блок карты
            blk = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3,
                          css_classes=["acr-block"] + (["acr-pending"] if p.pending else []))
            blk.append(Gtk.Box(css_classes=[stripe_class(p)]))
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_start=8, margin_end=8,
                            margin_top=3, margin_bottom=4)
            inner.append(Gtk.Label(label=f"{name} ({p.name})", xalign=0, ellipsize=3, css_classes=["heading"]))
            inner.append(Gtk.Label(label=f"{human(p.size_b)} {fs} • {st}", xalign=0, ellipsize=3,
                                   css_classes=["dim-label"]))
            if frac is not None and p.fstype not in ("swap", ""):
                inner.append(Gtk.ProgressBar(fraction=frac, css_classes=["seg-bar"]))
            blk.append(inner)
            tip = f"{p.path}\n{name}\n{human(p.size_b)} {fs} • {st}"
            if p.mounts:
                tip += "\n" + ", ".join(p.mounts)
            blk.set_tooltip_text(tip)
            bar.add(blk, seg.size_b)
            self._widgets[p.path] = (row, blk, p)
            for w in (row, blk):
                g = Gtk.GestureClick()
                g.connect("released", lambda _g, _n, _x, _y, path=p.path: self._select(path))
                w.add_controller(g)
                self._right_click(w, self._part_menu, select=p.path)

    # --- контекстное меню (правая кнопка) ---
    MENU = [("op_resize", "op_clone", "op_move", "op_merge", "op_split"),
            ("op_label", "op_active", "op_mount"),
            ("op_format", "op_delete", "op_wipe"),
            ("op_hide", "op_browse", "op_check", "op_trim")]

    # что на Linux можно делать с разделом macOS (остальное — только в macOS)
    MAC_OPS = {"op_mount", "op_format", "op_delete", "op_wipe", "op_hide", "op_browse", "op_usbwipe"}

    def _part_menu(self):
        groups = []
        sel = self._selected_pair()
        mac = bool(sel and sel[1].fstype.lower() in ("apfs", "hfsplus", "hfs"))
        # в меню только то, что для выбранного раздела действительно сработает (флешки без таблицы разделов, только чтение и т.п.)
        avail = diskops.available_ops(sel[0], sel[1], self.view) if sel else set()
        for grp in self.MENU:
            items = []
            for k in grp:
                if not getattr(self, "_" + k, None) or k not in avail or (mac and k not in self.MAC_OPS):
                    continue
                label = tr("op_mount_mac") if (mac and k == "op_mount") else tr(k)
                items.append((label, getattr(self, "_" + k)))
            if items:
                groups.append(items)
        return groups

    def _right_click(self, widget, groups_fn, select=None, select_disk=None):
        g = Gtk.GestureClick(button=3)
        g.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)      # раньше детей и «левого» жеста выбора

        def pressed(gest, _n, x, y):
            import sys
            print("[menu] правый клик", file=sys.stderr)
            gest.set_state(Gtk.EventSequenceState.CLAIMED)
            try:
                if select:
                    self._select(select)
                if select_disk:
                    self._select_disk(select_disk)
                groups = groups_fn()
                # открываем после обработки события нажатия: иначе всплывающее окно может тут же закрыться
                GLib.idle_add(lambda: self._popup_safe(widget, x, y, groups) and False)
            except Exception as e:                                  # noqa: BLE001
                import traceback
                traceback.print_exc()
                self.win.set_status(f"menu: {e}")
        g.connect("pressed", pressed)
        widget.add_controller(g)

    def _popup_safe(self, widget, x, y, groups):
        try:
            self._popup(widget, x, y, groups)
        except Exception as e:                                      # noqa: BLE001
            import traceback
            traceback.print_exc()
            self.win.set_status(f"menu: {e}")
        return False

    def _popup(self, widget, x, y, groups):
        """Контекстное меню: стандартный Gtk.PopoverMenu (модель Gio.Menu + действия)."""
        import sys
        print(f"[menu] показываю меню: {sum(len(g) for g in groups)} пунктов", file=sys.stderr)
        menu = Gio.Menu()
        acts = Gio.SimpleActionGroup()
        n = 0
        for items in groups:
            section = Gio.Menu()
            for label, cb in items:
                name = f"a{n}"
                n += 1
                act = Gio.SimpleAction.new(name, None)
                act.connect("activate", lambda _a, _p, cb=cb: GLib.idle_add(lambda: cb() and False))
                acts.add_action(act)
                section.append(label, f"ctx.{name}")
            menu.append_section(None, section)
        widget.insert_action_group("ctx", acts)
        pop = Gtk.PopoverMenu.new_from_model(menu)
        pop.set_parent(widget)
        pop.set_has_arrow(False)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        pop.set_pointing_to(rect)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        pop.popup()

    def _wire_disk(self, d, widget, head=None):
        """Диск целиком: выбор левым кликом, меню диска - правым."""
        entry = self._disk_widgets.setdefault(d.path, [None, None, d])
        entry[0 if head is None else 1] = widget
        if head is not None:
            entry[0] = head
        g = Gtk.GestureClick(button=1)
        g.connect("released", lambda _g, _n, _x, _y, pth=d.path: self._select_disk(pth))
        widget.add_controller(g)
        self._right_click(widget, lambda dd=d: self._disk_menu(dd), select_disk=d.path)

    def _disk_by_path(self, path):
        for d in self.view:
            if d.path == path:
                return d
        return None

    def _select_disk(self, path):
        self._select(None)
        self.selected_disk = path
        for pth, ent in self._disk_widgets.items():
            for w, css in ((ent[0], "acr-row-sel"), (ent[1], "acr-block-sel")):
                if w is not None:
                    (w.add_css_class if pth == path else w.remove_css_class)(css)
        self._update_side()
        d = self._disk_by_path(path)
        if d is not None:
            self.hint.set_label(f"{tr('chosen_disk')}: {d.path} • {(d.pttype or '?').upper()} • {human(d.size_b)}")

    def _disk_menu(self, d):
        def create_here():
            segs = [(dd, sg) for dd, sg in diskops.free_segments(self.view) if dd.path == d.path]
            if not segs:
                return self._info(tr("cr_none_free"))
            self._op_create(segs[0])
        first = []
        if any(dd.path == d.path for dd, _sg in diskops.free_segments(self.view)):
            first.append((tr("op_create"), create_here))
        if diskops.disk_can_convert(d):
            first.append((tr("op_convert"), lambda: self._convert_disk(self._disk_by_path(d.path) or d)))
        groups = [first] if first else []
        if diskops.usbwipe_ok(d):
            groups.append([(tr("op_usbwipe"), lambda: self._usbwipe_dialog(self._disk_by_path(d.path) or d))])
        groups.append([(tr("bk_img_clone"), lambda: self._clone_disk(d)),
                       (tr("btn_backup"), self._backup_dialog), (tr("dm_diskinfo"), lambda: self._disk_info(d))])
        return groups

    def _clone_disk(self, d):
        """Окно клонирования с этим диском в роли источника (куда копировать, выбирается там и подтверждается отдельно)."""
        from .winhost import get_host
        get_host(self.win).open_imagetools("clone", d.path)

    def _disk_info(self, d):
        lines = [f"{tr('di_model')}: {d.model}", f"{tr('di_path')}: {d.path}", f"{tr('di_size')}: {human(d.size_b)}",
                 f"{tr('di_table')}: {(d.pttype or '?').upper().replace('DOS', 'MBR')}",
                 f"{tr('di_parts')}: {len(d.parts)}"]
        if d.removable:
            lines.append(tr("di_removable"))
        if is_boot_usb(d):
            lines.append(tr("dm_boot") + f" ({boot_reason(d)})")
        if d.readonly:
            lines.append(tr("di_readonly"))
        for p in sorted(d.parts, key=lambda x: x.start_b):
            lines.append(f"  • {p.path}: {human(p.size_b)} {(p.fstype or 'raw')} {p.label}".rstrip())
        dlg = Adw.MessageDialog.new(self.win, f"{tr('dm_diskinfo')}: {d.path}", "\n".join(lines))
        dlg.add_response("ok", tr("ok"))
        dlg.present()

    def _select(self, path: str | None):
        if path is not None:
            self.selected_disk = None
            for ent in getattr(self, "_disk_widgets", {}).values():
                for w, css in ((ent[0], "acr-row-sel"), (ent[1], "acr-block-sel")):
                    if w is not None:
                        w.remove_css_class(css)
        self.selected = path
        for pth, (row, blk, _p) in self._widgets.items():
            for w, css in ((row, "acr-row-sel"), (blk, "acr-block-sel")):
                (w.add_css_class if pth == path else w.remove_css_class)(css)
        self._update_side()
        if path is None:
            self.hint.set_label(tr("dm_select"))
            return
        p = self._widgets[path][2]
        extra = []
        if p.mounts:
            extra.append(", ".join(p.mounts))
        if p.hidden:
            extra.append(tr("st_hidden"))
        if any(is_boot_usb(dk) and p in dk.parts for dk in self.view):
            extra.append(tr("dm_boot_warn"))
        self.hint.set_label(" • ".join([f"{tr('chosen')}: {p.path}", (p.fstype or "raw").upper(), human(p.size_b)] + extra))

    # --- операции ---
    def _info(self, text: str):
        d = Adw.MessageDialog.new(self.win, None, text)
        d.add_response("ok", tr("ok"))
        d.present()

    def _selected_pair(self):
        """(диск, раздел) выбранного раздела или None - без окон с сообщением."""
        if self.selected:
            for d in self.view:
                for p in d.parts:
                    if p.path == self.selected:
                        return d, p
        return None

    def _sel(self):
        """(диск, раздел) выбранного раздела или None."""
        pair = self._selected_pair()
        if pair:
            return pair
        self._info(tr("need_sel"))
        return None

    # ---------- очередь ----------
    def _queue_blocks(self) -> bool:
        """Операции, работающие с реальным диском, нельзя смешивать с очередью."""
        if self._applying or len(self.queue):
            self._info(tr("q_applying") if self._applying else tr("q_pending_first"))
            return True
        return False

    @staticmethod
    def _op_title(op) -> str:
        return f"{tr('q_' + op.kind)}: {op.target} {op.detail}".strip()

    def _enqueue(self, build):
        if self._applying:
            self._info(tr("q_applying"))
            return False
        try:
            self.queue.add(build())
        except PlanError as e:
            self._info(str(e))
            return False
        self._render()
        self._update_queue_ui()
        self.win.set_status(tr("q_added", n=len(self.queue)))
        return True

    def _enqueue_create_after(self, dpath, ppath, fs):
        """Создать том в свободном месте сразу за (уже сжатым в очереди) разделом."""
        disk = next((d for d in self.view if d.path == dpath), None)
        part = next((x for x in (disk.parts if disk else []) if x.path == ppath), None)
        seg = None
        if part:
            seg = next((sg for sg in disk.segments() if sg.kind == "free" and sg.start_b == part.end_b + 1), None)
        if seg is None:
            return self._info(tr("rs_nogap"))
        self._enqueue(lambda: qo.op_create(disk, seg, diskops.create_bounds_gib(seg), fs, ""))

    def _update_queue_ui(self):
        n = len(self.queue)
        lbl = self.btn_apply.get_child().get_last_child()
        lbl.set_label(tr("btn_apply", n=n))
        for b in (self.btn_apply, self.btn_undo, self.btn_cancelq):
            b.set_sensitive(n > 0 and not self._applying)
        self.btn_apply.set_tooltip_text("\n".join(f"{i}. {self._op_title(o)}" for i, o in enumerate(self.queue.ops, 1))
                                        or None)

    def _undo_op(self):
        self.queue.undo()
        self._render()
        self._update_queue_ui()

    def _cancel_queue(self):
        self.queue.clear()
        self._render()
        self._update_queue_ui()
        self.win.set_status(tr("q_cancelled"))

    def _apply_queue(self):
        if self._applying or not len(self.queue):
            return
        lines = "\n".join(f"{i}. {self._op_title(o)}" for i, o in enumerate(self.queue.ops, 1))
        view = Gtk.Label(label=lines, xalign=0, yalign=0, wrap=True, max_width_chars=60, selectable=True)
        sc = Gtk.ScrolledWindow(min_content_height=100, max_content_height=300, propagate_natural_height=True,
                                child=view)
        d = self._dialog(tr("q_apply_title", n=len(self.queue)), tr("q_apply_body"), sc)
        d.connect("response", lambda _d, r: self._run_queue() if r == "yes" else None)
        d.present()

    def _run_queue(self):
        import time
        bk = os.path.expanduser("~/partition_backups")
        try:
            items = self.queue.scripts(bk, time.strftime("%Y%m%d_%H%M%S"), f"{os.getuid()}:{os.getgid()}")
        except PlanError as e:
            return self._info(str(e))
        self._applying, self._qfailed = True, False
        self._update_queue_ui()
        total = len(items) - 1
        for i, (op, script) in enumerate(items):
            title = tr("q_job", i=i, n=total, t=self._op_title(op) if op else tr("q_snapshot"))
            self.win.run_job(title, script, root=True, quiet=True,
                             on_done=lambda j, i=i, t=title: self._queue_step_done(j, i, total, t))

    def _queue_step_done(self, job, i, total, title):
        if self._qfailed:
            return
        if job.state == DONE and i < total:
            return
        if job.state == DONE:
            msg = tr("q_done", n=total)
        else:
            self._qfailed = True
            msg = tr("q_stopped", i=i, n=total, t=title) + "\n\n" + "\n".join(job.tail[-8:])
            if any("busy" in ln.lower() for ln in job.tail):
                msg += "\n\n" + tr("busy_hint")
        self._applying = False
        self.queue.clear()
        self._update_queue_ui()
        self.refresh()
        self.win.set_status(msg.splitlines()[0])
        if job.state != DONE:
            self._info(msg)

    def _after_op(self, job):
        if job.state == DONE:
            self.win.set_status(tr("op_ok", t=job.title))
        self.refresh()

    # Изменить размер (сжатие)
    _mode = "resize"

    def _op_resize(self, split=False):
        self._mode = "resize"
        self._split_preset = split
        sel = self._sel()
        if not sel:
            return
        disk, part = sel
        if part.pending:
            return self._info(tr("q_pending_part"))
        try:
            diskops.check_shrink(disk, part)
        except PlanError as e:
            return self._info(str(e))
        miss = diskops.missing_tools("shrink", part.fstype)
        if miss:
            return self._info(tr("need_tools", t=", ".join(miss)))
        if diskops.needs_unmount_for_probe(part, disk):
            return self._ask_unmount(disk, part)
        self._probe(disk, part)

    def _probe(self, disk, part):
        self.win.set_status(tr("probing"))
        self.win.run_job(tr("job_probe", dev=part.path), diskops.probe_script(part, diskops.resize_mode(disk, part) == "reformat"), root=True,
                         quiet=True, on_done=lambda j: self._after_probe(disk, part, j))

    def _ask_unmount(self, disk, part):
        d = Adw.MessageDialog.new(self.win, f"{tr('op_' + self._mode)}: {part.path}",
                                  tr("unmount_body", p=part.path, m=", ".join(part.mounts)))
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("unmount_btn"))
        d.set_default_response("no")

        def on_resp(_d, r):
            if r == "yes":
                self.win.run_job(tr("job_umount", dev=part.path), diskops.unmount_script(part), root=True,
                                 quiet=True, on_done=lambda j: self._after_unmount(disk, part, j))
        d.connect("response", on_resp)
        d.present()

    def _after_unmount(self, disk, part, job):
        if job.state != DONE:
            return self._info(tr("unmount_fail") + ":\n" + "\n".join(job.tail[-6:]))
        part.mounts = []                      # дальше работаем как с размонтированным
        self._probe(disk, part)

    def _after_probe(self, disk, part, job):
        try:
            if job.state != DONE:
                raise PlanError(tr("probe_fail") + ":\n" + "\n".join(job.tail[-6:]))
            if self._mode == "split":
                lo, hi = diskops.shrink_bounds(part, job.tail)
            else:
                lo = diskops.probe_min_gib(part, job.tail)
                if lo >= part.size_b / 1024 ** 3 and diskops.room_after(disk, part) < 1024 ** 2:
                    raise PlanError("Свободного места внутри раздела недостаточно для сжатия")
        except PlanError as e:
            return self._info(str(e))
        if self._mode == "split":
            return self._split_dialog(disk, part, lo, hi)
        self._resize_dialog(disk, part, lo)

    def _resize_dialog(self, disk, part, lo):
        """Как в Acronis: полоса раздела, ползунок и поля «размер / свободное до / свободное после»."""
        mn, cur, mx = diskops.resize_range(disk, part, lo)
        before, after0 = diskops.room_before(disk, part), diskops.room_after(disk, part)
        adj = Gtk.Adjustment(value=cur, lower=mn, upper=mx, step_increment=0.1, page_increment=1)
        adj_free = Gtk.Adjustment(value=mx - cur, lower=0, upper=mx - mn, step_increment=0.1, page_increment=1)
        size_spin = Gtk.SpinButton(adjustment=adj, digits=2)
        free_spin = Gtk.SpinButton(adjustment=adj_free, digits=2)
        scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj, draw_value=False, hexpand=True)
        bar = ProportionalBar(height=70)
        busy = [False]
        refs = {}

        def redraw():
            if "sync" in refs:
                refs["sync"]()
            bar.clear()
            size_b = adj.get_value() * 1024 ** 3
            free_b = max(0.0, (mx - adj.get_value()) * 1024 ** 3)
            if before >= 1024 ** 2:
                u = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["acr-unalloc"])
                u.append(Gtk.Label(label=human(before), xalign=0, css_classes=["dim-label"]))
                bar.add(u, before)
            blk = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["acr-block", "acr-block-sel"])
            blk.append(Gtk.Label(label=f"{part.label or part.name} ({part.name})", xalign=0, ellipsize=3,
                                 margin_start=8, margin_top=6, css_classes=["heading"]))
            blk.append(Gtk.Label(label=f"{human(int(size_b))} {(part.fstype or 'raw').upper()}", xalign=0,
                                 ellipsize=3, margin_start=8, css_classes=["dim-label"]))
            bar.add(blk, size_b)
            if free_b >= 1024 ** 2:
                u = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["acr-unalloc"])
                u.append(Gtk.Label(label=human(int(free_b)), xalign=0, css_classes=["dim-label"]))
                bar.add(u, free_b)

        def on_size(*_):
            if busy[0]:
                return
            busy[0] = True
            adj_free.set_value(mx - adj.get_value())
            busy[0] = False
            redraw()

        def on_free(*_):
            if busy[0]:
                return
            busy[0] = True
            adj.set_value(mx - adj_free.get_value())
            busy[0] = False
            redraw()
        adj.connect("value-changed", on_size)
        adj_free.connect("value-changed", on_free)
        fsl = diskops.format_choices() if diskops.create_tools("none") == [] else []
        newvol = Gtk.CheckButton(label=tr("rs_newvol"))
        newfs = Gtk.DropDown.new_from_strings([diskops.fs_title(x) for x in (fsl or ["ext4"])])
        newrow = Gtk.Box(spacing=10)
        newrow.append(newvol)
        newrow.append(newfs)
        refs["row"] = newrow

        def sync_newrow():
            ok = bool(fsl) and adj.get_value() < cur - 0.011
            newrow.set_sensitive(ok)
            if not ok:
                newvol.set_active(False)
        refs["sync"] = sync_newrow
        redraw()
        sync_newrow()
        if getattr(self, "_split_preset", False) and fsl and mx > mn + 0.01:
            adj.set_value(max(mn, (mn + cur) / 2))
            newvol.set_active(True)

        grid = Gtk.Grid(column_spacing=12, row_spacing=6)
        grid.attach(Gtk.Label(label=tr("rs_size"), xalign=0), 0, 0, 1, 1)
        grid.attach(size_spin, 1, 0, 1, 1)
        grid.attach(Gtk.Label(label=tr("rs_before"), xalign=0), 0, 1, 1, 1)
        grid.attach(Gtk.Label(label=human(before), xalign=0, css_classes=["dim-label"]), 1, 1, 1, 1)
        grid.attach(Gtk.Label(label=tr("rs_after"), xalign=0), 0, 2, 1, 1)
        grid.attach(free_spin, 1, 2, 1, 1)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, width_request=460)
        for w in (bar, scale, grid, newrow):
            box.append(w)
        warns = [tr("warn_shrink")] + ([tr("rs_grow_note")] if after0 >= 1024 ** 2 else []) + \
                ([tr("warn_ntfs")] if part.fstype == "ntfs" else [])
        box.append(Gtk.Label(label="\n".join(warns), wrap=True, xalign=0, max_width_chars=60, css_classes=["dim-label"]))
        if part.fstype.lower() in ("vfat", "exfat") and diskops.resize_mode(disk, part):
            box.prepend(Gtk.Label(label=tr("rs_reformat"), wrap=True, xalign=0, max_width_chars=60, css_classes=["heading"]))
        d = self._dialog(f"{tr('op_resize')}: {part.path}",
                         tr("rs_body", p=part.path, fs=part.fstype, cur=human(part.size_b),
                            mn=human(int(mn * 1024 ** 3)), mx=human(int(mx * 1024 ** 3))), box)

        def on_resp(_d, r):
            if r != "yes":
                return
            new = adj.get_value()
            if abs(new - cur) < 0.011:
                return self._info(tr("rs_same"))
            ok = self._enqueue(lambda: qo.op_shrink(disk, part, new, lo) if new < cur else qo.op_grow(disk, part, new))
            if ok and new < cur and newvol.get_active():
                self._enqueue_create_after(disk.path, part.path, fsl[newfs.get_selected()])
        d.connect("response", on_resp)
        d.present()

    # Объединить тома
    def _op_merge(self):
        sel = self._sel()
        if not sel:
            return
        disk, part = sel
        try:
            sec = diskops.check_merge(disk, part)
        except PlanError as e:
            return self._info(str(e))
        miss = diskops.missing_tools("merge", part.fstype)
        if miss:
            return self._info(tr("need_tools", t=", ".join(miss)))
        warns = [tr("warn_merge")] + ([tr("warn_ntfs")] if part.fstype == "ntfs" else [])
        if part.fstype.lower() in ("vfat", "exfat") and diskops.resize_mode(disk, part):
            warns.insert(0, tr("rs_reformat_merge"))
        gap = diskops.merge_gap(part, sec)
        if gap >= 1024 ** 2:
            warns.insert(0, tr("merge_gap", g=human(gap)))
        d = Adw.MessageDialog.new(self.win, f"{tr('op_merge')}: {part.path} + {sec.path}",
                                  tr("merge_body", a=part.path, b=sec.path) + "\n\n" + "\n".join(warns))
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("btn_run"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        keep = Gtk.CheckButton(label=tr("merge_keep", f=sec.label or sec.name), active=True)
        can_keep = diskops.can_keep_second(disk, part, sec)
        if can_keep:
            d.set_extra_child(keep)

        def on_resp(_d, r):
            if r != "yes":
                return
            self._enqueue(lambda: qo.op_merge(disk, part, can_keep and keep.get_active()))
        d.connect("response", on_resp)
        d.present()

    # ---------- метка / формат / скрыть / удалить / стереть ----------
    def _dialog(self, title, body, widget=None, yes_key="btn_run", destructive=True):
        d = Adw.MessageDialog.new(self.win, title, body)
        if widget is not None:
            d.set_extra_child(widget)
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr(yes_key))
        if destructive:
            d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        return d

    def _typed_box(self, part, extra=None):
        """Поле «введите имя раздела»; возвращает (box, entry)."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for w in (extra or []):
            box.append(w)
        box.append(Gtk.Label(label=tr("type_confirm", n=part.name), wrap=True, xalign=0, max_width_chars=60))
        entry = Gtk.Entry()
        box.append(entry)
        return box, entry

    def _bind_typed(self, dlg, entry, part):
        dlg.set_response_enabled("yes", False)
        entry.connect("changed", lambda e: dlg.set_response_enabled("yes", e.get_text().strip() == part.name))

    def _op_label(self):
        sel = self._sel()
        if not sel:
            return
        disk, part = sel
        try:
            diskops.check_label(disk, part)
        except PlanError as e:
            return self._info(str(e))
        entry = Gtk.Entry(text=part.label or "")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(Gtk.Label(label=tr("lbl_entry"), xalign=0))
        box.append(entry)
        if part.fstype == "ntfs":
            box.append(Gtk.Label(label=tr("lbl_ntfs_note"), wrap=True, xalign=0, css_classes=["dim-label"]))
        d = self._dialog(f"{tr('op_label')}: {part.path}", tr("lbl_body", p=part.path, fs=part.fstype), box,
                         destructive=False)

        def on_resp(_d, r):
            if r != "yes":
                return
            self._enqueue(lambda: qo.op_label(disk, part, entry.get_text()))
        d.connect("response", on_resp)
        d.present()

    def _op_format(self):
        sel = self._sel()
        if not sel:
            return
        disk, part = sel
        try:
            diskops.check_destructive(disk, part)
        except PlanError as e:
            return self._info(str(e))
        fss = diskops.format_choices()
        if not fss:
            return self._info(tr("no_mkfs"))
        drop = Gtk.DropDown.new_from_strings([diskops.fs_title(x) for x in fss])
        label = Gtk.Entry()
        extra = [Gtk.Label(label=tr("fmt_type"), xalign=0), drop, Gtk.Label(label=tr("fmt_label"), xalign=0), label]
        box, entry = self._typed_box(part, extra)
        d = self._dialog(f"{tr('op_format')}: {part.path}",
                         tr("fmt_body", p=part.path, cur=human(part.size_b)), box)
        self._bind_typed(d, entry, part)

        def on_resp(_d, r):
            if r != "yes":
                return
            fs = fss[drop.get_selected()]
            self._enqueue(lambda: qo.op_format(disk, part, fs, label.get_text().strip()))
        d.connect("response", on_resp)
        d.present()

    def _op_hide(self):
        sel = self._sel()
        if not sel:
            return
        disk, part = sel
        try:
            opts = diskops.hide_options(disk, part)
        except PlanError as e:
            return self._info(str(e))
        d = Adw.MessageDialog.new(self.win, f"{tr('op_hide')}: {part.path}", tr("hide_body", p=part.path))
        d.add_response("no", tr("btn_cancel"))
        for o in opts:
            d.add_response(o, tr(f"{o}_btn"))
        d.set_default_response("no")

        def on_resp(_d, r):
            if r not in ("hide", "show"):
                return
            self._enqueue(lambda: qo.op_hide(disk, part, r == "hide"))
        d.connect("response", on_resp)
        d.present()

    def _op_delete(self):
        sel = self._sel()
        if not sel:
            return
        disk, part = sel
        bk = os.path.expanduser("~/partition_backups")
        try:
            diskops.check_destructive(disk, part, allow_esp=True)
        except PlanError as e:
            return self._info(str(e))
        note = Gtk.Label(label=tr("del_note", d=bk), wrap=True, xalign=0, css_classes=["dim-label"])
        extra = [note]
        if part.is_esp:
            extra.insert(0, Gtk.Label(label=tr("del_esp_warn"), wrap=True, xalign=0, max_width_chars=60,
                                      css_classes=["heading"]))
        box, entry = self._typed_box(part, extra)
        d = self._dialog(f"{tr('op_delete')}: {part.path}",
                         tr("del_body", p=part.path, fs=part.fstype or "raw", cur=human(part.size_b)), box)
        self._bind_typed(d, entry, part)

        def on_resp(_d, r):
            if r != "yes":
                return
            self._enqueue(lambda: qo.op_delete(disk, part))
        d.connect("response", on_resp)
        d.present()

    def _op_wipe(self):
        sel = self._sel()
        if not sel:
            return
        disk, part = sel
        try:
            diskops.check_destructive(disk, part)
        except PlanError as e:
            return self._info(str(e))
        box, entry = self._typed_box(part)
        d = self._dialog(f"{tr('op_wipe')}: {part.path}",
                         tr("wipe_body", p=part.path, fs=part.fstype or "raw", cur=human(part.size_b)), box)
        self._bind_typed(d, entry, part)

        def on_resp(_d, r):
            if r != "yes":
                return
            self._enqueue(lambda: qo.op_wipe(disk, part))
        d.connect("response", on_resp)
        d.present()

    def _current_disk(self):
        sel = self._selected_pair()
        if sel:
            return sel[0]
        return self._disk_by_path(getattr(self, "selected_disk", None) or "")

    def _bk_img_clone(self):
        d = self._current_disk()
        if d is None:
            return self._info(tr("need_sel"))
        self._clone_disk(d)

    def _dm_diskinfo(self):
        d = self._current_disk()
        if d is None:
            return self._info(tr("need_sel"))
        self._disk_info(d)

    # ---------- стереть флешку целиком ----------
    def _op_usbwipe(self):
        sel = self._selected_pair()
        disk = sel[0] if sel else self._disk_by_path(getattr(self, "selected_disk", None) or "")
        if disk is None:
            return self._info(tr("need_sel"))
        self._usbwipe_dialog(disk)

    def _usbwipe_dialog(self, disk):
        if self._queue_blocks():
            return
        try:
            diskops.check_usbwipe(disk)
        except PlanError as e:
            return self._info(str(e))
        fss = diskops.format_choices()
        drop = Gtk.DropDown.new_from_strings([diskops.fs_title(x) for x in fss])
        if "exfat" in fss:
            drop.set_selected(fss.index("exfat"))
        label = Gtk.Entry(text="USB" if (disk.removable or disk.usb) else "Data")
        tables = ["MBR", "GPT"]
        tdrop = Gtk.DropDown.new_from_strings(tables)
        tdrop.set_selected(0 if (disk.removable or disk.usb) else 1)
        extra = [Gtk.Label(label=tr("fmt_type"), xalign=0), drop, Gtk.Label(label=tr("di_table"), xalign=0), tdrop,
                 Gtk.Label(label=tr("fmt_label"), xalign=0), label]
        named = _Named(disk.name)
        box, entry = self._typed_box(named, extra)
        d = self._dialog(f"{tr('op_usbwipe')}: {disk.path}",
                         tr("usbw_body", p=disk.path, m=disk.model, s=human(disk.size_b), n=len(disk.parts)), box)
        self._bind_typed(d, entry, named)

        def on_resp(_d, r):
            if r != "yes":
                return
            import time as _t
            bk = os.path.expanduser("~/partition_backups")
            try:
                cmd = diskops.build_usbwipe(disk, fss[drop.get_selected()], label.get_text().strip(), bk,
                                            _t.strftime("%Y%m%d_%H%M%S"), f"{os.getuid()}:{os.getgid()}",
                                            "gpt" if tdrop.get_selected() == 1 else "msdos")
            except PlanError as e:
                return self._info(str(e))
            title = f"{tr('op_usbwipe')} {disk.path}"
            self.win.run_job(title, cmd, root=True, on_done=self._after_op)
        d.connect("response", on_resp)
        d.present()

    # ---------- создать раздел ----------
    def _op_create(self, preselect=None):
        cands = diskops.free_segments(self.view)
        if not cands:
            return self._info(tr("cr_none_free"))
        titles = [f"{d.path} • {human(seg.size_b)} @ {human(seg.start_b)}" for d, seg in cands]
        where = Gtk.DropDown.new_from_strings(titles)
        if preselect:
            for i, (dd, sg) in enumerate(cands):
                if dd.path == preselect[0].path and sg.start_b == preselect[1].start_b:
                    where.set_selected(i)
        fss = ["none"] + diskops.format_choices()
        names = [tr("cr_none")] + fss[1:]
        fs = Gtk.DropDown.new_from_strings(names)
        fs.set_selected(1 if len(fss) > 1 else 0)
        label = Gtk.Entry()
        size = Gtk.SpinButton(adjustment=Gtk.Adjustment(value=1, lower=0.01, upper=1, step_increment=0.1,
                                                        page_increment=1), digits=2)

        def sync(*_):
            _d, seg = cands[where.get_selected()]
            hi = diskops.create_bounds_gib(seg)
            size.set_range(min(0.01, hi), hi)
            size.set_value(hi)
        where.connect("notify::selected", sync)
        sync()
        bk = os.path.expanduser("~/partition_backups")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for cap, w in ((tr("cr_where"), where), (tr("cr_size"), size), (tr("cr_fs"), fs), (tr("cr_label"), label)):
            box.append(Gtk.Label(label=cap, xalign=0))
            box.append(w)
        d = self._dialog(tr("op_create"), tr("cr_body", d=bk), box, destructive=False)

        def on_resp(_d, r):
            if r != "yes":
                return
            disk, seg = cands[where.get_selected()]
            fsn = fss[fs.get_selected()]
            miss = diskops.create_tools(fsn)
            if miss:
                return self._info(tr("need_tools", t=", ".join(miss)))
            self._enqueue(lambda: qo.op_create(disk, seg, size.get_value(), fsn, label.get_text().strip()))
        d.connect("response", on_resp)
        d.present()

    # ---------- конвертировать GPT <-> MBR ----------
    def _op_convert(self):
        dsk = self._disk_by_path(getattr(self, "selected_disk", None))
        if dsk is not None:
            return self._convert_disk(dsk)
        sel = self._sel()
        if not sel:
            return
        self._convert_disk(sel[0])

    def _convert_disk(self, disk):
        try:
            target = diskops.check_convert(disk)
        except PlanError as e:
            return self._info(str(e))
        bk = os.path.expanduser("~/partition_backups")
        box, entry = self._typed_box(disk_name := _Named(disk.name))
        d = self._dialog(f"{tr('op_convert')}: {disk.path}",
                         tr("cv_body", p=disk.path, a=disk.pttype.upper().replace("DOS", "MBR"), b=target, d=bk), box)
        self._bind_typed(d, entry, disk_name)

        def on_resp(_d, r):
            if r != "yes":
                return
            self._enqueue(lambda: qo.op_convert(disk))
        d.connect("response", on_resp)
        d.present()

    # ---------- проверка ошибок / TRIM ----------
    def _show_output(self, title, job, ok_key, bad_key):
        lines = [ln for ln in job.tail if ln.strip()][-25:]
        body = tr(ok_key if job.state == DONE else bad_key)
        view = Gtk.Label(label="\n".join(lines), xalign=0, yalign=0, selectable=True, wrap=True,
                         max_width_chars=70, css_classes=["monospace"])
        sc = Gtk.ScrolledWindow(min_content_height=160, max_content_height=300, propagate_natural_height=True,
                                child=view)
        d = Adw.MessageDialog.new(self.win, title, body)
        d.set_extra_child(sc)
        d.add_response("ok", tr("out_close"))
        d.present()
        self.refresh()

    def _op_diag(self):
        """Окно проверки диска (поверхность, SMART) - общее для программы."""
        from .winhost import get_host
        get_host(self.win).open_surface()

    def _op_check(self):
        if self._queue_blocks():
            return
        sel = self._sel()
        if not sel:
            return
        disk, part = sel
        try:
            diskops.check_scan(disk, part)
        except PlanError as e:
            return self._info(tr("chk_mounted", p=part.path) if str(e) == "mounted" else str(e))
        title = f"{tr('op_check')} {part.path}"
        self.win.run_job(title, diskops.build_scan(disk, part), root=True, quiet=True,
                         on_done=lambda j: self._show_output(title, j, "chk_ok", "chk_bad"))

    def _op_trim(self):
        if self._queue_blocks():
            return
        sel = self._sel()
        if not sel:
            return
        _disk, part = sel
        if not diskops.trim_mounts(part):
            return self._info(tr("trim_none"))
        try:
            cmd = diskops.build_trim(part)
        except PlanError as e:
            return self._info(str(e))
        title = f"{tr('op_trim')} {part.path}"
        self.win.run_job(title, cmd, root=True, quiet=True,
                         on_done=lambda j: self._show_output(title, j, "trim_ok", "trim_bad"))

    # ---------- копировать том ----------
    def _op_clone(self):
        sel = self._sel()
        if not sel:
            return
        src_disk, src = sel
        if src.pending:
            return self._info(tr("q_pending_part"))
        try:
            cands = diskops.clone_targets(self.view, src)
        except PlanError as e:
            return self._info(str(e))
        if not cands:
            return self._info(tr("cl_none"))
        titles = [f"{p.path} • {human(p.size_b)} • {(p.fstype or 'raw')} • {p.label}" for _d, p in cands]
        drop = Gtk.DropDown.new_from_strings(titles)
        fix = Gtk.CheckButton(label=tr("cl_fix"), active=src.fstype.startswith("ext") or src.fstype == "ntfs")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(Gtk.Label(label=tr("cl_dst"), xalign=0))
        box.append(drop)
        box.append(fix)
        cur = lambda: cands[drop.get_selected()][1]          # noqa: E731
        lbl = Gtk.Label(wrap=True, xalign=0, max_width_chars=60)
        box.append(lbl)
        entry = Gtk.Entry()
        box.append(entry)
        d = self._dialog(f"{tr('op_clone')}: {src.path}", tr("cl_body", s=src.path, sz=human(src.size_b)), box)
        d.set_response_enabled("yes", False)

        def sync(*_):
            lbl.set_label(tr("type_confirm", n=cur().name))
            d.set_response_enabled("yes", entry.get_text().strip() == cur().name)
        drop.connect("notify::selected", sync)
        entry.connect("changed", sync)
        sync()

        def on_resp(_d, r):
            if r != "yes":
                return
            dst = cur()
            miss = diskops.clone_missing_tools(src, dst, fix.get_active())
            if miss:
                return self._info(tr("need_tools", t=", ".join(miss)))
            dd = next(x for x, p in cands if p.path == dst.path)
            self._enqueue(lambda: qo.op_clone(src_disk, src, dd, dst, fix.get_active()))
        d.connect("response", on_resp)
        d.present()

    # ---------- сделать активным (MBR) ----------
    def _op_active(self):
        sel = self._sel()
        if not sel:
            return
        disk, part = sel
        bk = os.path.expanduser("~/partition_backups")
        try:
            diskops.check_activate(disk, part)
        except PlanError as e:
            m = str(e)
            return self._info(tr("ac_gpt") if m == "gpt" else tr("ac_logic") if m == "logic" else m)
        d = self._dialog(f"{tr('op_active')}: {part.path}", tr("ac_body", p=part.path, d=disk.path, b=bk),
                         destructive=False)

        def on_resp(_d, r):
            if r != "yes":
                return
            self._enqueue(lambda: qo.op_activate(disk, part))
        d.connect("response", on_resp)
        d.present()

    # ---------- разделить том ----------
    def _op_split(self):
        """Разделить том = сжать и создать новый том на остатке (то же окно, флажок включён)."""
        self._op_resize(split=True)

    def _split_dialog(self, disk, part, lo, hi):
        spin = Gtk.SpinButton(adjustment=Gtk.Adjustment(value=max(lo, hi / 2), lower=lo, upper=hi,
                                                        step_increment=0.1, page_increment=1), digits=2)
        fss = ["none"] + diskops.format_choices()
        fs = Gtk.DropDown.new_from_strings([tr("cr_none")] + [diskops.fs_title(x) for x in fss[1:]])
        fs.set_selected(1 if len(fss) > 1 else 0)
        label = Gtk.Entry()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for cap, w in ((tr("sp_first"), spin), (tr("cr_fs"), fs), (tr("cr_label"), label)):
            box.append(Gtk.Label(label=cap, xalign=0))
            box.append(w)
        warns = [tr("warn_shrink")] + ([tr("warn_ntfs")] if part.fstype == "ntfs" else [])
        box.append(Gtk.Label(label="\n".join(warns), wrap=True, xalign=0, max_width_chars=60,
                             css_classes=["dim-label"]))
        bk = os.path.expanduser("~/partition_backups")
        d = self._dialog(f"{tr('op_split')}: {part.path}", tr("sp_body", p=part.path), box)

        def on_resp(_d, r):
            if r != "yes":
                return
            import time
            fsn = fss[fs.get_selected()]
            miss = diskops.split_missing_tools(part, fsn)
            if miss:
                return self._info(tr("need_tools", t=", ".join(miss)))
            try:
                cmd = diskops.build_split(disk, part, spin.get_value(), lo, fsn, label.get_text().strip(), bk,
                                          time.strftime("%Y%m%d_%H%M%S"), f"{os.getuid()}:{os.getgid()}")
            except PlanError as e:
                return self._info(str(e))
            self.win.run_job(f"{tr('op_split')} {part.path}", cmd, root=True, on_done=self._after_op)
        d.connect("response", on_resp)
        d.present()

    # ---------- переместить том: создать место, скопировать, удалить оригинал ----------
    def _vfind(self, ppath):
        for d in self.view:
            for p in d.parts:
                if p.path == ppath:
                    return d, p
        return None, None

    def _op_move(self):
        sel = self._sel()
        if not sel:
            return
        disk, src = sel
        if src.pending:
            return self._info(tr("q_pending_part"))
        try:
            diskops.check_destructive(disk, src)
        except PlanError as e:
            return self._info(str(e))
        need = src.size_b + 2 * 1024 ** 2
        cands = [(d, sg) for d, sg in diskops.free_segments(self.view) if sg.size_b >= need]
        if not cands:
            return self._info(tr("mv_none"))
        where = Gtk.DropDown.new_from_strings(
            [f"{d.path} • {human(sg.size_b)} @ {human(sg.start_b)}" for d, sg in cands])
        box, entry = self._typed_box(src)
        box.prepend(Gtk.Label(label=tr("mv_warn"), wrap=True, xalign=0, max_width_chars=60,
                              css_classes=["dim-label"]))
        box.prepend(where)
        box.prepend(Gtk.Label(label=tr("mv_where"), xalign=0))
        d = self._dialog(f"{tr('op_move')}: {src.path}", tr("mv_body", p=src.path, sz=human(src.size_b)), box)
        self._bind_typed(d, entry, src)

        def on_resp(_d, r):
            if r != "yes":
                return
            dd, seg = cands[where.get_selected()]
            size_gib = -(-src.size_b // (1024 ** 2)) * (1024 ** 2) / 1024 ** 3
            n0 = len(self.queue)
            new_path = []

            def b_create():
                op = qo.op_create(dd, seg, size_gib, "none", "")
                new_path.append(op.target)
                return op

            def b_clone():
                sd, sp = self._vfind(src.path)
                nd, npart = self._vfind(new_path[0])
                return qo.op_clone(sd, sp, nd, npart, False)

            def b_delete():
                sd, sp = self._vfind(src.path)
                return qo.op_delete(sd, sp)
            for b in (b_create, b_clone, b_delete):
                if not self._enqueue(b):
                    while len(self.queue) > n0:
                        self.queue.undo()
                    self._render()
                    self._update_queue_ui()
                    return
        d.connect("response", on_resp)
        d.present()

    # ---------- точка монтирования ----------
    def _op_mount(self):
        if self._queue_blocks():
            return
        sel = self._sel()
        if not sel:
            return
        _disk, part = sel
        if part.fstype == "apfs":
            return self._apfs(part, browse=False)
        mounts = diskops.real_mounts(part)
        if mounts:
            d = self._dialog(f"{tr('op_mount')}: {part.path}", tr("mp_mounted", p=part.path, m=", ".join(mounts)),
                             yes_key="mp_umount", destructive=False)

            def on_un(_d, r):
                if r != "yes":
                    return
                try:
                    cmd = diskops.build_unmount(part)
                except PlanError as e:
                    return self._info(tr("mp_sys") if str(e) == "protected" else str(e))
                self.win.run_job(tr("job_umount", dev=part.path), cmd, root=True, on_done=self._after_op)
            d.connect("response", on_un)
            return d.present()
        try:
            diskops.check_mountable(part)
        except PlanError as e:
            return self._info(str(e))
        entry = Gtk.Entry(text=diskops.suggest_mountdir(part))
        ro = Gtk.CheckButton(label=tr("mp_ro"))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for w in (Gtk.Label(label=tr("mp_dir"), xalign=0), entry, ro):
            box.append(w)
        d = self._dialog(f"{tr('op_mount')}: {part.path}", tr("mp_body", p=part.path), box, destructive=False)

        def on_resp(_d, r):
            if r != "yes":
                return
            try:
                cmd = diskops.build_mount(part, entry.get_text().strip(), ro.get_active())
            except PlanError as e:
                return self._info(str(e))
            self.win.run_job(tr("job_mount", dev=part.path), cmd, root=True, on_done=self._after_op)
        d.connect("response", on_resp)
        d.present()

    # ---------- диски macOS (APFS): только просмотр ----------
    @staticmethod
    def _user():
        import pwd
        return os.environ.get("SUDO_USER") or pwd.getpwuid(os.getuid()).pw_name

    def _apfs(self, part, browse):
        try:
            target = apfs_logic.mountdir(part.path, self._user())
        except ValueError as e:
            return self._info(str(e))
        try:
            with open("/proc/self/mounts", encoding="utf-8", errors="replace") as fh:
                mounted = apfs_logic.mounted_at(fh.read(), target)
        except OSError:
            mounted = False
        if mounted:
            if browse:
                return self._open_folder(target)
            d = self._dialog(tr("apfs_title"), tr("apfs_mounted", m=target), yes_key="apfs_unmount", destructive=False)

            def on_un(_d, r):
                if r == "yes":
                    self.win.run_job(tr("job_umount", dev=part.path), apfs_logic.unmount_script(target), root=True,
                                     on_done=self._after_op)
            d.connect("response", on_un)
            return d.present()
        if not shutil.which(apfs_logic.TOOL):
            return self._info(tr("apfs_missing"))
        d = self._dialog(tr("apfs_title"), tr("apfs_body", p=part.path), yes_key="apfs_btn", destructive=False)

        def on_resp(_d, r):
            if r != "yes":
                return
            script = apfs_logic.mount_script(part.path, target)

            shown = []

            def done(job):
                if shown:
                    return
                shown.append(1)
                ok = job.state == DONE
                self.refresh()
                self.win._disks_event()
                if not ok:
                    tail = "\n".join(job.tail[-4:])
                    hint = apfs_logic.hint_for_error(tail)
                    msg = tr("apfs_fail", e=tail)
                    if hint == "encrypted":
                        msg += "\n\n" + tr("apfs_enc")
                    return self._info(msg)
                self.win.set_status(tr("apfs_ok"))
                if browse:
                    self._open_folder(target)
            self.win.run_job(tr("job_mount_mac", dev=part.path), script, root=True, on_done=done, quiet=True)
        d.connect("response", on_resp)
        d.present()

    # ---------- обзор файлов ----------
    def _op_browse(self):
        if self._queue_blocks():
            return
        sel = self._sel()
        if not sel:
            return
        _disk, part = sel
        if part.fstype == "apfs":
            return self._apfs(part, browse=True)
        mounts = diskops.real_mounts(part)
        if mounts:
            return self._open_folder(mounts[0])
        try:
            diskops.check_mountable(part)
        except PlanError:
            return self._info(tr("br_none", fs=part.fstype or "raw"))
        self.win.set_status(tr("br_mounting"))
        self.win.run_job(tr("job_mount", dev=part.path), f"udisksctl mount -b {part.path}", root=False,
                         quiet=True, on_done=lambda j: self._after_browse_mount(j))

    def _after_browse_mount(self, job):
        mp = diskops.parse_udisks_mount(job.tail) if job.state == DONE else ""
        self.refresh()
        if not mp:
            return self._info(tr("mp_bad", e="\n".join(job.tail[-4:])))
        self._open_folder(mp)

    def _open_folder(self, path):
        import subprocess
        try:
            subprocess.Popen(["xdg-open", path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as e:
            self._info(tr("mp_bad", e=str(e)))

    # ---------- бэкап / откат таблиц разделов ----------
    def _backup_count(self) -> int:
        return len(diskops.list_snapshots(os.path.expanduser("~/partition_backups")))

    def _backup_dialog(self):
        if self._queue_blocks():
            return
        bk = os.path.expanduser("~/partition_backups")
        snaps = diskops.list_snapshots(bk)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, width_request=640)
        outer.append(Gtk.Label(label=tr("rb_auto"), wrap=True, xalign=0, max_width_chars=70, css_classes=["dim-label"]))
        drop = None
        now_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, css_classes=["acr-block"],
                          margin_top=4)
        after_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, css_classes=["acr-block"],
                            margin_top=4)
        verdict = Gtk.Label(wrap=True, xalign=0, max_width_chars=70)
        if snaps:
            drop = Gtk.DropDown.new_from_strings(
                [f"{diskops.pretty_stamp(st)} • {diskops.snapshot_describe(fl)}" for st, fl in snaps])
            outer.append(drop)
            cols = Gtk.Box(spacing=10, homogeneous=True)
            for title, cbox in ((tr("rb_now"), now_box), (tr("rb_after"), after_box)):
                cbox.append(Gtk.Label(label=title, xalign=0, css_classes=["heading"], margin_start=10, margin_top=8))
                cols.append(cbox)
            outer.append(cols)
            outer.append(verdict)
        else:
            outer.append(Gtk.Label(label=tr("rb_none"), wrap=True, xalign=0, max_width_chars=60))

        def fill(cbox, title, table, path):
            while cbox.get_last_child() is not None and cbox.get_last_child() != cbox.get_first_child():
                cbox.remove(cbox.get_last_child())
            if table is None:
                cbox.append(Gtk.Label(label=f"{path}: {tr('rb_gone')}", xalign=0, margin_start=10, margin_bottom=8))
                return
            pt, parts = table
            text = tr("rb_disk_line", d=path, t=pt.upper().replace("DOS", "MBR"), n=len(parts))
            text += "".join(f"\n• {name}: {human(size)}" for name, size in parts)
            cbox.append(Gtk.Label(label=text, xalign=0, wrap=True, margin_start=10, margin_end=10, margin_bottom=8,
                                  selectable=True))

        def show(*_):
            if drop is None:
                return
            _stamp, files = snaps[drop.get_selected()]
            for cbox in (now_box, after_box):
                while cbox.get_last_child() is not None and cbox.get_last_child() != cbox.get_first_child():
                    cbox.remove(cbox.get_last_child())
            same_all = True
            for path, now, after, same in diskops.snapshot_preview(bk, files, self.disks):
                fill(now_box, tr("rb_now"), now, path)
                fill(after_box, tr("rb_after"), after, path)
                same_all = same_all and same
            verdict.set_label(tr("rb_same") if same_all else tr("rb_diff"))
        if drop is not None:
            drop.connect("notify::selected", show)
            show()
        d = Adw.MessageDialog.new(self.win, tr("btn_backup"), "")
        d.set_extra_child(outer)
        d.add_response("close", tr("out_close"))
        d.add_response("snap", tr("rb_snap"))
        if snaps:
            d.add_response("delete", tr("rb_delete"))
            d.add_response("restore", tr("rb_restore"))
            d.set_response_appearance("restore", Adw.ResponseAppearance.DESTRUCTIVE)
            d.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("close")

        def on_resp(_d, r):
            if r == "snap":
                self._manual_snapshot(bk)
            elif r == "restore" and drop is not None:
                self._restore_confirm(bk, *snaps[drop.get_selected()])
            elif r == "delete" and drop is not None:
                self._delete_set(bk, snaps[drop.get_selected()][1])
        d.connect("response", on_resp)
        d.present()

    def _delete_set(self, bk, files):
        d = self._dialog(tr("rb_delete"), tr("rb_delete_q", n=len(files)))

        def on(_d, r):
            if r == "yes":
                diskops.delete_snapshot_set(bk, files)
                self._update_backup_label()
        d.connect("response", on)
        d.present()

    def _update_backup_label(self):
        lbl = getattr(self, "btn_backup", None)
        if lbl is not None:
            lbl.get_child().get_last_child().set_label(f"{tr('btn_backup')} ({self._backup_count()})")

    def _manual_snapshot(self, bk):
        import time
        try:
            cmd = diskops.build_manual_snapshot(self.disks, bk, time.strftime("%Y%m%d_%H%M%S"),
                                                f"{os.getuid()}:{os.getgid()}")
        except PlanError as e:
            return self._info(tr("rb_nodisks") if str(e) == "nodisks" else str(e))
        self.win.run_job(tr("rb_snap"), cmd, root=True, ok_msg=tr("rb_snap_ok"))

    def _restore_confirm(self, bk, stamp, files):
        owner = f"{os.getuid()}:{os.getgid()}"
        try:
            cmd = diskops.build_restore(files, self.disks, bk, owner)
        except PlanError as e:
            kind, _, dev = str(e).partition(":")
            return self._info(tr("rb_busy", d=dev) if kind == "busy" else
                              tr("rb_nodisk", d=dev) if kind == "nodisk" else str(e))
        word = tr("rb_word")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(Gtk.Label(label=tr("rb_warn"), wrap=True, xalign=0, max_width_chars=60,
                             css_classes=["dim-label"]))
        box.append(Gtk.Label(label=tr("rb_type", w=word), wrap=True, xalign=0))
        entry = Gtk.Entry()
        box.append(entry)
        d = self._dialog(f"{tr('rb_restore')} {diskops.pretty_stamp(stamp)}", diskops.snapshot_describe(files), box)
        d.set_response_enabled("yes", False)
        entry.connect("changed", lambda e: d.set_response_enabled("yes", e.get_text().strip().upper() == word))
        d.connect("response", lambda _d, r: self.win.run_job(
            f"{tr('rb_restore')} {diskops.pretty_stamp(stamp)}", cmd, root=True, on_done=self._after_op)
            if r == "yes" else None)
        d.present()


class _Named:
    def __init__(self, name):
        self.name = name
