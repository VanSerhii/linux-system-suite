# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Данные для виджета верхней панели GNOME. Запускается расширением отдельным процессом:
    python3 -I widget_status.py status      -> JSON в стандартный вывод
Ничего не меняет в системе (кроме редкого безопасного запроса SMART без пробуждения дисков) и не требует прав администратора.
Любая ошибка внутри даёт частичный ответ, а не падение: виджет не должен зависеть от капризов одного датчика."""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Dict, List, Optional

if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import backup_jobs as J  # noqa: E402
from core import appid  # noqa: E402
from core import opsstate  # noqa: E402
from core import disk_health as DH  # noqa: E402
from core import health_logic as hl  # noqa: E402
from core.schedule import _size  # noqa: E402
from core import sysinfo  # noqa: E402

CONFIG = os.path.join(appid.config_dir(), "widget.json")
STATE = os.path.join(appid.cache_dir(), "smart_try.json")
PANEL_MODES = ("none", "cpu", "ram", "cpuram", "disk")
ITEMS = ("disks", "cpu", "ram", "temp", "battery", "backup")


def default_config() -> Dict[str, object]:
    return {"cli": "", "lang": "", "interval": 30, "panel": "none", "notify": True, "show": {k: True for k in ITEMS}}


def load_config(path: str = CONFIG) -> Dict[str, object]:
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return default_config()
    return load_config_from(raw)


def load_config_from(raw: object) -> Dict[str, object]:
    """Приводит любые данные к допустимым настройкам (лишнее и неверное отбрасывается)."""
    cfg = default_config()
    if isinstance(raw, dict):
        if isinstance(raw.get("cli"), str):
            cfg["cli"] = raw["cli"]
        if isinstance(raw.get("lang"), str):
            cfg["lang"] = raw["lang"]
        try:
            cfg["interval"] = max(10, min(600, int(raw.get("interval", 30))))
        except (TypeError, ValueError):
            pass
        cfg["notify"] = bool(raw.get("notify", True))
        if raw.get("panel") in PANEL_MODES:
            cfg["panel"] = raw["panel"]
        if isinstance(raw.get("show"), dict):
            cfg["show"] = {k: bool(raw["show"].get(k, True)) for k in ITEMS}
    return cfg


def save_config(cfg: Dict[str, object], path: str = CONFIG) -> bool:
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


# Тексты виджета (само расширение языка не знает: всё готовое приходит отсюда)
T: Dict[str, Dict[str, str]] = {
    "ru": {"disks": "Диски", "system": "Система", "backups": "Резервные копии", "open": "Открыть программу",
           "h_ok": "Здоров", "h_warn": "Есть замечания", "h_bad": "Опасно: проверьте диск", "h_unknown": "Здоровье пока неизвестно",
           "why_smart_failing": "SMART сообщает о неисправности", "why_smart_past": "раньше были сбои или плохие секторы",
           "why_hot": "высокая температура", "why_smart_critical": "критическое предупреждение NVMe",
           "free": "свободно {free}", "other": "Другие тома", "cpu": "Процессор", "ram": "Память", "temp": "Температура",
           "battery": "Батарея", "uptime": "Работает", "b_none": "Копирование не настроено", "b_never": "Копий ещё не было",
           "b_ok": "Последняя копия: {when}", "b_warn": "Последняя копия с пропусками: {when}", "setup": "Откройте программу и настройте виджет",
           "error": "Нет данных. Проверьте, что программа установлена.", "p_cpu": "ЦП", "p_ram": "ОЗУ", "p_disk": "Диск",
           "d": "д", "h": "ч", "m": "мин", "hours": "наработка {h} ч", "used": "занято {pct}%", "charging": "заряжается", "s_ok": "Всё в порядке", "s_warn": "Есть на что обратить внимание", "s_bad": "Нужны действия", "load": "Нагрузка", "ops": "Операции", "ops_of": "{i} из {n}", "ops_wait": "в очереди", "ops_files": "осталось файлов: {n}", "ops_left": "ещё {t}"},
    "uk": {"disks": "Диски", "system": "Система", "backups": "Резервні копії", "open": "Відкрити програму",
           "h_ok": "Справний", "h_warn": "Є зауваження", "h_bad": "Небезпечно: перевірте диск", "h_unknown": "Стан поки невідомий",
           "why_smart_failing": "SMART повідомляє про несправність", "why_smart_past": "раніше були збої або погані сектори",
           "why_hot": "висока температура", "why_smart_critical": "критичне попередження NVMe",
           "free": "вільно {free}", "other": "Інші томи", "cpu": "Процесор", "ram": "Пам’ять", "temp": "Температура",
           "battery": "Батарея", "uptime": "Працює", "b_none": "Копіювання не налаштовано", "b_never": "Копій ще не було",
           "b_ok": "Остання копія: {when}", "b_warn": "Остання копія з пропусками: {when}", "setup": "Відкрийте програму й налаштуйте віджет",
           "error": "Немає даних. Перевірте, що програму встановлено.", "p_cpu": "ЦП", "p_ram": "ОЗП", "p_disk": "Диск",
           "d": "д", "h": "г", "m": "хв", "hours": "напрацювання {h} г", "used": "зайнято {pct}%", "charging": "заряджається", "s_ok": "Усе гаразд", "s_warn": "Є на що звернути увагу", "s_bad": "Потрібні дії", "load": "Навантаження", "ops": "Операції", "ops_of": "{i} з {n}", "ops_wait": "у черзі", "ops_files": "залишилось файлів: {n}", "ops_left": "ще {t}"},
    "en": {"disks": "Disks", "system": "System", "backups": "Backups", "open": "Open the program",
           "h_ok": "Healthy", "h_warn": "Has warnings", "h_bad": "Dangerous: check the disk", "h_unknown": "Health not known yet",
           "why_smart_failing": "SMART reports a failure", "why_smart_past": "past failures or bad sectors",
           "why_hot": "high temperature", "why_smart_critical": "NVMe critical warning",
           "free": "{free} free", "other": "Other volumes", "cpu": "Processor", "ram": "Memory", "temp": "Temperature",
           "battery": "Battery", "uptime": "Uptime", "b_none": "Backups are not set up", "b_never": "No backups yet",
           "b_ok": "Last backup: {when}", "b_warn": "Last backup had skipped files: {when}", "setup": "Open the program and set up the widget",
           "error": "No data. Check that the program is installed.", "p_cpu": "CPU", "p_ram": "RAM", "p_disk": "Disk",
           "d": "d", "h": "h", "m": "min", "hours": "{h} h powered on", "used": "{pct}% used", "charging": "charging", "s_ok": "All is well", "s_warn": "Needs a look", "s_bad": "Action needed", "load": "Load", "ops": "Operations", "ops_of": "{i} of {n}", "ops_wait": "queued", "ops_files": "files left: {n}", "ops_left": "{t} left"},
    "de": {"disks": "Datenträger", "system": "System", "backups": "Sicherungen", "open": "Programm öffnen",
           "h_ok": "Gesund", "h_warn": "Auffälligkeiten", "h_bad": "Gefahr: Datenträger prüfen", "h_unknown": "Zustand noch unbekannt",
           "why_smart_failing": "SMART meldet einen Fehler", "why_smart_past": "frühere Fehler oder defekte Sektoren",
           "why_hot": "hohe Temperatur", "why_smart_critical": "kritische NVMe-Warnung",
           "free": "{free} frei", "other": "Weitere Laufwerke", "cpu": "Prozessor", "ram": "Speicher", "temp": "Temperatur",
           "battery": "Akku", "uptime": "Laufzeit", "b_none": "Sicherung nicht eingerichtet", "b_never": "Noch keine Sicherung",
           "b_ok": "Letzte Sicherung: {when}", "b_warn": "Letzte Sicherung mit übersprungenen Dateien: {when}", "setup": "Programm öffnen und Widget einrichten",
           "error": "Keine Daten. Ist das Programm installiert?", "p_cpu": "CPU", "p_ram": "RAM", "p_disk": "Disk",
           "d": "T", "h": "Std", "m": "Min", "hours": "{h} Std Betrieb", "used": "{pct} % belegt", "charging": "lädt", "s_ok": "Alles in Ordnung", "s_warn": "Bitte hinsehen", "s_bad": "Handlung nötig", "load": "Auslastung", "ops": "Vorgänge", "ops_of": "{i} von {n}", "ops_wait": "wartet", "ops_files": "noch {n} Dateien", "ops_left": "noch {t}"},
    "es": {"disks": "Discos", "system": "Sistema", "backups": "Copias de seguridad", "open": "Abrir el programa",
           "h_ok": "Sano", "h_warn": "Con avisos", "h_bad": "Peligro: revise el disco", "h_unknown": "Estado aún desconocido",
           "why_smart_failing": "SMART informa de un fallo", "why_smart_past": "fallos o sectores defectuosos en el pasado",
           "why_hot": "temperatura alta", "why_smart_critical": "aviso crítico de NVMe",
           "free": "{free} libres", "other": "Otros volúmenes", "cpu": "Procesador", "ram": "Memoria", "temp": "Temperatura",
           "battery": "Batería", "uptime": "Encendido", "b_none": "Copias no configuradas", "b_never": "Aún no hay copias",
           "b_ok": "Última copia: {when}", "b_warn": "Última copia con archivos omitidos: {when}", "setup": "Abra el programa y configure el widget",
           "error": "Sin datos. Compruebe que el programa está instalado.", "p_cpu": "CPU", "p_ram": "RAM", "p_disk": "Disco",
           "d": "d", "h": "h", "m": "min", "hours": "{h} h de uso", "used": "{pct}% usado", "charging": "cargando", "s_ok": "Todo en orden", "s_warn": "Conviene revisar", "s_bad": "Hay que actuar", "load": "Carga", "ops": "Operaciones", "ops_of": "{i} de {n}", "ops_wait": "en cola", "ops_files": "quedan {n} archivos", "ops_left": "quedan {t}"},
    "fr": {"disks": "Disques", "system": "Système", "backups": "Sauvegardes", "open": "Ouvrir le programme",
           "h_ok": "En bonne santé", "h_warn": "Avertissements", "h_bad": "Danger : vérifiez le disque", "h_unknown": "État encore inconnu",
           "why_smart_failing": "SMART signale une panne", "why_smart_past": "pannes ou secteurs défectueux passés",
           "why_hot": "température élevée", "why_smart_critical": "alerte critique NVMe",
           "free": "{free} libres", "other": "Autres volumes", "cpu": "Processeur", "ram": "Mémoire", "temp": "Température",
           "battery": "Batterie", "uptime": "En marche", "b_none": "Sauvegardes non configurées", "b_never": "Aucune sauvegarde pour l’instant",
           "b_ok": "Dernière sauvegarde : {when}", "b_warn": "Dernière sauvegarde avec fichiers ignorés : {when}", "setup": "Ouvrez le programme et configurez le widget",
           "error": "Pas de données. Vérifiez que le programme est installé.", "p_cpu": "CPU", "p_ram": "RAM", "p_disk": "Disque",
           "d": "j", "h": "h", "m": "min", "hours": "{h} h de service", "used": "{pct} % utilisé", "charging": "en charge", "s_ok": "Tout va bien", "s_warn": "À surveiller", "s_bad": "Action nécessaire", "load": "Charge", "ops": "Opérations", "ops_of": "{i} sur {n}", "ops_wait": "en attente", "ops_files": "fichiers restants : {n}", "ops_left": "reste {t}"},
    "pl": {"disks": "Dyski", "system": "System", "backups": "Kopie zapasowe", "open": "Otwórz program",
           "h_ok": "Zdrowy", "h_warn": "Są uwagi", "h_bad": "Niebezpiecznie: sprawdź dysk", "h_unknown": "Stan jeszcze nieznany",
           "why_smart_failing": "SMART zgłasza awarię", "why_smart_past": "dawniej były błędy lub uszkodzone sektory",
           "why_hot": "wysoka temperatura", "why_smart_critical": "krytyczne ostrzeżenie NVMe",
           "free": "wolne {free}", "other": "Inne woluminy", "cpu": "Procesor", "ram": "Pamięć", "temp": "Temperatura",
           "battery": "Bateria", "uptime": "Czas pracy", "b_none": "Kopie nie są skonfigurowane", "b_never": "Nie było jeszcze kopii",
           "b_ok": "Ostatnia kopia: {when}", "b_warn": "Ostatnia kopia z pominiętymi plikami: {when}", "setup": "Otwórz program i skonfiguruj widżet",
           "error": "Brak danych. Sprawdź, czy program jest zainstalowany.", "p_cpu": "CPU", "p_ram": "RAM", "p_disk": "Dysk",
           "d": "d", "h": "godz", "m": "min", "hours": "{h} godz pracy", "used": "zajęte {pct}%", "charging": "ładuje się", "s_ok": "Wszystko w porządku", "s_warn": "Warto sprawdzić", "s_bad": "Potrzebne działanie", "load": "Obciążenie", "ops": "Operacje", "ops_of": "{i} z {n}", "ops_wait": "w kolejce", "ops_files": "pozostało plików: {n}", "ops_left": "zostało {t}"},
    "pt": {"disks": "Discos", "system": "Sistema", "backups": "Cópias de segurança", "open": "Abrir o programa",
           "h_ok": "Saudável", "h_warn": "Com avisos", "h_bad": "Perigo: verifique o disco", "h_unknown": "Estado ainda desconhecido",
           "why_smart_failing": "SMART informa uma falha", "why_smart_past": "falhas ou setores defeituosos no passado",
           "why_hot": "temperatura alta", "why_smart_critical": "alerta crítico do NVMe",
           "free": "{free} livres", "other": "Outros volumes", "cpu": "Processador", "ram": "Memória", "temp": "Temperatura",
           "battery": "Bateria", "uptime": "Ligado há", "b_none": "Cópias não configuradas", "b_never": "Ainda não há cópias",
           "b_ok": "Última cópia: {when}", "b_warn": "Última cópia com arquivos ignorados: {when}", "setup": "Abra o programa e configure o widget",
           "error": "Sem dados. Verifique se o programa está instalado.", "p_cpu": "CPU", "p_ram": "RAM", "p_disk": "Disco",
           "d": "d", "h": "h", "m": "min", "hours": "{h} h ligado", "used": "{pct}% usado", "charging": "carregando", "s_ok": "Tudo em ordem", "s_warn": "Vale conferir", "s_bad": "É preciso agir", "load": "Carga", "ops": "Operações", "ops_of": "{i} de {n}", "ops_wait": "na fila", "ops_files": "faltam {n} ficheiros", "ops_left": "faltam {t}"},
    "it": {"disks": "Dischi", "system": "Sistema", "backups": "Backup", "open": "Apri il programma",
           "h_ok": "Sano", "h_warn": "Con avvisi", "h_bad": "Pericolo: controlla il disco", "h_unknown": "Stato non ancora noto",
           "why_smart_failing": "SMART segnala un guasto", "why_smart_past": "guasti o settori danneggiati in passato",
           "why_hot": "temperatura alta", "why_smart_critical": "avviso critico NVMe",
           "free": "{free} liberi", "other": "Altri volumi", "cpu": "Processore", "ram": "Memoria", "temp": "Temperatura",
           "battery": "Batteria", "uptime": "Acceso da", "b_none": "Backup non configurati", "b_never": "Ancora nessun backup",
           "b_ok": "Ultimo backup: {when}", "b_warn": "Ultimo backup con file saltati: {when}", "setup": "Apri il programma e configura il widget",
           "error": "Nessun dato. Verifica che il programma sia installato.", "p_cpu": "CPU", "p_ram": "RAM", "p_disk": "Disco",
           "d": "g", "h": "h", "m": "min", "hours": "{h} h di attività", "used": "{pct}% usato", "charging": "in carica", "s_ok": "Tutto a posto", "s_warn": "Da controllare", "s_bad": "Serve intervenire", "load": "Carico", "ops": "Operazioni", "ops_of": "{i} di {n}", "ops_wait": "in coda", "ops_files": "file rimasti: {n}", "ops_left": "restano {t}"},
    "tr": {"disks": "Diskler", "system": "Sistem", "backups": "Yedekler", "open": "Programı aç",
           "h_ok": "Sağlıklı", "h_warn": "Uyarılar var", "h_bad": "Tehlike: diski kontrol edin", "h_unknown": "Sağlık durumu henüz bilinmiyor",
           "why_smart_failing": "SMART arıza bildiriyor", "why_smart_past": "geçmişte hata veya bozuk sektör oldu",
           "why_hot": "yüksek sıcaklık", "why_smart_critical": "NVMe kritik uyarısı",
           "free": "{free} boş", "other": "Diğer birimler", "cpu": "İşlemci", "ram": "Bellek", "temp": "Sıcaklık",
           "battery": "Pil", "uptime": "Çalışma süresi", "b_none": "Yedekleme ayarlanmadı", "b_never": "Henüz yedek yok",
           "b_ok": "Son yedek: {when}", "b_warn": "Son yedekte atlanan dosyalar var: {when}", "setup": "Programı açıp widget’ı ayarlayın",
           "error": "Veri yok. Programın kurulu olduğunu kontrol edin.", "p_cpu": "CPU", "p_ram": "RAM", "p_disk": "Disk",
           "d": "g", "h": "sa", "m": "dk", "hours": "{h} sa çalıştı", "used": "%{pct} dolu", "charging": "şarj oluyor", "s_ok": "Her şey yolunda", "s_warn": "Göz atın", "s_bad": "İşlem gerekli", "load": "Yük", "ops": "İşlemler", "ops_of": "{i} / {n}", "ops_wait": "sırada", "ops_files": "kalan dosya: {n}", "ops_left": "kalan {t}"},
}


def _eta_text(sec: int, t: Dict[str, str]) -> str:
    if sec < 3600:
        return f"{max(1, round(sec / 60))} {t['m']}"
    return f"{sec // 3600} {t['h']} {sec % 3600 // 60} {t['m']}"


def _uptime_text(sec: int, t: Dict[str, str]) -> str:
    d, h, m = hl.uptime_parts(sec)
    return f"{d} {t['d']} {h} {t['h']}" if d else (f"{h} {t['h']} {m} {t['m']}" if h else f"{m} {t['m']}")


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def cpu_now(sleep: float = 0.4) -> float:
    a = hl.parse_cpu_stat(_read("/proc/stat"))
    time.sleep(sleep)
    return round(hl.cpu_percent(a, hl.parse_cpu_stat(_read("/proc/stat"))))


def _old_run(j: Dict) -> Dict:
    """Задания, сделанные до того, как окно стало записывать last_run: время берём из текста «дд.мм.гггг чч:мм» последней облачной копии."""
    try:
        return {"t": int(time.mktime(time.strptime(str(j.get("last_cloud", "")), "%d.%m.%Y %H:%M"))), "errors": 0}
    except (ValueError, OverflowError):
        return {}


def backup_summary(path: str = J.PATH) -> Dict[str, object]:
    jobs = J.load(path)
    if not jobs:
        return {"state": "none"}
    runs = [(j.get("last_run") or _old_run(j)) for j in jobs]
    runs = [r for r in runs if r.get("t")]
    if not runs:
        return {"state": "never", "jobs": len(jobs)}
    last = max(runs, key=lambda r: r["t"])
    return {"state": "warn" if last.get("errors") else "ok", "t": int(last["t"]), "jobs": len(jobs)}


def build(cfg: Dict[str, object], *, drives_groups: Optional[List[dict]] = None, cpu: Optional[float] = None,
          mem: Optional[Dict[str, int]] = None, uptime: int = 0, temp: Optional[float] = None, bats: Optional[list] = None,
          backup: Optional[Dict[str, object]] = None, human=None, ops: Optional[Dict[str, object]] = None) -> Dict[str, object]:
    """Чистая сборка ответа из уже собранных данных (так её удобно проверять тестами)."""
    lang = str(cfg.get("lang") or "en")
    human = human or (lambda n: _size(n, lang))
    t = T.get(lang, T["en"])
    show = cfg.get("show") or {}
    out: Dict[str, object] = {"ok": True, "ts": int(time.time()), "t": t, "interval": cfg["interval"], "sections": {}}
    level = "ok"

    def worse(a: str, b: str) -> str:
        order = {"ok": 0, "warn": 1, "bad": 2}
        return b if order.get(b, 0) > order.get(a, 0) else a

    if show.get("disks", True) and drives_groups is not None:
        gl = []
        for g in drives_groups:
            why = [t.get("why_" + w, w) for w in g.get("why", [])]
            vols = []
            for v in g["volumes"]:
                lv = DH.volume_level(v["pct"])
                level = worse(level, lv)
                vols.append({"mount": v["mount"], "label": v.get("label", ""), "fs": v["fs"], "pct": v["pct"], "level": lv,
                             "total": human(v["total"]), "free": t["free"].format(free=human(v["free"])),
                             "used": t["used"].format(pct=v["pct"])})
            h = g["health"]
            level = worse(level, h if h in ("warn", "bad") else "ok")
            gl.append({"name": g["name"] or t["other"], "kind": g["kind"], "size": human(g["size"]) if g["size"] else "",
                       "health": h, "health_text": t["h_" + h], "why": why,
                       "temp": g.get("temp"), "hours": t["hours"].format(h=g["hours"]) if g.get("hours") else "",
                       "volumes": vols})
        out["sections"]["disks"] = gl
    sysd: Dict[str, object] = {}
    if show.get("cpu", True) and cpu is not None:
        sysd["cpu"] = cpu
    if show.get("ram", True) and mem:
        sysd["ram"] = round(hl.mem_used_pct(mem))
        sysd["ram_text"] = f"{human(mem.get('MemTotal', 0) - mem.get('MemAvailable', 0))} / {human(mem.get('MemTotal', 0))}"
    if show.get("temp", True) and temp is not None:
        sysd["temp"] = temp
    if show.get("battery", True) and bats:
        b = bats[0]
        sysd["battery"] = {"pct": b["pct"], "charging": b.get("status") == "Charging"}
    if uptime:
        sysd["uptime"] = _uptime_text(uptime, t)
    out["sections"]["system"] = sysd
    if show.get("backup", True) and backup is not None:
        b = dict(backup)
        if b.get("t"):
            b["when"] = time.strftime("%d.%m %H:%M", time.localtime(b["t"]))
            b["text"] = t["b_" + ("warn" if b["state"] == "warn" else "ok")].format(when=b["when"])
            level = worse(level, "warn" if b["state"] == "warn" else "ok")
        else:
            b["text"] = t["b_never" if b["state"] == "never" else "b_none"]
        out["sections"]["backup"] = b
    mode = cfg.get("panel", "none")
    parts = []
    if ops and ops.get("items"):                      # идущие сейчас операции программы: видны всегда, даже при скрытых разделах
        rows = []
        for i in ops["items"]:
            bits = []
            if i["state"] == "queued":
                bits.append(t["ops_wait"])
            else:
                if i["pct"] >= 0:
                    bits.append(f"{i['pct']}%")
                if i["left"] > 0:
                    bits.append(t["ops_files"].format(n=i["left"]))
                if i["eta"] >= 0:
                    bits.append(t["ops_left"].format(t=_eta_text(i["eta"], t)))
            rows.append({"title": i["title"], "state": i["state"], "pct": max(0, i["pct"]), "text": " · ".join(bits)})
        out["sections"]["ops"] = {"title": t["ops"], "count": t["ops_of"].format(i=ops.get("index", 1), n=ops.get("total", len(rows))),
                                  "items": rows}
        pct = opsstate.overall_pct(ops)
        parts.append("⏳ " + (f"{pct}%" if pct >= 0 else t["ops"]))
    if mode in ("cpu", "cpuram") and cpu is not None:
        parts.append(f"{t['p_cpu']} {cpu:.0f}%")
    if mode in ("ram", "cpuram") and mem:
        parts.append(f"{t['p_ram']} {hl.mem_used_pct(mem):.0f}%")
    if mode == "disk" and drives_groups:
        root = next((v for g in drives_groups for v in g["volumes"] if v["mount"] == "/"), None)
        if root:
            parts.append(f"{t['p_disk']} {root['pct']}%")
    out["panel"] = {"text": "  ".join(parts), "level": level}
    return out


def _watch(groups: List[dict], cfg: Dict[str, object]) -> None:
    """Уведомление о перегреве или ухудшении состояния диска; сбой здесь не должен ломать виджет."""
    try:
        from core import health_watch as HW
        lang = str(cfg.get("lang") or "en")
        t = T.get(lang, T["en"])
        HW.check(groups, {k[4:]: v for k, v in t.items() if k.startswith("why_")}, lang)
    except Exception:           # noqa: BLE001
        pass


def status(cfg: Optional[Dict[str, object]] = None) -> Dict[str, object]:
    cfg = cfg or load_config()
    show = cfg["show"]
    groups = cpu = mem = temp = bats = backup = None
    try:
        if show.get("disks", True):
            objs = DH.managed_objects()
            drv = DH.drives(objs)
            groups = DH.group(drv, DH.volumes(_read("/proc/mounts")), DH.labels(objs))
            DH.refresh(DH.refresh_due(drv, _state()), STATE)
            if cfg.get("notify", True):
                _watch(groups, cfg)
    except Exception:           # noqa: BLE001
        groups = None
    try:
        cpu = cpu_now() if show.get("cpu", True) or cfg["panel"] in ("cpu", "cpuram") else None
        mem = hl.parse_meminfo(_read("/proc/meminfo"))
        temp = sysinfo.cpu_temp() if show.get("temp", True) else None
        bats = sysinfo.batteries() if show.get("battery", True) else None
    except Exception:           # noqa: BLE001
        pass
    try:
        backup = backup_summary() if show.get("backup", True) else None
    except Exception:           # noqa: BLE001
        backup = None
    return build(cfg, drives_groups=groups, cpu=cpu, mem=mem, uptime=hl.parse_uptime(_read("/proc/uptime")),
                 temp=temp, bats=bats, backup=backup, ops=opsstate.read())


def _state() -> Dict[str, float]:
    try:
        with open(STATE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def main(argv: List[str]) -> int:
    if len(argv) > 1 and argv[1] == "status":
        cfg = load_config()
        if not cfg["lang"]:
            from core import lang as L
            cfg["lang"] = L.detect(T)
        try:
            print(json.dumps(status(cfg), ensure_ascii=False))
        except Exception as e:      # noqa: BLE001
            print(json.dumps({"ok": False, "error": str(e), "t": T.get(cfg["lang"], T["en"])}, ensure_ascii=False))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
