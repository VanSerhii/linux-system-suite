import json
import os

from core import reset as R


def test_reset_removes_only_own_dirs_and_timers(tmp_path):
    cfg = tmp_path / "config" / "linux-system-suite"
    cfg.mkdir(parents=True)
    (cfg / "backup_keys").mkdir()
    (cfg / "backup_keys" / "k").write_text("x")
    jobs = cfg / "backup_jobs.json"
    jobs.write_text(json.dumps([{"id": "j1", "name": "a"}, {"id": "j2", "name": "b"}]))
    other = tmp_path / "config" / "other-app"
    other.mkdir()
    (other / "keep.txt").write_text("1")
    backups = tmp_path / "MyBackups"
    backups.mkdir()
    (backups / "copy.tar").write_text("data")
    removed = []
    p = R.reset(str(jobs), [str(cfg)], removed.append)
    assert p == [] and not cfg.exists()
    assert removed == ["j1", "j2"]
    assert (other / "keep.txt").exists() and (backups / "copy.tar").exists()


def test_reset_refuses_foreign_path(tmp_path):
    d = tmp_path / "Documents"
    d.mkdir()
    (d / "a.txt").write_text("1")
    p = R.reset(str(tmp_path / "none.json"), [str(d)], lambda j: None)
    assert p and (d / "a.txt").exists()


def test_fresh_start_without_data(tmp_path, monkeypatch):
    """После сброса программа стартует с настройками по умолчанию: чтение несуществующих файлов не падает."""
    from core import backup_jobs as J
    assert J.load(str(tmp_path / "nope" / "backup_jobs.json")) == []
    assert not os.path.exists(tmp_path / "nope")
