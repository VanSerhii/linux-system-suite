import os
import time

from core import recfiles as rf


def test_new_run_dir_has_date_and_never_reuses(tmp_path):
    t = time.mktime((2026, 12, 19, 16, 45, 0, 0, 0, -1))
    a = rf.new_run_dir(str(tmp_path), t)
    assert os.path.basename(a) == "2026-12-19_16-45"
    os.makedirs(a)
    b = rf.new_run_dir(str(tmp_path), t)
    assert os.path.basename(b) == "2026-12-19_16-45_2" and b != a


def test_latest_run_picks_newest_or_falls_back(tmp_path):
    assert rf.latest_run(str(tmp_path)) == str(tmp_path)
    for n in ("2026-12-18_10-00", "2026-12-19_16-45", "other"):
        os.makedirs(tmp_path / n)
    assert rf.latest_run(str(tmp_path)) == str(tmp_path / "2026-12-19_16-45")
    assert rf.latest_run(str(tmp_path / "missing")) == str(tmp_path / "missing")
