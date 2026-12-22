import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from app.translations import TEXTS  # noqa: E402

APP = os.path.join(os.path.dirname(__file__), "..")


def test_every_backup_key_exists_in_all_languages():
    keys = set()
    for f in ("backup_tab.py", "backup_dialogs.py", "backup_pass.py"):
        src = open(os.path.join(APP, f), encoding="utf-8").read()
        keys |= set(re.findall(r'tr\("(bk_[a-z_]+)"', src))
        keys |= set(re.findall(r'"(bk_[a-z_]+)"', src))
    keys -= {"bk_bad_", "bk_sch_m_", "bk_wd_", "bk_sch_r_", "bk_sch_bad_", "bk_comp_"}
    keys |= {f"bk_sch_m_{m}" for m in ("off", "daily", "weekly", "custom")} | {f"bk_wd_{i}" for i in range(7)} | {f"bk_sch_r_{r}" for r in ("once", "days", "monthly")} | {"bk_sch_r_dates", "bk_sch_dates", "bk_sch_bad_date", "bk_sch_bad_past", "bk_sch_once", "bk_sch_days", "bk_sch_monthly"}
    keys |= {"bk_bad_name", "bk_bad_sources", "bk_bad_dest", "bk_bad_inside", "tab_backup"}
    keys |= {"bk_comp_none", "bk_comp_zlib", "bk_comp_xz", "bk_bad_comp", "bk_bad_nocrypto", "bk_bad_enc_sched"}      # из J.validate
    keys |= {"bk_bad_pw_empty", "bk_bad_pw_mismatch", "bk_bad_pw_wrong"}
    for lang, t in TEXTS.items():
        missing = sorted(k for k in keys if k not in t)
        assert not missing, (lang, missing)
