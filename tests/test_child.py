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
