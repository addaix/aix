import time
import warnings

import pytest

import aix.prompts as prompts
from aix.prompts import prompt_func


@pytest.fixture(autouse=True)
def echo_chat(monkeypatch):
    monkeypatch.delenv("AIX_PROMPT_EXTRA_FIELDS", raising=False)
    monkeypatch.setattr(prompts, "chat", lambda prompt, **kw: prompt)


def test_fence_hint_only_when_the_extra_keyword_is_written_in_a_fence():
    f = prompt_func('Do {task}\n```json\n{"k": 1}\n```', extra_fields="raise")
    with pytest.raises(TypeError) as error:
        f(tsk="x")
    assert "fence" not in str(error.value)


def test_fence_hint_names_the_fenced_placeholder():
    f = prompt_func("Do {task}.\n```json\n{output_schema}\n```", extra_fields="raise")
    with pytest.raises(TypeError, match=r"output_schema.*inside a ``` fence"):
        f(task="x", output_schema="{...}")


def test_typo_suggests_the_close_field():
    f = prompt_func("Do {task}", extra_fields="raise")
    with pytest.raises(TypeError, match="task"):  # passes today only because fields are listed
        f(tsk="x")
    with pytest.raises(TypeError, match=r"did you mean 'task'"):
        f(tsk="x")


def test_escaped_brace_hint_is_covered():
    f = prompt_func("{{lit}} {a}", extra_fields="raise")
    with pytest.raises(TypeError, match=r"\{\{like this\}\}"):
        f(a=1, lit=2)


def test_warning_points_at_the_caller():
    f = prompt_func("Do {task}", extra_fields="warn")
    with pytest.warns(UserWarning) as record:
        f(task="x", other=1)
    assert record[0].filename == __file__


def test_extra_fields_is_exposed():
    assert prompt_func("{a}", extra_fields="warn").extra_fields == "warn"


def test_extra_keyword_check_is_linear_in_the_number_of_fields():
    n = 5000
    kw = {f"f{i}": i for i in range(n)}
    template = " ".join(f"{{f{i}}}" for i in range(n))
    strict, lax = prompt_func(template, extra_fields="raise"), prompt_func(template)
    t0 = time.perf_counter(); lax(**kw); t_lax = time.perf_counter() - t0
    t0 = time.perf_counter(); strict(**kw); t_strict = time.perf_counter() - t0
    assert t_strict < 20 * t_lax + 0.01


def test_warning_has_its_own_category():
    f = prompt_func("Do {task}", extra_fields="warn")
    with pytest.warns(prompts.ExtraFieldsWarning):
        f(task="x", other=1)


def test_default_mode_can_be_set_once_for_the_process(monkeypatch):
    monkeypatch.setenv("AIX_PROMPT_EXTRA_FIELDS", "raise")
    f = prompt_func("Do {task}")
    with pytest.raises(TypeError):
        f(task="x", other=1)


# ------------------------------------------- ignore mode warns about literal placeholders (#106)


def test_ignore_warns_once_for_a_keyword_written_in_a_fence():
    f = prompt_func("Do {task}.\n```json\n{output_schema}\n```")
    with pytest.warns(prompts.ExtraFieldsWarning, match=r"output_schema.*fence") as record:
        assert f(task="x", output_schema="{...}").startswith("Do x.")
    assert record[0].filename == __file__
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # the second call says nothing
        f(task="y", output_schema="{...}")


def test_ignore_warns_for_a_double_brace_keyword():
    f = prompt_func("{{lit}} {a}")
    with pytest.warns(prompts.ExtraFieldsWarning, match=r"lit.*\{\{like this\}\}"):
        f(a=1, lit=2)


def test_ignore_is_silent_for_a_plain_extra_keyword():
    f = prompt_func("Do {task}.\n```json\n{output_schema}\n```")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        f(task="x", shared_kwarg=1)
        f(task="x")  # and for a call that does not pass the literal name


def test_a_name_that_is_also_a_field_is_not_a_literal_extra():
    f = prompt_func("{a}\n```\n{a}\n```")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        f(a=1)


def test_each_literal_keyword_warns_once_and_an_error_filter_raises_every_time():
    f = prompt_func("{{p}} {{q}} {a}")
    with pytest.warns(prompts.ExtraFieldsWarning, match="'p'"):
        f(a=1, p=1)
    with pytest.warns(prompts.ExtraFieldsWarning, match="'q'"):  # another keyword: again
        f(a=1, p=1, q=1)
    g = prompt_func("{{p}} {a}")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        for _ in range(2):
            with pytest.raises(prompts.ExtraFieldsWarning):
                g(a=1, p=1)


def test_a_json_sample_in_a_fence_is_not_a_set_of_placeholders():
    f = prompt_func('Do {task}\n```\n{"name": "x", "k": {"inner": 1}} and {value}\n```')
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        f(task="x", name="n", inner=1)  # quoted JSON keys are not placeholders
    with pytest.warns(prompts.ExtraFieldsWarning, match="value"):
        f(task="x", value=1)


def test_warn_mode_does_not_warn_twice_for_a_literal_keyword():
    f = prompt_func("{{lit}} {a}", extra_fields="warn")
    with pytest.warns(prompts.ExtraFieldsWarning) as record:
        f(a=1, lit=2)
    assert len(record) == 1
