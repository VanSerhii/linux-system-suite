import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import deps_logic as D  # noqa: E402


def test_missing_by_binaries():
    have = lambda b: b not in ("ntfsresize", "apfs-fuse")  # noqa: E731
    ids = [c.id for c in D.missing(have)]
    assert ids == ["ntfs", "apfs"]
    assert D.missing(lambda b: True) == []
    lv = D.by_level(D.missing(lambda b: False))
    assert len(lv["required"]) == 4 and any(c.id == "apfs" for c in lv["optional"])


def test_install_script_only_known_packages():
    s = D.install_script([c for c in D.COMPONENTS if c.id in ("ntfs", "apfs")])
    assert "ntfs-3g" in s and "libfuse3-dev" in s and "github.com/sgan81/apfs-fuse" in s and s.rstrip().endswith('/usr/local/bin/apfs-fuse && cd / && rm -rf "$T"')
    s2 = D.install_script([c for c in D.COMPONENTS if c.id == "ntfs"])
    assert s2.endswith("--no-install-recommends ntfs-3g")
    with pytest.raises(ValueError):
        D.install_script([D.Component("x", "evil; rm -rf /", ("x",), D.OPTIONAL)])
    with pytest.raises(ValueError):
        D.install_script([])


def test_shell_script_matches_repo_file():
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    with open(os.path.join(here, "tools", "install_deps.sh"), encoding="utf-8") as fh:
        assert fh.read() == D.shell_script_text()


def test_every_component_has_texts():
    """Для каждого компонента есть название и пояснение на всех языках (иначе в окне видны служебные ключи)."""
    from app.translations import TEXTS
    for lang in TEXTS:
        for c in D.COMPONENTS:
            assert "dep_" + c.id in TEXTS[lang], (lang, c.id)
            assert "dep_" + c.id + "_why" in TEXTS[lang], (lang, c.id)


def test_python_module_component_and_attention():
    have = lambda b: True  # noqa: E731
    assert D.missing(have, lambda m: True) == []
    assert [c.id for c in D.missing(have, lambda m: m != "cryptography")] == ["crypto"]
    assert [c.id for c in D.need_attention(have, lambda m: False)] == ["crypto"]
    assert "python3-cryptography" in D.install_script([c for c in D.COMPONENTS if c.id == "crypto"])
    assert [c.id for c in D.need_attention(lambda b: b != "apfs-fuse", lambda m: True)] == []     # apfs - необязательный
