"""Run the Node tests for the signed-search frontend (real-time client contract and UI flows).

They use mocks only: no browser, no camera, no network, no Sign-Speak credit.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
JS_TESTS = sorted((ROOT / "tests" / "js").glob("*.test.cjs"))


def _node_major() -> int:
    node = shutil.which("node")
    if not node:
        return 0
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
        return int(out.lstrip("v").split(".")[0])
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def test_js_test_files_exist():
    names = {p.name for p in JS_TESTS}
    assert {"realtime_client.test.cjs", "signed_search_ui.test.cjs"} <= names


@pytest.mark.skipif(_node_major() < 18, reason="Requires Node.js 18+")
@pytest.mark.parametrize("test_file", JS_TESTS, ids=lambda p: p.name)
def test_frontend_js(test_file: Path):
    proc = subprocess.run(
        ["node", "--test", str(test_file)],
        capture_output=True, text=True, timeout=120, cwd=ROOT,
    )
    assert proc.returncode == 0, proc.stdout[-6000:] + proc.stderr[-2000:]
    assert "# fail 0" in proc.stdout and "# cancelled 0" in proc.stdout, proc.stdout[-3000:]


def test_frontend_scripts_never_log_or_store_the_client_secret():
    for name in ("realtime_client.js", "signed_search.js"):
        text = (ROOT / "static" / name).read_text(encoding="utf-8")
        assert "console." not in text, name
        assert "localStorage" not in text and "sessionStorage" not in text, name
