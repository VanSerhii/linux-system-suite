import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from app import queueops as q  # noqa: E402
from app.opqueue import OpQueue, stamp_plus  # noqa: E402
from core.disk_logic import GIB, MIB, PlanError  # noqa: E402
from core.disk_model import Disk, Part  # noqa: E402


def mk(num, start_mib, size_mib, fs="ext4", label="", mounts=None):
    return Part(path=f"/dev/sdx{num}", name=f"sdx{num}", num=num, start_b=start_mib * MIB,
                size_b=size_mib * MIB, fstype=fs, label=label, mounts=mounts or [])


def base(pt="gpt", parts=None):
    return [Disk(path="/dev/sdx", name="sdx", model="T", size_b=4 * GIB, pttype=pt,
                 parts=parts if parts is not None else [mk(1, 1, 1024, label="DATA")])]


def first_free(disk):
    from app import diskops
    return diskops.free_segments([disk])[0][1]


def test_base_is_untouched_and_virtual_changes():
    qu = OpQueue(base())
    d0 = qu.base[0]
    qu.add(q.op_shrink(d0, d0.parts[0], 0.5, 0.05))
    assert qu.base[0].parts[0].size_b == 1024 * MIB                    # реальная модель не менялась
    v = qu.virtual()[0].parts[0]
    assert v.size_b == 512 * MIB and v.pending == "shrink"


def test_shrink_then_create_in_freed_space_then_format_and_label():
    qu = OpQueue(base())
    d0 = qu.base[0]
    qu.add(q.op_shrink(d0, d0.parts[0], 0.5, 0.05))
    vd = qu.virtual()[0]
    seg = first_free(vd)
    assert seg.start_b == (1 + 512) * MIB                              # сразу за сжатым разделом
    qu.add(q.op_create(vd, seg, 1.0, "ext4", "NEW"))
    vd = qu.virtual()[0]
    new = vd.parts[1]
    assert (new.path, new.num, new.fstype, new.label, new.pending) == ("/dev/sdx2", 2, "ext4", "NEW", "create")
    assert new.start_b == 513 * MIB and new.size_b == 1024 * MIB
    qu.add(q.op_label(vd, new, "RENAMED"))
    assert qu.virtual()[0].parts[1].label == "RENAMED"
    assert [o.kind for o in qu.ops] == ["shrink", "create", "label"]


def test_undo_and_clear():
    qu = OpQueue(base())
    d0 = qu.base[0]
    qu.add(q.op_shrink(d0, d0.parts[0], 0.5, 0.05))
    qu.add(q.op_create(qu.virtual()[0], first_free(qu.virtual()[0]), 0.5, "none", ""))
    assert len(qu) == 2 and len(qu.virtual()[0].parts) == 2
    qu.undo()
    assert len(qu) == 1 and len(qu.virtual()[0].parts) == 1
    qu.clear()
    assert len(qu) == 0 and qu.virtual()[0].parts[0].size_b == 1024 * MIB


def test_failed_add_leaves_queue_unchanged():
    qu = OpQueue(base())
    d0 = qu.base[0]
    qu.add(q.op_delete(d0, d0.parts[0]))
    with pytest.raises(PlanError):                                     # раздела в модели уже нет
        qu.add(q.op_label(d0, d0.parts[0], "X"))
    assert len(qu) == 1 and qu.virtual()[0].parts == []


def test_pending_partition_blocks_shrink_and_grow():
    qu = OpQueue(base())
    d0 = qu.base[0]
    qu.add(q.op_shrink(d0, d0.parts[0], 0.5, 0.05))
    vd = qu.virtual()[0]
    with pytest.raises(PlanError):
        q.op_shrink(vd, vd.parts[0], 0.3, 0.05)
    with pytest.raises(PlanError):
        q.op_grow(vd, vd.parts[0], 0.9)


def test_delete_frees_space_and_numbers_are_reused_like_parted():
    qu = OpQueue(base(parts=[mk(1, 1, 500), mk(2, 501, 500), mk(3, 1001, 500)]))
    d0 = qu.base[0]
    qu.add(q.op_delete(d0, d0.parts[1]))
    vd = qu.virtual()[0]
    assert [p.num for p in vd.parts] == [1, 3]
    seg = [s for s in vd.segments() if s.kind == "free"][0]
    assert seg.start_b == 501 * MIB and seg.size_b == 500 * MIB
    qu.add(q.op_create(vd, seg, 0.3, "none", ""))
    assert [p.num for p in qu.virtual()[0].parts] == [1, 2, 3]       # свободный номер 2 занят снова


def test_hide_toggles_gpt_flag():
    qu = OpQueue(base())
    d0 = qu.base[0]
    qu.add(q.op_hide(d0, d0.parts[0], True))
    assert qu.virtual()[0].parts[0].hidden is True
    qu.add(q.op_hide(qu.virtual()[0], qu.virtual()[0].parts[0], False))
    assert qu.virtual()[0].parts[0].hidden is False


