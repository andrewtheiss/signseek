"""Build a local judge download from Git's index, without publishing anything."""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
INTERNAL_DOCS = {"docs/SUBMISSION_DRAFT.md", "docs/DEMO_SCRIPT.md", "docs/DEMO_VIDEO_PLAN.md"}
PRIVATE_PATH = re.compile(
    r"(^|/)(\.env(?:\..*)?|\.venv|\.aws|\.ssh|\.netrc|\.npmrc|\.pypirc|\.git|"
    r"id_(?:rsa|ecdsa|ed25519)|(?:credentials?|secrets?)(?:\..*)?|api_telemetry\.jsonl)(/|$)"
    r"|^data/(uploads|clips)/|\.(?:pem|key|p12|pfx|jks|lock|zip)$", re.I
)
SECRET = re.compile(
    rb"s8k_(?:sk|pk|admin|cs|ak)_[A-Za-z0-9_-]{8,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    rb"|(?:gh[pousr]_|github_pat_|sk-(?:proj-)?)[A-Za-z0-9_-]{18,}|AKIA[A-Z0-9]{16}"
    rb"|bearer\s+[A-Za-z0-9_.-]{18,}"
    rb"|(?:api[_-]?key|password|secret|token)['\"]?\s*[:=]\s*"
    rb"(?:['\"][A-Za-z0-9_+/.-]{12,}|[A-Za-z0-9_+/-]{12,}(?=\s|$))", re.I
)


def scan(name: str, content: bytes) -> None:
    # The REST tests exercise a literal dummy header. Exempt just that fixture.
    if name == "tests/test_iris_client.py":
        content = re.sub(rb"s8k_sk_" rb"test_secret_123\b", b"", content)
    if SECRET.search(content):
        raise ValueError(f"Possible credential in {name}. Review before packaging.")


def package(root: Path = ROOT) -> Path:
    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", *args], cwd=root)

    entries = []
    for line in git("ls-files", "--stage", "-z").split(b"\0"):
        if not line:
            continue
        meta, raw = line.split(b"\t", 1)
        mode, oid, stage = meta.decode().split()
        name = raw.decode("utf-8")
        if (mode not in {"100644", "100755"} or stage != "0" or PRIVATE_PATH.search(name)
                or "\\" in name or ":" in name or name.startswith("/") or ".." in PurePosixPath(name).parts):
            raise ValueError(f"Unsafe or private tracked path: {name}")
        if name not in INTERNAL_DOCS:
            entries.append((name, oid, mode))
    required = {"run.sh", "run.bat", "scripts/launch.py", "requirements.txt", "signseek/app.py",
                "data/library.json", "data/iris_cache.json", "sample_media/LICENSES.md"}
    missing = required.difference(name for name, _, _ in entries)
    if missing:
        raise ValueError("Missing from Git index: " + ", ".join(sorted(missing)))

    dest = root / "dist" / "SignSeek.zip"
    dest.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        candidate = Path(tmp) / dest.name
        with ZipFile(candidate, "w") as archive:
            for name, oid, mode in entries:
                content = git("cat-file", "blob", oid)
                if name == "run.bat":
                    content = content.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                scan(name, content)
                info = ZipInfo("SignSeek/" + name)
                info.create_system = 3
                info.external_attr = (0o100755 if name == "run.sh" else int(mode, 8)) << 16
                archive.writestr(info, content, compress_type=ZIP_DEFLATED)
        candidate.replace(dest)
    return dest


if __name__ == "__main__":
    try:
        print(f"Local archive passed the pattern scan: {package()}")
    except (ValueError, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc)) from exc
