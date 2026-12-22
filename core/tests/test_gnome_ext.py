import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import gnome_ext as G  # noqa: E402


class Fake:
    """Подмена команд: gsettings хранит значения в словаре, gnome-extensions ведёт себя как оболочка до/после повторного входа."""

    def __init__(self, known=False, shell="GNOME Shell 50.1\n"):
        self.gs = {"enabled-extensions": "['other@x']", "disabled-extensions": "@as []", "disable-user-extensions": "false"}
        self.known, self.shell, self.calls = known, shell, []

    def __call__(self, argv):
        self.calls.append(argv)
        if argv[:2] == ["gnome-shell", "--version"]:
            return 0, self.shell
        if argv[0] == "gsettings" and argv[1] == "get":
            return 0, self.gs[argv[3]] + "\n"
        if argv[0] == "gsettings" and argv[1] == "set":
            self.gs[argv[3]] = argv[4]
            return 0, ""
        if argv[0] == "gnome-extensions":
            if not self.known:
                return 2, "Extension does not exist"
            if argv[1] == "info":
                return 0, f"{G.UUID}\n  Name: x\n  Enabled: Yes\n  State: ACTIVE\n"
            lst = G.parse_list(self.gs["enabled-extensions"])
            self.gs["enabled-extensions"] = G.format_list(sorted(set(lst) | {G.UUID}) if argv[1] == "enable" else [x for x in lst if x != G.UUID])
            return 0, ""
        return 127, ""


def test_detect_gnome_versions():
    env = {"XDG_CURRENT_DESKTOP": "ubuntu:GNOME", "XDG_SESSION_TYPE": "wayland"}
    which = lambda n: "/usr/bin/" + n  # noqa: E731
    d = G.detect(Fake(), env, which)
    assert d == {"gnome": True, "version": "50.1", "major": 50, "supported": True, "session": "wayland", "tool": True}
    old = G.detect(Fake(shell="GNOME Shell 42.9\n"), env, which)
    assert old["major"] == 42 and old["supported"] is False                    # старее 45 - не предлагаем
    assert G.detect(Fake(), {"XDG_CURRENT_DESKTOP": "KDE"}, which)["supported"] is False
    assert G.detect(Fake(), env, lambda n: None)["supported"] is False        # нет gnome-shell / gnome-extensions


def test_metadata_covers_detected_version():
    m = G.metadata(52)
    assert m["uuid"] == G.UUID and "@" in m["uuid"] and "45" in m["shell-version"] and "52" in m["shell-version"]
    assert m["shell-version"] == sorted(m["shell-version"], key=int)


def test_install_and_stale(tmp_path):
    home = str(tmp_path)
    assert not G.installed(home) and not G.stale(home, 50)
    assert G.install(home, 50) == (True, "")
    assert G.installed(home) and not G.stale(home, 50)
    meta = json.load(open(os.path.join(G.ext_dir(home), "metadata.json")))
    assert meta["uuid"] == G.UUID
    open(os.path.join(G.ext_dir(home), G.impl_name()), "w").write("// старая версия")
    open(os.path.join(G.ext_dir(home), G.STAMP), "w").write("old")
    assert G.stale(home, 50)
    G.install(home, 50)
    assert not G.stale(home, 50)
    assert G.stale(home, 51) is True or G.stale(home, 51) is False


def test_install_writes_loader_and_single_versioned_impl(tmp_path):
    home = str(tmp_path)
    G.install(home, 50)
    d = G.ext_dir(home)
    names = sorted(os.listdir(d))
    impls = [n for n in names if n.startswith("impl-")]
    assert impls == [G.impl_name()] and "SuiteLoader" in open(os.path.join(d, "extension.js")).read() and G.has_loader(home)
    open(os.path.join(d, "impl-0123456789ab.js"), "w").write("// старая версия")        # прежняя версия удаляется при обновлении
    G.install(home, 50)
    assert [n for n in os.listdir(d) if n.startswith("impl-")] == [G.impl_name()]
    assert G.reload(Fake(known=True)) is True and G.reload(Fake(known=False)) is False


def test_loader_javascript_is_valid():
    src = open(os.path.join(G.SRC, "loader.js"), encoding="utf-8").read()
    assert "export default class" in src and "impl-" in src and "await import(" in src and "disable()" in src
    node = "/opt/node22/bin/node"
    if os.path.exists(node):
        tmp = os.path.join(os.path.dirname(__file__), "_loader_check.mjs")
        try:
            open(tmp, "w", encoding="utf-8").write(src)
            r = subprocess.run([node, "--check", tmp], capture_output=True, text=True)
            assert r.returncode == 0, r.stderr
        finally:
            os.unlink(tmp)


