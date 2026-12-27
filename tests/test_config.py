import typing
from dataclasses import MISSING, fields
from pathlib import Path

import pytest

from flaredantic import (
    BoreConfig, ConfigError, FlareConfig, MicrosoftConfig, PinggyConfig, ServeoConfig, TailscaleConfig
)
from flaredantic.base.config import flaredantic_home
from flaredantic.providers import PROVIDERS


@pytest.mark.parametrize("port", [0, 65536, -1, "http", None, ""])
def test_invalid_port(port):
    with pytest.raises(ConfigError, match="^Invalid port: ") as error:
        FlareConfig(port=port)
    assert isinstance(error.value, ValueError)
    assert error.value.code == "invalid_config"


def test_home(home, monkeypatch):
    assert flaredantic_home() == home
    assert FlareConfig(port=1).bin_dir == home
    assert ServeoConfig(port=1).ssh_dir == home / "ssh"
    monkeypatch.delenv("FLAREDANTIC_HOME")
    assert flaredantic_home() == Path.home() / ".flaredantic"
    monkeypatch.setenv("FLAREDANTIC_HOME", "~/tunnels")
    assert flaredantic_home() == Path.home() / "tunnels"


def test_paths(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert FlareConfig(port=1, bin_dir="programs").bin_dir == tmp_path / "programs"
    config = ServeoConfig(port=1, ssh_dir=Path("~/keys"))
    assert config.ssh_dir == Path.home() / "keys"
    assert config.known_host_file == Path.home() / "keys" / "known_hosts"
    assert ServeoConfig(port=1, known_host_file="hosts").known_host_file == tmp_path / "hosts"


def test_serveo_tcp():
    assert ServeoConfig(port=1).tcp is False
    assert ServeoConfig(port=1, tcp=True).protocol == "tcp"
    assert ServeoConfig(port=1, protocol="tcp").tcp is True


def test_options_as_text():
    config = MicrosoftConfig.from_options({
        "port": "8080", "timeout": "60", "verbose": "yes", "device_login": "False", "tunnel_id": "42", "bin_dir": "/x"
    })
    assert (config.port, config.timeout, config.verbose, config.device_login) == (8080, 60, True, False)
    assert config.tunnel_id == "42"
    assert BoreConfig.from_options({"port": 1, "remote_port": "4000", "secret": "1"}).secret == "1"


@pytest.mark.parametrize("options, message", [
    ({"nope": 1, "port": 1}, r"^Unknown option: nope \(available: port, bin_dir, timeout, verbose, tunnel_id, "),
    ({"port": 1, "device_login": "maybe"}, r"^Invalid device_login: 'maybe' \(must be true or false\)$"),
    ({"port": 1, "timeout": "long"}, r"^Invalid timeout: 'long' \(must be a number\)$"),
    ({"port": "x"}, "^Invalid port: 'x'"),
])
def test_wrong_options(options, message):
    with pytest.raises(ConfigError, match=message):
        MicrosoftConfig.from_options(options)


def test_secrets_are_not_shown():
    for config in (
        TailscaleConfig(port=1, auth_key="hunter2"), PinggyConfig(port=1, token="hunter2"),
        BoreConfig(port=1, secret="hunter2")
    ):
        assert "hunter2" not in repr(config)


@pytest.mark.parametrize("name", PROVIDERS)
def test_every_option_can_be_text(name):
    # from_options() and flare start -o know these types
    config_class = PROVIDERS[name].config_class
    types = typing.get_type_hints(config_class)
    for field in fields(config_class):
        assert types[field.name] in (int, bool, str, Path, typing.Optional[str], typing.Optional[Path])
        assert field.name == "port" or field.default is not MISSING or field.default_factory is not MISSING
