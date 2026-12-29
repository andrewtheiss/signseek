"""Run the Node tests for the signed-search frontend (real-time client contract and UI flows).

They use mocks only: no browser, no camera, no network, no Sign-Speak credit.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
JS_TESTS = sorted((ROOT / "tests" / "js").glob("*.test.cjs"))


def _node_version() -> tuple[int, int]:
    node = shutil.which("node")
    if not node:
        return (0, 0)
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
        major, minor = out.lstrip("v").split(".")[:2]
        return (int(major), int(minor))
    except (OSError, ValueError, subprocess.SubprocessError):
        return (0, 0)


def _tap_count(output: str, name: str) -> int | None:
    """The `# name N` summary line of TAP output, or None if it is missing."""
    found = re.findall(rf"^# {name} (\d+)\s*$", output, flags=re.MULTILINE)
    return int(found[-1]) if found else None


def test_js_test_files_exist():
    names = {p.name for p in JS_TESTS}
    assert {"realtime_client.test.cjs", "signed_search_ui.test.cjs"} <= names


# --test-reporter arrived in Node 18.15. The default reporter changed from TAP to "spec" in
# Node 20 (which prints "ℹ fail 0"), so TAP is asked for by name and read as UTF-8.
@pytest.mark.skipif(_node_version() < (18, 15), reason="Requires Node.js 18.15+")
@pytest.mark.parametrize("test_file", JS_TESTS, ids=lambda p: p.name)
def test_frontend_js(test_file: Path):
    proc = subprocess.run(
        ["node", "--test", "--test-reporter=tap", str(test_file)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, cwd=ROOT,
    )
    assert proc.returncode == 0, proc.stdout[-6000:] + proc.stderr[-2000:]
    assert _tap_count(proc.stdout, "fail") == 0 and _tap_count(proc.stdout, "cancelled") == 0, proc.stdout[-3000:]
    assert (_tap_count(proc.stdout, "pass") or 0) >= 20, proc.stdout[-3000:]  # the tests really ran


def test_tap_summary_is_read_from_tap_output_only():
    tap = "ok 1 - a\n1..1\n# tests 1\n# pass 1\n# fail 0\n# cancelled 0\n"
    assert _tap_count(tap, "fail") == 0 and _tap_count(tap, "pass") == 1
    assert _tap_count("# fail 2\n", "fail") == 2
    assert _tap_count("ℹ tests 1\nℹ pass 1\nℹ fail 0\n", "fail") is None  # the "spec" reporter is not TAP


def test_frontend_scripts_never_log_or_store_the_client_secret():
    for name in ("realtime_client.js", "signed_search.js"):
        text = (ROOT / "static" / name).read_text(encoding="utf-8")
        assert "console." not in text, name
        assert "localStorage" not in text and "sessionStorage" not in text, name
