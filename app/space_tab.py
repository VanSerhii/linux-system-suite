# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Место на диске»: папки и диски, самые большие файлы и дубликаты в одном месте."""
from __future__ import annotations

from .analyze_tab import AnalyzeTab
from .dups_tab import DupsTab
from .large_tab import LargeTab
from .sectioned_tab import SectionedTab


class SpaceTab(SectionedTab):
    key = "tab_space"
    icon = "drive-harddisk-symbolic"
    SECTIONS = [("analyze", AnalyzeTab, "sp_folders"), ("large", LargeTab, "sp_large"), ("dups", DupsTab, "sp_dups")]
