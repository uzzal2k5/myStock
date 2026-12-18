"""The console is plain JavaScript with no build step: at least make sure it parses."""

import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[2] / "app" / "static"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")
def test_console_javascript_parses():
    result = subprocess.run(["node", "--check", str(STATIC / "myeye.js")], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_console_html_references_existing_assets():
    html = (STATIC / "index.html").read_text()
    for asset in ("myeye.js", "myeye.css", "favicon.svg"):
        assert f"/static/{asset}" in html and (STATIC / asset).exists()
