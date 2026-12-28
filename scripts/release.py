"""
Turns the changelog into releases. CHANGELOG.md is the only place where a version is described.

    python scripts/release.py notes            Show the description of the next release
    python scripts/release.py prepare 0.2.0    Set the version, and give it what is under Unreleased

When the tag is pushed, .github/workflows/publish.yml releases the version on PyPI and GitHub.
"""
import argparse
import re
import sys
from datetime import date
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional

ROOT = Path(__file__).resolve().parents[1]
CHANGELOG = ROOT / "CHANGELOG.md"
VERSION_FILE = ROOT / "flaredantic" / "__version__.py"
REPOSITORY = "https://github.com/linuztx/flaredantic"
UNRELEASED = "Unreleased"

HEADING = re.compile(r"^## \[(.+?)\](?: - (.+))?$", re.MULTILINE)
LINK = re.compile(r"^\[(.+?)\]: (\S+)$", re.MULTILINE)


class Section(NamedTuple):
    """
    What the changelog has about a version
    """
    date: Optional[str]
    text: str
    link: Optional[str]


def read_changelog() -> Dict[str, Section]:
    """
    Get the sections of the changelog, by version
    """
    changelog = CHANGELOG.read_text(encoding="utf-8")
    links = dict(LINK.findall(changelog))
    parts = HEADING.split(LINK.sub("", changelog))[1:]
    return {
        version: Section(day, text.strip(), links.get(version))
        for version, day, text in zip(parts[::3], parts[1::3], parts[2::3])
    }


def read_version() -> str:
    """
    Get the version of the package
    """
    match = re.search(r'"(.+)"', VERSION_FILE.read_text(encoding="utf-8"))
    if not match:
        raise SystemExit(f"There is no version in {VERSION_FILE}")
    return match.group(1)


def notes(version: str) -> str:
    """
    Get the description of a release: its section of the changelog, and a link to its commits
    """
    section = read_changelog().get(version)
    if not section or not section.text:
        raise SystemExit(f"CHANGELOG.md has nothing about {version}")
    text = complete_links(section.text, "HEAD" if version == UNRELEASED else f"v{version}")
    return f"{text}\n\n**Full changelog**: {section.link}"


def complete_links(text: str, ref: str) -> str:
    """
    Give links to files in the repository their full address, for pages that are not in it
    """
    raw = REPOSITORY.replace("github.com", "raw.githubusercontent.com")
    text = re.sub(r'(src=")(?!https?://)', rf"\1{raw}/{ref}/", text)
    return re.sub(r'(\]\(|href=")(?!https?://|#)', rf"\1{REPOSITORY}/blob/{ref}/", text)


def check(tag: Optional[str] = None) -> List[str]:
    """
    Get what is wrong with the changelog, and with a tag that is about to be released
    """
    sections = read_changelog()
    problems = []
    if UNRELEASED not in sections:
        problems.append(f"CHANGELOG.md has no section [{UNRELEASED}]")
    for version, section in sections.items():
        if not section.link:
            problems.append(f"[{version}] has no link at the end of CHANGELOG.md")
        if version != UNRELEASED and not re.fullmatch(r"\d{4}-\d\d-\d\d", section.date or ""):
            problems.append(f"[{version}] has no date like 2026-01-31")
        if version != UNRELEASED and not section.text:
            problems.append(f"[{version}] is empty")
    if tag:
        version = read_version()
        if tag != f"v{version}":
            problems.append(f"The tag {tag} doesn't fit the version, which is {version}")
        if version not in sections:
            problems.append(f"CHANGELOG.md has no section [{version}]")
        if UNRELEASED in sections and sections[UNRELEASED].text:
            problems.append(f"There still are changes under [{UNRELEASED}]")
    return problems


def prepare(version: str) -> None:
    """
    Set the version of the package, and make a section for it of what is under Unreleased
    """
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit(f"{version} is not a version like 0.2.0")
    current = read_version()
    if [int(part) for part in version.split(".")] <= [int(part) for part in re.findall(r"\d+", current)]:
        raise SystemExit(f"{version} is not newer than the current version, {current}")
    unreleased = read_changelog().get(UNRELEASED)
    if not unreleased or not unreleased.text or not unreleased.link:
        raise SystemExit(f"CHANGELOG.md has no changes under [{UNRELEASED}], or no link for it")

    link = f"[{UNRELEASED}]: {unreleased.link}"
    new_links = (
        f"[{UNRELEASED}]: {REPOSITORY}/compare/v{version}...HEAD\n"
        f"[{version}]: {unreleased.link.replace('...HEAD', f'...v{version}')}"
    )
    heading = f"## [{UNRELEASED}]\n"
    changelog = CHANGELOG.read_text(encoding="utf-8")
    changelog = changelog.replace(heading, f"{heading}\n## [{version}] - {date.today()}\n", 1)
    write(CHANGELOG, changelog.replace(link, new_links, 1))
    write(VERSION_FILE, f'__version__ = "{version}"\n')


def write(path: Path, text: str) -> None:
    """
    Write a file with the line endings that the repository has, also on Windows
    """
    with path.open("w", encoding="utf-8", newline="\n") as file:
        file.write(text)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)
    command = commands.add_parser("notes", help="print the description of a release")
    command.add_argument("version", nargs="?", help="default: the next one, or else the latest")
    command = commands.add_parser("prepare", help="set the version, here and in the changelog")
    command.add_argument("version", help="like 0.2.0")
    command = commands.add_parser("check", help="check the changelog, and a tag before its release")
    command.add_argument("tag", nargs="?", help="like v0.2.0")
    command = commands.add_parser("readme", help="print the README with links that work on PyPI")
    command.add_argument("ref", help="the tag or branch to link to")
    args = parser.parse_args()

    # Windows may use an encoding that doesn't have all characters
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    if args.command == "notes":
        unreleased = read_changelog().get(UNRELEASED)
        latest = UNRELEASED if unreleased and unreleased.text else read_version()
        print(notes(args.version.lstrip("v") if args.version else latest))
    elif args.command == "readme":
        print(complete_links((ROOT / "README.md").read_text(encoding="utf-8"), args.ref), end="")
    elif args.command == "prepare":
        prepare(args.version)
        print(
            f"Prepared version {args.version}. Check its section in CHANGELOG.md, then release it:\n\n"
            f'  git commit -m "Release v{args.version}" CHANGELOG.md flaredantic/__version__.py\n'
            f"  git tag v{args.version}\n"
            f"  git push origin HEAD v{args.version}"
        )
    else:
        problems = check(args.tag)
        if problems:
            raise SystemExit("\n".join(problems))
        print("The changelog is fine" + (f", and {args.tag} can be released" if args.tag else ""))


if __name__ == "__main__":
    main()