def test_protected_partitions_refused():
    qu = OpQueue(base(parts=[mk(1, 1, 500, mounts=["/"])]))
    d0 = qu.base[0]
    for fn in (lambda: q.op_delete(d0, d0.parts[0]), lambda: q.op_format(d0, d0.parts[0], "ext4", "x"),
               lambda: q.op_wipe(d0, d0.parts[0])):
        with pytest.raises(PlanError):
            fn()


def test_scripts_snapshot_first_distinct_stamps_and_order():
    qu = OpQueue(base())
    d0 = qu.base[0]
    qu.add(q.op_shrink(d0, d0.parts[0], 0.5, 0.05))
    qu.add(q.op_create(qu.virtual()[0], first_free(qu.virtual()[0]), 0.5, "ext4", "N"))
    qu.add(q.op_delete(qu.virtual()[0], qu.virtual()[0].parts[1]))
    out = qu.scripts("/bk", "20261214_120000", "1000:1000")
    assert out[0][0] is None and "sfdisk -d /dev/sdx" in out[0][1] and "_queue.sfdisk" in out[0][1]
    assert [o.kind if o else None for o, _ in out] == [None, "shrink", "create", "delete"]
    assert "20261214_120002" in out[2][1] and "20261214_120003" in out[3][1]   # у create и delete разные метки
    assert "resizepart 1" in out[1][1] and "mkpart" in out[2][1] and "rm 2" in out[3][1]
    with pytest.raises(PlanError):
        OpQueue(base()).scripts("/bk", "20261214_120000")


def test_stamp_plus():
    assert stamp_plus("20261214_235959", 2) == "20261215_000001"


def test_activate_and_wipe_effects(monkeypatch):
    qu = OpQueue(base(pt="dos", parts=[mk(1, 1, 500), mk(2, 501, 500)]))
    d0 = qu.base[0]
    import app.diskops as dop
    monkeypatch.setattr(dop, "_which", lambda t: True)
    qu.add(q.op_activate(d0, d0.parts[1]))
    qu.add(q.op_wipe(d0, d0.parts[0]))
    v = qu.virtual()[0]
    assert v.parts[1].pending == "active" and v.parts[0].fstype == "" and v.parts[0].pending == "wipe"


def test_merge_prediction_absorbs_next_partition(monkeypatch):
    from app import diskops
    monkeypatch.setattr(diskops, "_which", lambda t: "/bin/" + t)
    qu = OpQueue(base(parts=[mk(1, 1, 500), mk(2, 502, 300)]))
    d0 = qu.base[0]
    qu.add(q.op_merge(d0, d0.parts[0]))
    v = qu.virtual()[0]
    assert [p.num for p in v.parts] == [1]
    assert v.parts[0].end_b == 802 * MIB - 1 and v.parts[0].pending == "merge"
    d1 = qu.virtual()[0]
    with pytest.raises(PlanError):                                  # объединённый раздел ещё не на диске
        q.op_shrink(d1, d1.parts[0], 0.3, 0.05)


def test_clone_into_queued_partition_then_delete_source_is_a_move(monkeypatch):
    from app import diskops
    monkeypatch.setattr(diskops, "_which", lambda t: "/bin/" + t)
    qu = OpQueue(base(parts=[mk(1, 1, 500, label="DATA")]))
    d0 = qu.base[0]
    seg = first_free(d0)
    qu.add(q.op_create(d0, seg, 500 / 1024, "none", ""))
    v = qu.virtual()[0]
    new = next(p for p in v.parts if p.pending == "create")
    src = next(p for p in v.parts if p.num == 1)
    assert new.size_b >= src.size_b
    qu.add(q.op_clone(v, src, v, new, False))
    v = qu.virtual()[0]
    src = next(p for p in v.parts if p.num == 1)
    qu.add(q.op_delete(v, src))
    final = qu.virtual()[0]
    assert [p.num for p in final.parts] == [2]
    assert final.parts[0].fstype == "ext4" and final.parts[0].label == "DATA"
    kinds = [o.kind for o in qu.ops]
    assert kinds == ["create", "clone", "delete"]
    scripts = qu.scripts("/tmp/bk", "20260101_000000")
    clone_cmd = scripts[2][1]
    assert "dd if=/dev/sdx1 of=/dev/sdx2" in clone_cmd


def test_clone_source_pending_is_refused(monkeypatch):
    from app import diskops
    monkeypatch.setattr(diskops, "_which", lambda t: "/bin/" + t)
    qu = OpQueue(base(parts=[mk(1, 1, 500), mk(2, 502, 600)]))
    d0 = qu.base[0]
    qu.add(q.op_label(d0, d0.parts[0], "NEW"))
    v = qu.virtual()[0]
    with pytest.raises(PlanError):
        q.op_clone(v, v.parts[0], v, v.parts[1], False)


def test_convert_changes_table_type_in_model(monkeypatch):
    from app import diskops
    monkeypatch.setattr(diskops, "_which", lambda t: "/bin/" + t)
    qu = OpQueue(base())
    qu.add(q.op_convert(qu.base[0]))
    assert qu.virtual()[0].pttype == "dos" and qu.base[0].pttype == "gpt"
    assert qu.ops[0].detail == "→ MBR"
