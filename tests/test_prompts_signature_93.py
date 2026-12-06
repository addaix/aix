"""prompt_func keeps escaped braces and builds for keyword-named fields (addaix/aix#93)."""

import aix.prompts as prompts
from aix.prompts import prompt_func


def test_escaped_braces_survive_formatting(monkeypatch):
    monkeypatch.setattr(prompts, "chat", lambda prompt, **kw: prompt)
    f = prompt_func("Write {name}. Use {{braces}} here.")
    assert f(name="x") == "Write x. Use {braces} here."


def test_a_keyword_named_field_builds_and_is_callable(monkeypatch):
    import inspect

    monkeypatch.setattr(prompts, "chat", lambda prompt, **kw: prompt)
    f = prompt_func("Describe the {class} of {x}")
    assert f(**{"class": "mammal", "x": "cats"}) == "Describe the mammal of cats"
    assert "class" not in inspect.signature(f).parameters  # plain (**kwargs)


def test_identifier_fields_still_get_a_signature():
    import inspect

    f = prompt_func("Greet {name} in {language:English}")
    assert list(inspect.signature(f).parameters) == ["name", "language"]


def test_extra_fields_ignore_is_the_default_and_the_historical_behaviour(monkeypatch):
    import pytest

    monkeypatch.setattr(prompts, "chat", lambda prompt, **kw: prompt)
    f = prompt_func("Do {task}.\n```json\n{output_schema}\n```")
    with pytest.warns(UserWarning, match="output_schema"):  # dropped, but not in silence (#106)
        assert f(task="x", output_schema="{...}") == "Do x.\n```json\n{output_schema}\n```"


def test_extra_fields_raise_names_the_unknown_keyword_and_the_fence_hint(monkeypatch):
    import pytest

    monkeypatch.setattr(prompts, "chat", lambda prompt, **kw: prompt)
    f = prompt_func("Do {task}.\n```json\n{output_schema}\n```", extra_fields="raise")
    with pytest.raises(TypeError, match=r"output_schema.*fields: \['task'\].*fence"):
        f(task="x", output_schema="{...}")
    assert f(task="x") == "Do x.\n```json\n{output_schema}\n```"


def test_extra_fields_raise_has_no_fence_hint_for_a_plain_typo_and_knows_own_names(monkeypatch):
    import pytest

    monkeypatch.setattr(prompts, "chat", lambda prompt, **kw: prompt)
    f = prompt_func("{text} by {model}", extra_fields="raise")
    assert f(text="a", model="b") == "a by b"  # a field named like a prompt_func keyword is a field
    with pytest.raises(TypeError) as error:
        f(txt="a", text="a", model="b")
    assert "fence" not in str(error.value)


def test_extra_fields_warn_still_answers(monkeypatch):
    import pytest

    monkeypatch.setattr(prompts, "chat", lambda prompt, **kw: prompt)
    f = prompt_func("Do {task}", extra_fields="warn")
    with pytest.warns(UserWarning, match="other"):
        assert f(task="x", other=1) == "Do x"


def test_extra_fields_must_be_a_known_mode():
    import pytest

    with pytest.raises(ValueError, match="extra_fields"):
        prompt_func("Do {task}", extra_fields="explode")
