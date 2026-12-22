# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Деинсталлятор»: программы + подраздел «Ядра и источники» (раньше это были две вкладки)."""
from __future__ import annotations

from .kernels_tab import KernelsTab
from .sectioned_tab import SectionedTab
from .uninstall_tab import UninstallTab


class AppsTab(SectionedTab):
    key = "tab_uninst"
    icon = "user-trash-symbolic"
    SECTIONS = [("apps", UninstallTab, "ap_apps"), ("kernels", KernelsTab, "ap_kernels")]
