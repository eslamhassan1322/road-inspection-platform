"""The app must import under both launch layouts.

Streamlit Cloud runs the entry script with its own folder on sys.path; a local run
from the repository root puts the repository root there instead. An absolute
``from app.config import ...`` inside the package works in the second case only, which
is how the deployed app broke while every local check passed.
"""

import subprocess
import sys

from app.config import REPO_ROOT


def test_the_package_imports_when_only_the_app_directory_is_on_the_path(tmp_path):
    """Simulates the deployed layout: app/ on sys.path, repository root not."""
    code = (
        "import sys; import versions; "
        "print(versions.APP_VERSION); "
        "print(versions.model_version()); "
        "print(versions.checkpoint_id(None))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(tmp_path),                       # not the repository root
        env={"PYTHONPATH": str(REPO_ROOT / "app"), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "unversioned" in result.stdout


def test_the_package_imports_the_normal_way_too():
    from app import versions

    assert versions.APP_VERSION
    assert versions.model_version()
