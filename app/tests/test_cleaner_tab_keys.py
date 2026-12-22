import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from app.translations import TEXTS  # noqa: E402
from core import cleaner_logic as cl  # noqa: E402


def test_every_category_has_texts_in_all_languages():
    for code, d in TEXTS.items():
        for c in cl.categories():
            assert d.get(c.key) and d.get(c.key + "_d"), (code, c.key)


def test_unit_keys_exist():
    src = open(os.path.join(os.path.dirname(__file__), "..", "cleaner_tab.py"), encoding="utf-8").read()
    for k in ("cl_u_pkgs", "cl_u_files", "cl_u_vers"):
        assert k in src and all(k in d for d in TEXTS.values())


def test_combine_scripts_runs_all_and_reports_failure():
    import subprocess
    src = open(os.path.join(os.path.dirname(__file__), "..", "cleaner_tab.py"), encoding="utf-8").read()
    ns = {}
    start = src.index("    @staticmethod\n    def combine")
    body = "class X:\n" + src[start:src.index("    def _job_done")]
    exec(body, ns)  # noqa: S102
    cmd = ns["X"].combine(["echo a", "false", "echo c"])
    r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True)
    assert r.stdout.split() == ["a", "c"] and r.returncode == 1
    r = subprocess.run(["bash", "-c", ns["X"].combine(["echo a", "echo b"])], capture_output=True, text=True)
    assert r.returncode == 0
