"""Smoke checks for the offline launcher and index-only release builder."""
from pathlib import Path
import subprocess
from zipfile import ZipFile

import pytest

from scripts import launch, package_release


def test_launcher_installs_once_and_binds_loopback(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(launch, "ROOT", tmp_path)
    monkeypatch.chdir(tmp_path)
    requirements = tmp_path / "requirements.txt"
    requirements.write_text("example")
    calls = []

    def record(cmd, **kwargs):
        calls.append(cmd)
        if cmd[2] == "venv":
            for subpath in ("bin/python", "Scripts/python.exe"):
                path = Path(cmd[3]) / subpath
                path.parent.mkdir(parents=True)
                path.touch()
        return 0

    monkeypatch.setattr(subprocess, "run", record)
    monkeypatch.setattr(subprocess, "call", record)
    assert launch.main() == 0
    assert launch.main() == 0
    assert [cmd[2] for cmd in calls] == ["venv", "pip", "uvicorn", "uvicorn"]
    assert calls[-1][-4:] == ["--host", "127.0.0.1", "--port", "8000"]
    assert "http://127.0.0.1:8000" in capsys.readouterr().out
    requirements.write_text("changed")
    launch.main()
    assert calls[-2][2] == "pip"


def test_launcher_repairs_interrupted_venv(tmp_path, monkeypatch):
    monkeypatch.setattr(launch, "ROOT", tmp_path)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "requirements.txt").write_text("example")
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd[2])
        if len(calls) == 1:
            for subpath in ("bin/python", "Scripts/python.exe"):
                path = tmp_path / ".venv" / subpath
                path.parent.mkdir(parents=True)
                path.touch()
            raise subprocess.CalledProcessError(1, cmd)
        return 0

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(subprocess, "call", run)
    with pytest.raises(subprocess.CalledProcessError):
        launch.main()
    assert launch.main() == 0
    assert calls == ["venv", "venv", "pip", "uvicorn"]


@pytest.mark.parametrize("prefix", [b"sk", b"admin", b"cs", b"pk", b"ak"])
def test_standalone_key_scan(prefix):
    with pytest.raises(ValueError, match="Possible credential"):
        package_release.scan("notes.txt", b"example s8k_" + prefix + b"_" + b"x" * 32)


def test_release_snapshot_and_failed_scan(tmp_path):
    def git(*args):
        subprocess.run(["git", *args], check=True, cwd=tmp_path)

    git("init", "-q")
    for name in ("run.sh", "run.bat", "scripts/launch.py", "requirements.txt", "signseek/app.py",
                 "data/library.json", "data/iris_cache.json", "sample_media/LICENSES.md",
                 "docs/SUBMISSION_DRAFT.md", "docs/DEMO_SCRIPT.md", "docs/DEMO_VIDEO_PLAN.md",
                 "docs/public.md"):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"tracked")
    (tmp_path / "run.bat").write_bytes(b"@echo off\nexit /b 0\r\n")
    git("add", ".")
    (tmp_path / "data/library.json").write_bytes(b"local edits")
    (tmp_path / "personal.txt").write_bytes(b"private")
    archive = package_release.package(tmp_path)
    with ZipFile(archive) as z:
        assert "SignSeek/personal.txt" not in z.namelist()
        assert [n for n in z.namelist() if n.startswith("SignSeek/docs/")] == ["SignSeek/docs/public.md"]
        assert z.read("SignSeek/run.bat") == b"@echo off\r\nexit /b 0\r\n"
        assert z.read("SignSeek/data/library.json") == b"tracked"
        assert z.getinfo("SignSeek/run.sh").external_attr >> 16 & 0o111
    before = archive.read_bytes()
    (tmp_path / "example.txt").write_bytes(b"s8k_sk_" + b"x" * 32)
    git("add", "example.txt")
    with pytest.raises(ValueError, match="Possible credential"):
        package_release.package(tmp_path)
    assert archive.read_bytes() == before
    (tmp_path / "data/uploads").mkdir()
    (tmp_path / "data/uploads/private.mp4").touch()
    git("add", "data/uploads/private.mp4")
    with pytest.raises(ValueError, match="private tracked path"):
        package_release.package(tmp_path)


@pytest.mark.parametrize("name", [".env", "local/.env.dev", "key.pem", "credentials.json", "data/api_telemetry.jsonl"])
def test_private_release_paths(name):
    assert package_release.PRIVATE_PATH.search(name)


def test_submission_field_lengths():
    path = Path(__file__).resolve().parents[1] / "docs/SUBMISSION_DRAFT.md"
    if not path.exists():
        pytest.skip("Authoring drafts are excluded from the judge archive")
    draft = path.read_text(encoding="utf-8")
    assert "AI assistance" in draft.split("\n---\n")[1]
    fields = draft.split("\n---\n")[0].split("\n## ")[1:]
    assert len(fields) == 16
    for field in fields:
        name, text = field.split("\n", 1)
        assert 0 < len(text.strip()) <= 1000, name

def test_fixture_exemptions_are_exact():
    name = "tests/test_realtime.py"
    fixture = package_release.TEST_FIXTURES[name][0]
    package_release.scan(name, b"KEY = b'" + fixture + b"'")
    with pytest.raises(ValueError, match="Possible credential"):
        package_release.scan(name, fixture + b"_more")
    with pytest.raises(ValueError, match="Possible credential"):
        package_release.scan(name, b"Bearer " + b"x" * 20 + fixture)
    with pytest.raises(ValueError, match="Possible credential"):
        package_release.scan("notes.txt", fixture)
