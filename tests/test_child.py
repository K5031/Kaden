"""What a hosted child (Continuous, a sub-session) is given of its parent's configuration."""

import tomllib

from kaden.__main__ import load_runtime
from kaden.frontends.child import settings_of


def test_a_relative_prompt_file_still_reads_from_the_childs_copy(tmp_path):
    parent = tmp_path / "parent"
    parent.mkdir()
    (parent / "instructions.md").write_text("Be brief.")
    (parent / "config.toml").write_text(
        '# mine\n[runtime]\nmodel = "m"\nsystem_prompt_file = "instructions.md"\n')
    child = tmp_path / "child"
    settings_of(parent, child)
    copy = child / "config.toml"
    settings = load_runtime(copy, tomllib.loads(copy.read_text()))
    assert settings["system_prompt"] == "Be brief." and settings["model"] == "m"


def test_the_rest_of_the_config_is_copied_as_it_is(tmp_path):
    parent = tmp_path / "parent"
    parent.mkdir()
    text = '# mine\n[runtime]\nmodel = "m"\nsystem_prompt_file = "/abs/instructions.md"\n'
    (parent / "config.toml").write_text(text)
    settings_of(parent, tmp_path / "child")
    assert (tmp_path / "child" / "config.toml").read_text() == text


def test_a_child_gets_the_config_its_parent_was_started_with(tmp_path):
    """`--config elsewhere.toml`: that file, not one in the data folder."""
    parent = tmp_path / "parent"
    parent.mkdir()
    (parent / "config.toml").write_text('[runtime]\nmodel = "not-this"\n')
    elsewhere = tmp_path / "configs"
    elsewhere.mkdir()
    (elsewhere / "instructions.md").write_text("Be brief.")
    named = elsewhere / "kaden.toml"
    named.write_text('[runtime]\nmodel = "m"\nsystem_prompt_file = "instructions.md"\n')
    child = tmp_path / "child"
    settings_of(parent, child, named)
    copy = child / "config.toml"
    settings = load_runtime(copy, tomllib.loads(copy.read_text()))
    assert settings["model"] == "m" and settings["system_prompt"] == "Be brief."


def test_an_instance_knows_the_config_file_it_was_started_with(tmp_path):
    from kaden.__main__ import load_config, parse_args

    data = tmp_path / "data"
    named = tmp_path / "kaden.toml"
    named.write_text("")
    config = load_config(parse_args(["--data-dir", str(data), "--config", str(named)]))
    assert config.config_file == named
    default = load_config(parse_args(["--data-dir", str(data)]))
    assert default.config_file == data / "config.toml"


def test_the_desktop_app_hands_its_config_file_to_the_children_it_starts(tmp_path):
    from kaden.api import InstancePaths
    from kaden.frontends.desktop import factory

    named = tmp_path / "kaden.toml"
    frontend = factory({}, InstancePaths(tmp_path / "data", named))
    assert frontend.sessions is not None and frontend.sessions.config_file == named
    assert frontend.life is not None and frontend.life.config_file == named


def test_a_lifes_own_helpers_get_its_config_file(tmp_path):
    """The headless frontend hosts a life's subagents: they get the file it started with."""
    from kaden.api import InstancePaths
    from kaden.frontends.headless import factory

    named = tmp_path / "life" / "config.toml"
    frontend = factory({"subagents": True}, InstancePaths(tmp_path / "life", named))
    [sessions] = frontend.tools()
    assert sessions.config_file == named
