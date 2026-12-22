import os, re, glob
H = os.path.join(os.path.dirname(__file__), "..")
CSS = open(os.path.join(H, "style.css"), encoding="utf-8").read()
# классы, которые определяет сама библиотека libadwaita/GTK
BUILTIN = {"title-1", "title-2", "title-3", "title-4", "heading", "dim-label", "caption", "card", "flat",
           "circular", "pill", "suggested-action", "destructive-action", "success", "warning", "error",
           "monospace", "boxed-list", "navigation-sidebar", "osd", "linked", "toolbar", "background"}


def test_braces_balanced():
    assert CSS.count("{") == CSS.count("}")


def test_used_classes_defined():
    defined = set(re.findall(r"\.([A-Za-z][\w-]*)", CSS))
    used = set()
    for f in glob.glob(os.path.join(H, "*.py")):
        src = open(f, encoding="utf-8").read()
        for m in re.finditer(r'css_classes=\[([^\]]*)\]|add_css_class\("([^"]+)"\)', src):
            for g in m.groups():
                if g:
                    used |= set(re.findall(r'"([A-Za-z][\w-]*)"', g))
        # классы, которые возвращают функции: ищем строки с известными префиксами
        used |= set(re.findall(r'"((?:acr|seg|pill|os|ft|val|bar|btn|part|dash|top|side|sec|status|empty|queue|dm)-[\w-]*)"', src))
    assert not (used - defined - BUILTIN), used - defined - BUILTIN


def test_restored_classes_present():
    for c in ("card-item", "drive-selected", "os-badge", "pill-sys", "seg-bar", "fsck-pb"):
        assert "." + c in CSS, c
