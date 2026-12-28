"""
The commands and the code in the docs fit this version, and the skill is a valid one
"""
import json
import re
import shlex
from pathlib import Path
from urllib.parse import unquote

import pytest

from flaredantic import cli
from flaredantic.background import BackgroundTunnel
from flaredantic.providers import PROVIDERS, get_provider

ROOT = Path(__file__).parents[1]
README = ROOT / "README.md"
SKILL = ROOT / "skills" / "flaredantic" / "SKILL.md"
CHANGELOG = ROOT / "CHANGELOG.md"
DOCS = [README, SKILL, *sorted((ROOT / "docs").rglob("*.md"))]

all_docs = pytest.mark.parametrize("path", DOCS, ids=lambda path: path.name)


def code_blocks(path, language):
    text = path.read_text(encoding="utf-8")
    return re.findall(rf"^ *```{language}\n(.*?)^ *```", text, re.DOTALL | re.MULTILINE)


def commands(path):
    """
    Find the flare commands in code blocks and in the text, with a value for PORT and TARGET
    """
    text = path.read_text(encoding="utf-8")
    code = [line.strip() for block in code_blocks(path, "bash") for line in block.splitlines()]
    code += re.findall(r"`([^`\n]+)`", text)
    for line in code:
        # Leave out variables set for the command, and url=$(...) around it
        match = re.match(r"(?:\w+=(?:\$\()?\S* ?)*?(flare( .*?)?)\)?$", line)
        if match:
            command = re.sub(r"\bPORT\b|\bTARGET\b(\.\.\.)?", "8080", match.group(1))
            yield shlex.split(command, comments=True)[1:]


def slugs(path):
    """
    Get the anchors GitHub gives to the headings
    """
    headings = re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.MULTILINE)
    return [re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-") for heading in headings]


def test_commands_are_found():
    assert ["start", "8080", "--ttl", "1h"] in commands(README)  # url=$(...)
    assert ["start", "8080", "--provider", "tailscale"] in commands(ROOT / "docs" / "examples" / "Tailscale.md")  # KEY=...
    assert ["stop", "8080"] in commands(SKILL) and ["stop", "--all"] in commands(SKILL)
    assert len(list(commands(README))) > 15


@all_docs
def test_commands(path):
    for arguments in commands(path):
        if arguments == ["start"]:
            continue  # Only mentioned
        try:
            args = cli._create_parser().parse_args(arguments)
        except SystemExit:
            assert {"--help", "--version"} & set(arguments)
            continue
        if args.command == "start":
            provider = get_provider(args.provider, args.protocol)
            options = cli._parse_options(args.option, provider, args.parser)
            if args.protocol:
                options["protocol"] = args.protocol
            provider.check_config(dict(options, port=args.port))


@all_docs
def test_python_code(path):
    for code in code_blocks(path, "python"):
        compile(code, path.name, "exec")


@pytest.mark.parametrize("path", [*DOCS, CHANGELOG], ids=lambda path: path.name)
def test_links(path):
    for target, anchor in re.findall(r"\]\((?!https?:)([^)#\s]*)(?:#([^)\s]+))?\)", path.read_text(encoding="utf-8")):
        linked = (path.parent / target) if target else path
        assert linked.exists(), target
        assert not anchor or anchor in slugs(linked), f"{target}#{anchor}"


@pytest.mark.parametrize("path", [README, SKILL], ids=lambda path: path.name)
def test_json(path):
    shown, = map(json.loads, code_blocks(path, "json"))
    real = dict(cli._to_dict(BackgroundTunnel("a", "cloudflare", "http", 8080)), reused=False)
    assert list(shown) == list(real)


def test_login():
    readme = README.read_text(encoding="utf-8")
    link = "https://login.tailscale.com/a/1a2b3c4d5e6f"
    assert f"\n{cli._describe_action({'title': 'Login required', 'url': link})}\n{cli.NEXT_STEP}:\n" in readme


def test_providers_and_their_options():
    readme, skill = README.read_text(encoding="utf-8"), SKILL.read_text(encoding="utf-8")
    for tunnel in PROVIDERS.values():
        # Both have to say whether its URL is persistent, and when it times out
        row = rf"\| `{tunnel.name}` \| {', '.join(tunnel.protocols)} \|.* ((?:Yes|No|With)\b[^|]*) \| ((?:None|\d+ minutes)\b[^|]*) \|"
        limits = re.search(row, skill)
        assert limits, tunnel.name
        assert re.search(row, readme).groups() == limits.groups()
        assert f"`{tunnel.__name__}`, `{tunnel.config_class.__name__}`" in readme
        for option in cli._own_options(tunnel):
            assert re.search(rf"^\| {option}\b", readme, re.MULTILINE), option


def test_python_versions():
    readme = README.read_text(encoding="utf-8")
    badge = re.search(r"/badge/Python-(.+?)-\w+\?", readme)
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    versions = re.findall(r'"Programming Language :: Python :: (3\.\d+)"', project)
    assert unquote(badge.group(1)).split(" | ") == versions
    assert f'alt="Python {versions[0]} to {versions[-1]}"' in readme
    assert f'requires-python = ">={versions[0]}"' in project
    # All of them are tested
    workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    assert set(re.findall(r'"(3\.\d+)"', workflow)) == set(versions)


def test_example_page():
    page = (ROOT / "examples" / "index.html").read_text(encoding="utf-8")
    offered = re.findall(r'<option value="([^"]+)"', page)
    assert "cloudflare" in offered and set(offered) <= set(PROVIDERS)


def test_skill():
    # The limits are those of https://agentskills.io/specification
    _, header, body = SKILL.read_text(encoding="utf-8").split("---\n", 2)
    fields = dict(line.split(": ", 1) for line in header.splitlines())
    assert set(fields) == {"name", "description", "license", "compatibility"}
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", fields["name"]) and len(fields["name"]) <= 64
    assert fields["name"] == SKILL.parent.name
    assert 0 < len(fields["description"]) <= 1024 and "<" not in fields["description"]
    assert len(fields["compatibility"]) <= 500
    assert not any(": " in value or " #" in value for value in fields.values()), "would need quotes in YAML"
    assert len(body.splitlines()) < 500