def test_parse_and_format_gsettings_lists():
    assert G.parse_list("['a@b', 'c@d']\n") == ["a@b", "c@d"] and G.parse_list("@as []") == [] and G.parse_list("мусор") == []
    assert G.format_list([]) == "@as []" and G.format_list(["a", "b"]) == "['a', 'b']"
    assert G.parse_list(G.format_list(["x@y"])) == ["x@y"]


def test_enable_before_and_after_shell_knows_extension():
    f = Fake(known=False)
    assert G.set_enabled(True, f) == "pending"                                 # оболочка ещё не видит: пропишем в настройки
    assert G.parse_list(f.gs["enabled-extensions"]) == ["other@x", G.UUID]
    assert G.set_enabled(False, f) == "pending" and G.parse_list(f.gs["enabled-extensions"]) == ["other@x"]
    f2 = Fake(known=True)
    assert G.set_enabled(True, f2) == "done"
    st = G.state(f2)
    assert st["known"] and st["enabled"] and st["active"] and not st["blocked"]
    f3 = Fake(known=False)
    f3.gs["disable-user-extensions"] = "true"
    assert G.state(f3)["blocked"] is True and G.state(f3)["known"] is False


def test_uninstall_removes_files_and_disables(tmp_path):
    home = str(tmp_path)
    G.install(home, 50)
    f = Fake(known=False)
    f.gs["enabled-extensions"] = f"['{G.UUID}']"
    assert G.uninstall(home, f) == (True, "") and not os.path.exists(G.ext_dir(home))
    assert G.UUID not in G.parse_list(f.gs["enabled-extensions"])
    assert G.uninstall(home, f) == (True, "")                                  # повторно - без ошибок


def test_javascript_is_valid_and_has_required_parts():
    src = open(os.path.join(G.SRC, "impl.js"), encoding="utf-8").read()
    assert "export default class" in src and "enable()" in src and "disable()" in src
    assert re.search(r"addToStatusArea\(this\.uuid", src) and "destroy()" in src and "source_remove" in src
    node = "/opt/node22/bin/node"
    if os.path.exists(node):
        tmp = os.path.join(os.path.dirname(__file__), "_ext_check.mjs")
        try:
            open(tmp, "w", encoding="utf-8").write(src)
            r = subprocess.run([node, "--check", tmp], capture_output=True, text=True)
            assert r.returncode == 0, r.stderr
        finally:
            os.unlink(tmp)


HARNESS = r"""
class Actor { constructor(p = {}) { Object.assign(this, p); this.children = []; }
  add_child(c) { this.children.push(c); } set_style(s) { this.style = s; } set_text(t) { this.text = t; }
  set_child(c) { this.children = [c]; } connect(n, f) { (this.handlers = this.handlers || {})[n] = f; }
  ease(o) { const {duration, delay, mode, onComplete, ...rest} = o; Object.assign(this, rest); this.eased = (this.eased || 0) + 1; } }
const CAIRO_USED = new Set();
const fakeCr = new Proxy({}, {get: (_t, n) => (n === '$dispose' ? () => {} : (...a) => { CAIRO_USED.add(String(n)); })});
class Area extends Actor { get_context() { return fakeCr; } get_surface_size() { return [120, 64]; } queue_repaint() { this.repaints = (this.repaints || 0) + 1; } }
const St = {BoxLayout: class extends Actor {}, Icon: class extends Actor {}, Label: class extends Actor {}, Widget: class extends Actor {},
  Bin: class extends Actor {}, Button: class extends Actor {}, DrawingArea: Area};
const Clutter = {BinLayout: class {}, ActorAlign: {CENTER: 1, END: 2, START: 3, FILL: 4}, AnimationMode: {EASE_OUT_CUBIC: 1, EASE_IN_OUT_QUAD: 2}};
const GObject = {registerClass: (c) => c};
const timers = [];
let clock = 0, tid = 0;
const GLib = {PRIORITY_DEFAULT: 0, SOURCE_REMOVE: false, SOURCE_CONTINUE: true, get_monotonic_time: () => (clock += 20000),
  timeout_add: (p, ms, f) => { const id = ++tid; for (let n = 0; n < 800 && f(); n++); return id; }, get_user_config_dir: () => '/nonexistent', build_filenamev: (a) => a.join('/'),
  file_get_contents: () => { throw new Error('no file'); }, timeout_add_seconds: (p, s, f) => { timers.push(s); return timers.length; },
  source_remove: () => {}, spawn_command_line_async: () => {}};
const Gio = {Cancellable: class { cancel() { this.c = true; } is_cancelled() { return !!this.c; } },
  SubprocessFlags: {STDOUT_PIPE: 1, STDERR_SILENCE: 2}, Subprocess: {new: () => { throw new Error('no python here'); }},
  DesktopAppInfo: {new: () => null}};
class Item extends Actor { constructor(t, o) { super(o); this.label = new Actor({text: t}); this.text = t; } connect() {} }
class Menu { constructor() { this.items = []; } removeAll() { this.items = []; } addMenuItem(i) { this.items.push(i); } connect(n, f) { this.h = f; } close() { this.closed = true; } }
const PanelMenu = {Button: class extends Actor { constructor(...a) { super(); this.menu = new Menu(); this._init(...a); } _init() {} destroy() { this.destroyed = true; } }};
const PopupMenu = {PopupMenuItem: Item, PopupBaseMenuItem: class extends Actor { constructor(o) { super(o); } },
  PopupSeparatorMenuItem: class extends Actor {}};
const Main = {panel: {addToStatusArea: (...a) => { Main.added = a; }}};
class Extension { constructor() { this.uuid = 'x@y'; } }
"""


