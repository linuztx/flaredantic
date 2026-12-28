"""
The changelog is complete, and becomes the version and the description of a release
"""
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
SCRIPT = Path("scripts", "release.py")
REPOSITORY = "https://github.com/linuztx/flaredantic"

CHANGELOG = f"""\
# Changelog

About this file.

## [Unreleased]

### Added

- **A feature.** See [its page](docs/feature.md) and [the web](https://example.com).

## [1.0.0] - 2026-01-31

The first one.

[Unreleased]: {REPOSITORY}/compare/v1.0.0...HEAD
[1.0.0]: {REPOSITORY}/releases/tag/v1.0.0
"""


def release(*arguments, root=ROOT):
    return subprocess.run(
        [sys.executable, str(root / SCRIPT), *arguments],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
    )


@pytest.fixture
def project(tmp_path):
    """
    A project of its own, as the script changes files
    """
    (tmp_path / "scripts").mkdir()
    (tmp_path / "flaredantic").mkdir()
    (tmp_path / SCRIPT).write_bytes((ROOT / SCRIPT).read_bytes())
    (tmp_path / "flaredantic" / "__version__.py").write_text('__version__ = "1.0.0"\n', encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
    return tmp_path


def test_changelog():
    result = release("check")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("version", ["0.1.5", "v0.1.5"])
def test_notes(version):
    notes = release("notes", version).stdout
    assert notes.startswith("### Added") and "Microsoft Dev Tunnels" in notes
    assert "## [" not in notes and "Serveo**, a second provider" not in notes
    assert notes.endswith(f"\n\n**Full changelog**: {REPOSITORY}/compare/v0.1.4...v0.1.5\n")


def test_release(project):
    # The description of the next release can be read before
    assert f"[its page]({REPOSITORY}/blob/HEAD/docs/feature.md)" in release("notes", root=project).stdout

    result = release("prepare", "1.1.0", root=project)
    assert result.returncode == 0, result.stderr
    assert "git push origin HEAD v1.1.0" in result.stdout
    assert (project / "flaredantic" / "__version__.py").read_text(encoding="utf-8") == '__version__ = "1.1.0"\n'

    changelog = (project / "CHANGELOG.md").read_bytes().decode()
    day = re.search(r"\[1\.1\.0\] - (\d{4}-\d\d-\d\d)\n", changelog).group(1)
    assert changelog == CHANGELOG.replace(
        "## [Unreleased]\n", f"## [Unreleased]\n\n## [1.1.0] - {day}\n"
    ).replace(
        "/v1.0.0...HEAD\n", f"/v1.1.0...HEAD\n[1.1.0]: {REPOSITORY}/compare/v1.0.0...v1.1.0\n"
    )

    assert release("check", "v1.1.0", root=project).returncode == 0
    notes = release("notes", "v1.1.0", root=project).stdout
    assert release("notes", root=project).stdout == notes
    assert notes == (
        f"### Added\n\n- **A feature.** See [its page]({REPOSITORY}/blob/v1.1.0/docs/feature.md)"
        " and [the web](https://example.com).\n\n"
        f"**Full changelog**: {REPOSITORY}/compare/v1.0.0...v1.1.0\n"
    )


@pytest.mark.parametrize("version, problem", [
    ("1.0.0", "not newer"),
    ("0.9.9", "not newer"),
    ("v1.1.0", "not a version"),
    ("1.1", "not a version"),
])
def test_version_is_refused(project, version, problem):
    result = release("prepare", version, root=project)
    assert result.returncode == 1 and problem in result.stderr
    assert (project / "CHANGELOG.md").read_text(encoding="utf-8") == CHANGELOG


def test_nothing_to_release(project):
    assert release("prepare", "1.1.0", root=project).returncode == 0
    result = release("prepare", "1.2.0", root=project)
    assert result.returncode == 1 and "no changes under [Unreleased]" in result.stderr


@pytest.mark.parametrize("old, new, tag, problem", [
    ("", "", "v1.1.0", "doesn't fit the version, which is 1.0.0"),
    ("", "", "v1.0.0", "still are changes under [Unreleased]"),
    ("## [1.0.0]", "## [0.9.0]", "v1.0.0", "no section [1.0.0]"),
    ("## [Unreleased]", "## [Next]", None, "no section [Unreleased]"),
    (" - 2026-01-31", "", None, "[1.0.0] has no date"),
    ("The first one.", "", None, "[1.0.0] is empty"),
    ("[1.0.0]: ", "[1]: ", None, "[1.0.0] has no link"),
])
def test_check(project, old, new, tag, problem):
    (project / "CHANGELOG.md").write_text(CHANGELOG.replace(old, new) if old else CHANGELOG, encoding="utf-8")
    result = release("check", *([tag] if tag else []), root=project)
    assert result.returncode == 1 and problem in result.stderr


def test_links_on_pypi():
    readme = release("readme", "v1.2.3").stdout
    original = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"]({REPOSITORY}/blob/v1.2.3/docs/examples/Cloudflare.md)" in readme
    assert f'href="{REPOSITORY}/blob/v1.2.3/LICENSE"' in readme
    raw = "https://raw.githubusercontent.com/linuztx/flaredantic/v1.2.3/"
    assert f'src="{raw}docs/res/tunnel.svg"' in readme
    assert "](#quick-start)" in readme  # Works there as it is
    # Nothing else has changed
    assert readme.replace(f"{REPOSITORY}/blob/v1.2.3/", "").replace(raw, "") == original


def test_notes_of_an_unknown_version():
    result = release("notes", "0.0.1")
    assert result.returncode == 1 and "nothing about 0.0.1" in result.stderr
