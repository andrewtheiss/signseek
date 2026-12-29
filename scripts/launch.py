"""Bootstrap SignSeek locally. Subsequent launches need no package index."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    if sys.version_info < (3, 11):
        raise SystemExit("Install Python 3.11 or newer and try again.")
    os.chdir(ROOT)
    venv = ROOT / ".venv"
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    stamp = venv / ".signseek-requirements"
    digest = hashlib.sha256((ROOT / "requirements.txt").read_bytes()).hexdigest()
    if not python.is_file() or not stamp.is_file():
        # Re-running venv in place repairs an interrupted ensurepip without
        # deleting an existing environment or touching it on offline launches.
        stamp.unlink(missing_ok=True)
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    if not stamp.is_file() or stamp.read_text() != digest:
        subprocess.run([str(python), "-m", "pip", "install", "--disable-pip-version-check",
                        "-r", "requirements.txt"], check=True)
        stamp.write_text(digest)
    print("Open http://127.0.0.1:8000 in your browser. Press Ctrl+C to stop.", flush=True)
    return subprocess.call([str(python), "-m", "uvicorn", "signseek.app:app",
                            "--host", "127.0.0.1", "--port", "8000"])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
