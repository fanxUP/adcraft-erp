import hashlib
import io
import os
import subprocess
import tarfile
from pathlib import Path

import pytest

import app.api.backup as backup


BACKUP_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "backup.sh"


def _write_archive(path, member_name=None, member_type=tarfile.REGTYPE):
    member_name = member_name or f"{path.name.removesuffix('.tar.gz')}.sql"
    payload = b"-- test backup\n"
    with tarfile.open(path, mode="w:gz") as archive:
        member = tarfile.TarInfo(member_name)
        member.size = len(payload)
        member.type = member_type
        archive.addfile(member, io.BytesIO(payload) if member.isfile() else None)


def test_safe_backup_path_rejects_traversal_and_symlinks(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path)
    valid = tmp_path / "backup_20260901_030709.tar.gz"
    valid.write_bytes(b"archive")

    assert backup._safe_backup_path(valid.name) == valid
    assert backup._safe_backup_path("../backup_20260901_030709.tar.gz") is None
    assert backup._safe_backup_path("backup_20260230_030709.tar.gz") is None

    link = tmp_path / "backup_20260901_030710.tar.gz"
    link.symlink_to(valid)
    assert backup._safe_backup_path(link.name) is None


def test_validate_backup_archive_accepts_only_one_expected_sql(tmp_path):
    valid = tmp_path / "backup_20260901_030709.tar.gz"
    _write_archive(valid)
    assert backup._validate_backup_archive(valid) is None

    invalid = tmp_path / "backup_20260901_030710.tar.gz"
    _write_archive(invalid, "../outside.sql")
    assert backup._validate_backup_archive(invalid) is not None


@pytest.fixture
def backup_project(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    pg_dump = tmp_path / "pg_dump"
    pg_dump.write_text(
        '#!/bin/sh\nwhile [ "$#" -gt 0 ]; do\n'
        '  if [ "$1" = -f ]; then printf "SELECT 1;\\n" > "$2"; exit $?; fi\n'
        '  shift\ndone\nexit 1\n'
    )
    pg_dump.chmod(0o700)
    env = {"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "PROJECT_DIR": str(project)}
    return project, env


@pytest.mark.parametrize("mode", ["native-default", "native-env-file", "manual-override", "docker"])
def test_backup_archives_the_runtime_attachments(backup_project, mode):
    project, env = backup_project
    uploads = project / "uploads"
    if mode != "docker":
        (project / "backend" / "app").mkdir(parents=True)
        uploads.mkdir()
        (uploads / "old.txt").write_bytes(b"stale file outside the application root")
        uploads = project / "backend" / "uploads"
    if mode == "native-env-file":
        upload_config = project / "runtime.env"
        upload_config.write_text("LOCAL_UPLOAD_DIR=custom-uploads\n")
        env["ADCRAFT_ENV_FILE"] = str(upload_config)
        uploads = project / "backend" / "custom-uploads"
    if mode == "manual-override":
        (project / ".env").write_text("LOCAL_UPLOAD_DIR=../uploads\n")
        uploads = project / "active-files"
        env["LOCAL_UPLOAD_DIR"] = str(uploads)
    uploads.mkdir()
    (uploads / "current.txt").write_bytes(b"current attachment")

    result = subprocess.run(["bash", str(BACKUP_SCRIPT)], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    backup_dir = project / "backups"
    database, = backup_dir.glob("backup_*.tar.gz")
    attachments, = backup_dir.glob("uploads_*.tar.gz")
    assert backup._validate_backup_archive(database) is None
    with tarfile.open(attachments, "r:gz") as archive:
        assert set(archive.getnames()) == {"uploads/current.txt", "manifest.json"}
        assert archive.extractfile("uploads/current.txt").read() == b"current attachment"
    for path in (database, attachments):
        expected = f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
        assert path.with_name(path.name + ".sha256").read_text() == expected


def test_backup_does_not_publish_sql_if_attachments_fail(backup_project):
    project, env = backup_project
    uploads = project / "uploads"
    uploads.mkdir()
    (uploads / "broken-link").symlink_to(uploads / "missing.txt")

    result = subprocess.run(["bash", str(BACKUP_SCRIPT)], env=env, capture_output=True, text=True)

    assert result.returncode != 0
    assert not list((project / "backups").iterdir())