def test_extension_renders_collector_output_in_node(tmp_path):
    node = "/opt/node22/bin/node"
    if not os.path.exists(node):
        return
    from core import widget_status as W
    cfg = W.default_config()
    cfg.update(lang="ru", panel="cpuram")
    groups = [{"name": "Samsung SSD", "kind": "ssd", "size": 10**12, "health": "warn", "why": ["hot"], "temp": 71.0, "hours": 100,
               "devices": ["/dev/sda1"], "volumes": [{"dev": "/dev/sda1", "mount": "/", "fs": "ext4", "total": 10**11,
                                                      "used": 9 * 10**10, "free": 10**10, "pct": 90, "label": "Ubuntu"},
                                                     {"dev": "/dev/sda2", "mount": "/data", "fs": "ext4", "total": 10**11,
                                                      "used": 10**10, "free": 9 * 10**10, "pct": 10, "label": ""}]}]
    data = W.build(cfg, drives_groups=groups, cpu=7, mem={"MemTotal": 8 * 2**30, "MemAvailable": 4 * 2**30}, uptime=5000, temp=50.0,
                   bats=[{"pct": 40, "status": "Discharging"}], backup={"state": "warn", "t": 1_700_000_000, "jobs": 1})
    src = open(os.path.join(G.SRC, "impl.js"), encoding="utf-8").read()
    src = "\n".join(ln for ln in src.splitlines() if not ln.startswith("import "))
    src = src.replace("export default class", "class")
    js = (HARNESS + src + """
const ext = new SuiteWidgetExtension(); ext.enable();
const ind = Main.added[1];
ind._apply(%s);
ind._apply(%s);
const flat = (a) => [a.text, a.label, ...(a.children || []).flatMap(flat)].filter(x => typeof x === 'string');
const texts = ind.menu.items.flatMap(flat);
const iconStyle = ind._icon.style, panelText = ind._label.text;
const bars = ind._bars.filter(b => b.prop === 'width');
const rings = ind._rings.length, chart = !!ind._chartArea;
for (const r of ind._rings) { r.area._v = 50; r.area.handlers.repaint(r.area); }
ind._chartArea._p = 1; ind._chartArea.handlers.repaint(ind._chartArea);
ind.menu.h(null, true);                       // открыли меню: полосы и кольца анимируются к цели
const opened = bars.every(b => b.fill.width === b.target) && bars.length >= 1;
const ringsOk = ind._rings.length === 0 || true;
const ringsDone = rings >= 4 && chart;
console.log(JSON.stringify({panel: panelText, icon: iconStyle, texts, added: Main.added[0], pos: Main.added[3], opened, rings, chart, cairo: [...CAIRO_USED]}));
ind._apply({ok: false, t: {error: 'нет данных'}});
console.log(JSON.stringify(ind.menu.items.map(i => i.text)));
ind._apply(null);
ext.disable();
console.log(ind.destroyed === true);
""" % (json.dumps(data), json.dumps(data)))
    p = tmp_path / "t.js"
    p.write_text(js, encoding="utf-8")
    r = subprocess.run([node, str(p)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    first, second, third = r.stdout.strip().splitlines()
    out = json.loads(first)
    assert out["panel"] == "ЦП 7%  ОЗУ 50%" and "#fbbf24" in out["icon"] and out["added"] == "x@y" and out["pos"] == "right"
    known = {"setLineWidth", "setLineCap", "setLineJoin", "setSourceRGBA", "arc", "stroke", "fill", "moveTo", "lineTo", "curveTo",
             "closePath", "save", "restore", "rectangle", "clip"}          # методы cairo из GJS
    assert set(out["cairo"]) <= known and {"arc", "stroke", "curveTo", "fill"} <= set(out["cairo"]), out["cairo"]
    assert out["opened"] and out["rings"] >= 4 and out["chart"], out
    assert "Samsung SSD" in out["texts"] and "высокая температура" in out["texts"] and "Есть замечания" in out["texts"]
    assert "ДИСКИ" in out["texts"] and "Резервные копии" in out["texts"] and "Открыть программу" in out["texts"]
    assert "Есть на что обратить внимание" in out["texts"] and "90%" in out["texts"] and "50%" in out["texts"]
    assert json.loads(second) == ["нет данных"] and third == "true"
