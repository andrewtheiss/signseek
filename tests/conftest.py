"""Keep tests offline and isolated from the bundled library."""
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    data = tmp_path / "test-data"
    data.mkdir()
    shutil.copy2(ROOT / "data" / "library.json", data / "library.json")
    monkeypatch.delenv("SIGN_SPEAK_API_KEY", raising=False)
    monkeypatch.setenv("SIGNSEEK_DATA_DIR", str(data))
    return data
