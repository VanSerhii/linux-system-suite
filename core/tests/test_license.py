import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")


def test_license_files_present():
    lic = open(os.path.join(ROOT, "LICENSE"), encoding="utf-8").read()
    assert "GNU GENERAL PUBLIC LICENSE" in lic and "Version 3" in lic
    add = open(os.path.join(ROOT, "ADDITIONAL-TERMS.txt"), encoding="utf-8").read()
    assert "VanSerhii" in add and "section 7" in add and "github.com/VanSerhii" in add
    assert os.path.exists(os.path.join(ROOT, "packaging", "copyright"))


def test_sources_have_author_header():
    missing = []
    for base in ("app", "core"):
        for r, _d, fs in os.walk(os.path.join(ROOT, base)):
            if "tests" in r or "__pycache__" in r:
                continue
            for f in fs:
                if f.endswith(".py"):
                    head = open(os.path.join(r, f), encoding="utf-8").read(400)
                    if "SPDX-License-Identifier: GPL-3.0" not in head or "VanSerhii" not in head:
                        missing.append(f)
    assert not missing, missing
