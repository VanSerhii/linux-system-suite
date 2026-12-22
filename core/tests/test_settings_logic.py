import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core import settings_logic as S  # noqa: E402


def test_roundtrip_and_corrupt(tmp_path):
    p = str(tmp_path / "d" / "s.json")
    assert S.load(p) == {}
    assert S.save({"bottom_pad": 90, "maximized": True}, p)
    assert S.load(p) == {"bottom_pad": 90, "maximized": True}
    with open(p, "w") as fh:
        fh.write("{ битый")
    assert S.load(p) == {}
    with open(p, "w") as fh:
        fh.write("[1,2]")
    assert S.load(p) == {}


def test_clamp_and_size():
    assert S.clamp_pad(-5) == 0 and S.clamp_pad("x") == 0 and S.clamp_pad(999) == 200 and S.clamp_pad(90) == 90
    assert S.normal_size({}) == S.DEFAULT_SIZE
    assert S.normal_size({}, (1920, 1080)) == (1180, 780)          # помещается
    assert S.normal_size({"w": 3000, "h": 3000}, (1920, 1080)) == (1820, 840)   # не больше экрана минус панель и док
    assert S.normal_size({"w": "x"}) == S.DEFAULT_SIZE
    assert S.normal_size({"w": 100, "h": 100}) == (900, 600)
