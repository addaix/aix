"""Tests for aix.tools: run_with_tools, tool_schema and python_tool."""

import os
from types import SimpleNamespace as NS

import pytest

import aix
from aix.chat import Completion, Usage
from aix.tools import python_tool, run_with_tools, tool_schema


def _reply(message, usage=None):
    return Completion.from_response({"choices": [{"message": message}], "usage": usage})


def _call(name, arguments, id_="c1"):
    return {"id": id_, "type": "function", "function": {"name": name, "arguments": arguments}}


def _script(*messages):
    """A fake complete_func that plays the given assistant messages in order."""
    seen = []

    def fake(messages_so_far, **kwargs):
        seen.append(kwargs)
        return _reply(messages[len(seen) - 1], {"prompt_tokens": 10, "completion_tokens": 2})

    fake.seen = seen
    return fake


def add(a: int, b: int):
    """Add two integers."""
    return a + b


def test_exported():
    assert aix.run_with_tools is run_with_tools and aix.python_tool is python_tool


def test_schema_types_and_required():
    def f(text: str, n: int = 1, ratio: float = 0.5, flag: bool = False, items: list = None, other=None):
        """Do f."""

    params = tool_schema(f)["function"]["parameters"]
    assert params["required"] == ["text"]
    assert [params["properties"][k]["type"] for k in params["properties"]] == [
        "string", "integer", "number", "boolean", "array", "string"
    ]


def test_loop_runs_calls_and_sums_usage():
    fake = _script(
        {"role": "assistant", "content": None, "tool_calls": [_call("add", '{"a": 2, "b": 3}')]},
        {"role": "assistant", "content": "5"},
    )
    run = run_with_tools("2+3?", [add], complete_func=fake, max_tokens=50)
    assert (run.text, run.stop, run.turns) == ("5", "answer", 2)
    assert run.calls[0].arguments == {"a": 2, "b": 3} and run.calls[0].result == "5"
    assert run.usage == Usage(20, 4, 24)
    assert fake.seen[0]["max_tokens"] == 50 and fake.seen[0]["tools"][0]["function"]["name"] == "add"
    roles = [m["role"] for m in run.messages]
    assert roles == ["user", "assistant", "tool", "assistant"]
    assert run.messages[2]["tool_call_id"] == "c1"


def test_object_shaped_messages():
    tc = NS(id="x", function=NS(name="add", arguments='{"a": 1, "b": 1}'))
    msgs = [NS(role="assistant", content=None, tool_calls=[tc]), NS(role="assistant", content="2", tool_calls=None)]
    it = iter(msgs)

    def fake(messages, **kw):
        return Completion.from_response(NS(choices=[NS(message=next(it), finish_reason="stop")], usage=None, model="m"))

    run = run_with_tools("1+1?", {"add": add}, complete_func=fake)
    assert run.text == "2" and run.model == "m" and run.calls[0].result == "2"


@pytest.mark.parametrize(
    "call, expected",
    [
        (_call("nope", "{}"), "no tool named 'nope'"),
        (_call("add", "{not json"), "not valid JSON"),
        (_call("add", '{"a": 1}'), "TypeError"),
    ],
)
def test_errors_go_back_to_the_model(call, expected):
    fake = _script({"role": "assistant", "content": None, "tool_calls": [call]}, {"role": "assistant", "content": "ok"})
    run = run_with_tools("x", [add], complete_func=fake)
    assert expected in run.calls[0].result and run.stop == "answer"


def test_max_turns_and_keep_going():
    asking = {"role": "assistant", "content": "", "tool_calls": [_call("add", '{"a": 1, "b": 2}')]}
    run = run_with_tools("x", [add], complete_func=_script(asking, asking, asking), max_turns=2)
    assert (run.stop, run.turns, len(run.calls)) == ("max_turns", 2, 2)
    run = run_with_tools("x", [add], complete_func=_script(asking, asking), keep_going=lambda r: r.turns < 1)
    assert (run.stop, run.turns) == ("stopped", 1)


def test_long_results_are_cut():
    def big():
        """Big."""
        return "y" * 100

    fake = _script({"role": "assistant", "content": None, "tool_calls": [_call("big", "{}")]}, {"role": "assistant", "content": "k"})
    run = run_with_tools("x", [big], complete_func=fake, max_result_chars=10)
    assert run.calls[0].result.startswith("y" * 10 + "\n... (90 more")


def test_python_tool_runs_in_its_folder_without_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("SOME_API_KEY", "secret")
    run_python = python_tool(cwd=tmp_path, timeout=30)
    out = run_python("import os; open('f.txt','w').write('hi'); print(os.environ.get('SOME_API_KEY'))")
    assert out == "None\n" and (tmp_path / "f.txt").read_text() == "hi"


def test_python_tool_errors_and_timeout():
    run_python = python_tool(timeout=1)
    assert "(exit code 1)" in run_python("raise SystemExit(1)")
    assert "longer than 1 seconds" in run_python("import time; time.sleep(5)")
