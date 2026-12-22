
from core import sysinfo as S
from app.translations import TEXTS


def make(tmp_path, **vals):
    d = tmp_path / "sys/class/power_supply/BAT0"
    d.mkdir(parents=True)
    for k, v in vals.items():
        (d / k).write_text(str(v))
    ac = tmp_path / "sys/class/power_supply/AC"
    ac.mkdir(parents=True)
    (ac / "type").write_text("Mains")
    (ac / "online").write_text("1")
    return str(tmp_path)


FULL = dict(capacity=80, status="Charging", energy_now=40_000_000, energy_full=50_000_000, energy_full_design=53_000_000,
            voltage_now=12_450_000, voltage_min_design=11_400_000, voltage_max_design=12_600_000, current_now=1_460_000,
            power_now=18_200_000, temp=312, cycle_count=210, technology="Li-ion", manufacturer="SMP", model_name="L19M3PF7",
            capacity_level="Normal", charge_control_end_threshold=80)


def test_details_read_everything(tmp_path):
    root = make(tmp_path, **FULL)
    b = S.battery_details(root)[0]
    assert b["volt"] == 12.45 and b["watt"] == 18.2 and b["amp"] == 1.46 and b["temp"] == 31.2
    assert b["now"] == 40.0 and b["full"] == 50.0 and b["design"] == 53.0 and b["cap_unit"] == "wh"
    assert b["limit"] == 80 and b["tech"] == "Li-ion" and b["eta"] == int(10 / 18.2 * 3600)
    assert S.ac_online(root) is True


def test_missing_values_are_skipped(tmp_path):
    root = make(tmp_path, capacity=55, status="Discharging")
    b = S.battery_details(root)[0]
    assert "volt" not in b and "watt" not in b and "eta" not in b


def test_rows_render_in_every_language(tmp_path):
    root = make(tmp_path, **FULL)
    info = S.collect(root) if hasattr(S, "collect") else {"battery": S.batteries(root), "battery_x": S.battery_details(root),
                                                           "ac": S.ac_online(root)}
    info["battery"], info["battery_x"], info["ac"] = S.batteries(root), S.battery_details(root), S.ac_online(root)
    for lang, tx in TEXTS.items():
        rows = S.battery_rows(info, lambda k, **kw: (tx.get(k) or k).format(**kw) if kw else (tx.get(k) or k))
        labels = [k for k, _ in rows]
        assert len(rows) >= 10 and all(not k.startswith(("sx_", "si_")) for k in labels), lang
        text = " ".join(v for _, v in rows)
        assert "12.45" in text and "18.2" in text and "{" not in text, lang
