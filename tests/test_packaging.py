"""What is published to PyPI: the package page and the packages
(.agents/notes/proposed/2026-11-27-homebrew-and-pypi.md)."""

from __future__ import annotations

import re
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


def test_the_readme_links_work_on_the_package_page():
    """PyPI shows the README as the project's page, away from the repository: a relative
    link or picture there leads nowhere."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    targets = (re.findall(r"\]\(([^)\s]+)", readme)  # [text](target)
               + re.findall(r"^\s*\[[^\]]+\]:\s*(\S+)", readme, re.MULTILINE)  # [ref]: x
               + re.findall(r'(?:src|srcset|href)="([^"]+)"', readme))
    assert targets
    assert [t for t in targets if not t.startswith(("https://", "#"))] == []


@pytest.mark.skipif(shutil.which("uv") is None, reason="builds with uv")
def test_the_packages_hold_kaden_and_build_from_each_other(tmp_path: Path):
    """The source package holds Kaden alone (not the checkout's notes, evals, tests or a
    Briefcase build's environments, which make uv refuse to build it), and the wheel,
    built from it, holds every file of Kaden's in git."""
    subprocess.run(["uv", "build", "-q", "-o", str(tmp_path)], cwd=ROOT, check=True,
                   capture_output=True)
    [sdist] = tmp_path.glob("*.tar.gz")
    [wheel] = tmp_path.glob("*.whl")
    with tarfile.open(sdist) as archive:
        tops = {Path(name).parts[1] for name in archive.getnames()
                if len(Path(name).parts) > 1}
    assert tops <= {"src", "README.md", "LICENSE", "CHANGELOG", "pyproject.toml",
                    "PKG-INFO", ".gitignore"}
    tracked = subprocess.run(["git", "ls-files", "src/kaden"], cwd=ROOT, check=True,
                             capture_output=True, text=True).stdout.split()
    with zipfile.ZipFile(wheel) as archive:
        held = set(archive.namelist())
    assert {name.removeprefix("src/") for name in tracked} - held == set()


def test_a_release_tag_publishes_to_pypi_with_no_token():
    """PyPI's trusted publishing: the job proves it is this repository's release workflow
    (id-token), so no token is stored. Only from a tag, after the GitHub release; run by
    hand, the packages are built and tried, not published."""
    import yaml

    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text())
    job = workflow["jobs"]["pypi"]
    assert job["permissions"]["id-token"] == "write"
    assert "release" in job["needs"] and "package" in job["needs"]
    assert "needs.release.result == 'success'" in job["if"]  # not after a failed release
    assert "!cancelled()" in job["if"]  # a cancelled run stops it
    [publish] = [s for s in job["steps"] if "uv publish" in s.get("run", "")]
    assert publish["if"] == "github.ref_type == 'tag'"
    assert "--trusted-publishing always" in publish["run"]
    assert "token" not in str(job).lower().replace("id-token", "")
