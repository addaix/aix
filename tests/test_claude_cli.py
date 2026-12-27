"""The claude-cli/ backend: routing, argv, refusal of unsupported params, errors."""

import json
import os
import subprocess
import sys

import pytest

import aix
from aix import claude_cli


def _reply(**over):
    data = {
        "result": "hello",
        "total_cost_usd": 0.0123,
        "usage": {"input_tokens": 3, "output_tokens": 2, "cache_read_input_tokens": 5},
        **over,
    }
    return json.dumps(data)


@pytest.fixture()
def fake_cli(monkeypatch):
    calls = []

    def run(argv, **kw):
        calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, 0, stdout=_reply(), stderr="")

    monkeypatch.setattr(claude_cli.shutil, "which", lambda _: "/usr/bin/claude")
    monkeypatch.setattr(claude_cli.subprocess, "run", run)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-must-not-leak")
    return calls


def test_chat_routes_to_the_cli(fake_cli):
    assert aix.chat("hi", model="claude-cli/haiku") == "hello"
    argv, kw = fake_cli[0]
    assert argv[:4] == ["claude", "-p", "--model", "haiku"]
    assert "--bare" not in argv and "--no-session-persistence" in argv
    assert kw["input"] == "hi"
    assert "ANTHROPIC_API_KEY" not in kw["env"]


def test_complete_returns_usage_and_cost(fake_cli):
    c = aix.complete(
        [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "hi"}],
        model="claude-cli/sonnet",
    )
    assert c.text == "hello" and c.finish_reason == "stop"
    assert c.usage.prompt_tokens == 8 and c.usage.cached_prompt_tokens == 5
    assert claude_cli.claude_cli_cost(c) == pytest.approx(0.0123)
    argv = fake_cli[0][0]
    assert argv[argv.index("--system-prompt") + 1] == "Be brief."


@pytest.mark.parametrize(
    "kw", [{"temperature": 0.2}, {"max_tokens": 5}, {"stream": True}]
)
def test_unsupported_params_are_refused(fake_cli, kw):
    with pytest.raises(ValueError, match="cannot honour"):
        aix.chat("hi", model="claude-cli/haiku", **kw)
    assert not fake_cli


def test_cli_errors_raise(fake_cli, monkeypatch):
    monkeypatch.setattr(
        claude_cli.subprocess,
        "run",
        lambda argv, **kw: subprocess.CompletedProcess(
            argv, 0, stdout=_reply(is_error=True, result="boom"), stderr=""
        ),
    )
    with pytest.raises(RuntimeError, match="boom"):
        aix.chat("hi", model="claude-cli/haiku")


def test_missing_cli_has_an_install_hint(monkeypatch):
    monkeypatch.setattr(claude_cli.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError, match="Claude Code CLI"):
        aix.chat("hi", model="claude-cli/haiku")


def test_multi_turn_becomes_a_transcript():
    system, stdin = claude_cli._split_messages(
        [
            {"role": "user", "content": "a"},
            {"role": "assistant", "content": "b"},
            {"role": "user", "content": "c"},
        ]
    )
    assert system == "" and stdin == "User: a\n\nAssistant: b\n\nUser: c"


@pytest.mark.parametrize(
    "kw", [{"top_p": 0.1}, {"stop": ["x"]}, {"tools": [{"type": "function"}]}, {"api_key": "sk-x"}]
)
def test_any_other_argument_is_refused_not_dropped(fake_cli, kw):
    """Not only the five named sampling controls (#91)."""
    with pytest.raises(ValueError, match=next(iter(kw))):
        aix.chat("hi", model="claude-cli/haiku", **kw)
    with pytest.raises(ValueError, match=next(iter(kw))):
        aix.complete("hi", model="claude-cli/haiku", **kw)
    assert not fake_cli


def test_a_non_text_content_part_is_refused(fake_cli):
    message = {
        "role": "user",
        "content": [
            {"type": "text", "text": "what is in this image?"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
        ],
    }
    with pytest.raises(ValueError, match="image_url"):
        aix.chat([message], model="claude-cli/haiku")
    assert not fake_cli


def test_the_auth_token_is_removed_and_the_cwd_is_private(fake_cli, monkeypatch):
    """ANTHROPIC_AUTH_TOKEN would bill the API too; the shared temp dir could hold a
    planted .claude/settings.json (#91)."""
    import os
    import tempfile

    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tok-must-not-leak")
    aix.chat("hi", model="claude-cli/haiku")
    _, kw = fake_cli[0]
    assert "ANTHROPIC_AUTH_TOKEN" not in kw["env"]
    assert kw["cwd"] != tempfile.gettempdir()
    assert os.path.basename(kw["cwd"]).startswith("aix-claude-cli-")
    assert not os.path.exists(kw["cwd"])  # removed after the call


@pytest.mark.parametrize("model", ["claude-cli/", "claude-cli/--debug", "claude-cli/a b"])
def test_a_flag_shaped_or_empty_model_name_is_refused(fake_cli, model):
    with pytest.raises(ValueError, match="model name"):
        aix.chat("hi", model=model)
    assert not fake_cli


# ------------------------------------------------------------------ agent runs


class FakeAgentCli:
    """A stand-in for the ``claude -p`` process of an agent run: answers each message
    written to stdin with an init event (``inits``: the tool list per message, ``None``
    for no init, ``"no-tools"`` for an init without the key), tool calls and a result."""

    def __init__(self, argv, *, replies, inits, **kw):
        import queue as _queue

        self.argv, self.kw, self.pid, self.sent = argv, kw, 4242, []
        self._lines: _queue.Queue = _queue.Queue()
        self._replies, self._inits = list(replies), list(inits)
        self.stdin, self.stdout = self, self
        self.closed = self.waited = False

    def _emit(self, event):
        self._lines.put(json.dumps(event) + "\n")

    # stdin
    def write(self, text):
        self.sent.append(json.loads(text)["message"]["content"])
        init = self._inits.pop(0) if self._inits else None
        if init == "no-tools":
            self._emit({"type": "system", "subtype": "init"})
        elif init is not None:
            self._emit({"type": "system", "subtype": "init", "tools": init})
        if not self._replies:
            return  # goes silent
        reply = self._replies.pop(0)
        for call in reply.get("calls", ()):
            content = [{"type": "tool_use", "name": call, "input": {"q": "x"}}]
            self._emit({"type": "assistant", "message": {"content": content}})
        self._emit({"type": "result", "result": reply.get("text"), "num_turns": 1 + len(reply.get("calls", ())),
                    "total_cost_usd": 0.01, "usage": {"output_tokens": 7}, "terminal_reason": "completed",
                    **reply.get("over", {})})

    def flush(self):
        pass

    def close(self):
        self.closed = True
        self._lines.put(None)

    # stdout
    def __iter__(self):
        while (line := self._lines.get()) is not None:
            yield line

    def wait(self, timeout=None):
        self.waited = True
        return 0

    def kill(self):
        self.close()


SERVER = {"notes": {"command": "python", "args": ["server.py"]}}
TOOLS = ["mcp__notes__search", "mcp__notes__save"]


def _agent(monkeypatch, *, replies, inits, **kw):
    made = []

    def popen(argv, **popen_kw):
        made.append(FakeAgentCli(argv, replies=replies, inits=inits, **popen_kw))
        return made[-1]

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-must-not-leak")
    # Not on Windows: there the function kills the process itself, as the fake's kill() does.
    monkeypatch.setattr(claude_cli.os, "killpg", lambda *a: made[-1].kill(), raising=False)
    monkeypatch.setattr(claude_cli.os, "getpgid", lambda pid: pid, raising=False)
    kw.setdefault("model", "claude-cli/haiku")
    kw.setdefault("mcp_servers", SERVER)
    return made, lambda prompt: claude_cli.claude_cli_agent(prompt, popen=popen, **kw)


def test_an_agent_run_has_only_the_named_tools_and_limits(monkeypatch):
    made, run = _agent(
        monkeypatch, inits=[TOOLS], max_turns=5, max_budget_usd=0.5, system="Be brief.",
        replies=[{"text": "done", "calls": ["mcp__notes__search", "mcp__notes__save"]}],
    )
    result = run("summarise")
    cli = made[0]
    argv = cli.argv
    assert argv[:4] == ["claude", "-p", "--model", "haiku"] and "--bare" not in argv
    assert argv[argv.index("--tools") + 1] == ""  # no built-in tool
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert argv[argv.index("--allowedTools") + 1] == "mcp__notes__*"
    assert argv[argv.index("--disallowedTools") + 1] == "mcp__claude_ai_*"
    assert argv[argv.index("--max-turns") + 1] == "5" and argv[argv.index("--max-budget-usd") + 1] == "0.5"
    assert "--strict-mcp-config" in argv and "--no-session-persistence" in argv
    assert "ANTHROPIC_API_KEY" not in cli.kw["env"]
    assert cli.kw["env"]["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert os.path.basename(cli.kw["cwd"]) == "cwd" and not os.path.exists(cli.kw["cwd"])  # private, removed
    assert cli.sent == ["summarise"]  # unchecked: no first message
    assert result.text == "done" and result.tools == tuple(TOOLS)
    assert [c["name"] for c in result.tool_calls] == ["mcp__notes__search", "mcp__notes__save"]
    assert result.num_turns == 3 and result.cost_usd == pytest.approx(0.01)
    assert result.usage == {"output_tokens": 7}


def test_an_agent_env_is_the_whole_environment_given(monkeypatch):
    monkeypatch.setenv("UNRELATED_SERVICE_TOKEN", "must-not-reach-servers")
    given = {"PATH": "/bin", "HOME": "/h", "ANTHROPIC_API_KEY": "sk-x"}
    snapshot = dict(given)
    made, run = _agent(monkeypatch, inits=[TOOLS], env=given, replies=[{"text": "ok"}])
    run("hi")
    assert made[0].kw["env"] == {"PATH": "/bin", "HOME": "/h", "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}
    assert given == snapshot  # the caller's mapping is not changed


def test_a_given_env_without_a_path_still_finds_claude(monkeypatch):
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: f"/opt/bin/{name}")
    made, run = _agent(monkeypatch, inits=[TOOLS], env={}, replies=[{"text": "ok"}])
    run("hi")
    assert made[0].argv[0] == "/opt/bin/claude"


def test_an_agent_env_defaults_to_the_callers(monkeypatch):
    monkeypatch.setenv("UNRELATED_SERVICE_TOKEN", "t")
    made, run = _agent(monkeypatch, inits=[TOOLS], replies=[{"text": "ok"}])
    run("hi")
    assert made[0].kw["env"]["UNRELATED_SERVICE_TOKEN"] == "t"


def test_a_checked_run_sends_the_prompt_only_after_the_tool_list_matches(monkeypatch):
    made, run = _agent(
        monkeypatch, inits=[TOOLS, TOOLS], expect_tools=TOOLS,
        replies=[{"text": "READY"}, {"text": "done", "calls": ["mcp__notes__save"]}],
    )
    result = run("the text of a stranger")
    assert made[0].sent == [claude_cli.HANDSHAKE_PROMPT, "the text of a stranger"]
    assert [c["name"] for c in result.tool_calls] == ["mcp__notes__save"]
    # the permission rules of a checked run are the expected tools, not a wildcard
    argv = made[0].argv
    at = argv.index("--allowedTools")
    assert argv[at + 1 : at + 3] == sorted(TOOLS)


@pytest.mark.parametrize(
    "first_init",
    [[*TOOLS, "Bash"], TOOLS[:1], None, "no-tools"],
    ids=["an extra tool", "a missing tool", "no init event", "an init without a tool list"],
)
def test_a_checked_run_never_sends_the_prompt_unless_the_list_is_reported_and_equal(monkeypatch, first_init):
    """The check fails closed: a list that differs, or no list at all, stops the run."""
    made, run = _agent(monkeypatch, inits=[first_init], expect_tools=TOOLS, replies=[{"text": "READY"}])
    with pytest.raises(claude_cli.ToolListError) as caught:
        run("the text of a stranger")
    assert caught.value.prompt_sent is False
    assert made[0].sent == [claude_cli.HANDSHAKE_PROMPT]  # the prompt was never written
    assert made[0].closed and made[0].waited  # the process was stopped and reaped


def test_a_tool_list_that_changes_after_the_prompt_stops_the_run_and_says_so(monkeypatch):
    made, run = _agent(
        monkeypatch, inits=[TOOLS, [*TOOLS, "Bash"]], expect_tools=TOOLS,
        replies=[{"text": "READY"}, {"text": "done"}],
    )
    with pytest.raises(claude_cli.ToolListError, match="had been sent") as caught:
        run("go")
    assert caught.value.prompt_sent is True and "Bash" in caught.value.tools
    assert made[0].closed


def test_an_agent_run_stopped_on_a_limit_carries_what_it_did(monkeypatch):
    stop = {"terminal_reason": "budget_exhausted", "subtype": "error_max_budget_usd", "is_error": True,
            "errors": ["Reached maximum budget ($0.5)"]}
    _, run = _agent(monkeypatch, inits=[TOOLS],
                    replies=[{"text": None, "calls": ["mcp__notes__save"], "over": stop}])
    with pytest.raises(claude_cli.AgentStopped, match="Reached maximum budget") as caught:
        run("go")
    assert caught.value.reason == "budget_exhausted"
    assert [c["name"] for c in caught.value.run.tool_calls] == ["mcp__notes__save"]
    assert caught.value.run.cost_usd == pytest.approx(0.01)


def test_an_agent_run_that_goes_silent_is_killed(monkeypatch):
    made, run = _agent(monkeypatch, inits=[TOOLS], replies=[], timeout=0.2)
    with pytest.raises(claude_cli.AgentTimeout) as caught:
        run("go")
    assert isinstance(caught.value, TimeoutError) and caught.value.reason == "timeout"
    assert made[0].closed and made[0].waited


@pytest.mark.parametrize(
    "kw, match",
    [({"model": "gpt-4o"}, "claude-cli/"), ({"model": "claude-cli/--debug"}, "model name"),
     ({"max_turns": 0}, "max_turns")],
)
def test_an_agent_run_refuses_a_bad_model_or_no_turn_limit(monkeypatch, kw, match):
    made, run = _agent(monkeypatch, inits=[TOOLS], replies=[{"text": "x"}], **kw)
    with pytest.raises(ValueError, match=match):
        run("go")
    assert not made


# --------------------------------------------------------------------------- effort


@pytest.mark.parametrize("level", claude_cli.EFFORT_LEVELS)
def test_effort_reaches_the_cli_through_chat_and_complete(fake_cli, level):
    aix.chat("hi", model="claude-cli/opus", effort=level)
    aix.complete("hi", model="claude-cli/opus", effort=level)
    assert len(fake_cli) == 2
    for argv, _ in fake_cli:
        assert argv[argv.index("--effort") + 1] == level


def test_effort_does_not_hide_another_refused_keyword(fake_cli):
    with pytest.raises(ValueError, match="temperature"):
        aix.chat("hi", model="claude-cli/haiku", effort="high", temperature=0.5)
    assert not fake_cli


def test_effort_twice_is_refused(fake_cli):
    with pytest.raises(ValueError, match="once"):
        claude_cli.claude_cli_complete(
            [{"role": "user", "content": "hi"}], model="claude-cli/haiku",
            effort="low", extra_args=["--effort", "max"],
        )
    assert not fake_cli


def test_effort_equal_to_everything_is_not_accepted(fake_cli):
    class Always(str):
        def __eq__(self, other):
            return True

        __hash__ = str.__hash__

    argv = claude_cli._effort_args(Always("low"))
    assert type(argv[1]) is str


def test_effort_follows_an_explicit_allowed_tools_list(monkeypatch):
    made, run = _agent(
        monkeypatch, inits=[TOOLS], effort="low", allowed_tools=["mcp__notes__search"],
        replies=[{"text": "ok", "calls": []}],
    )
    run("go")
    argv = made[0].argv
    i = argv.index("--allowedTools")
    assert argv[i + 1] == "mcp__notes__search" and argv[i + 2].startswith("--")
    assert argv[argv.index("--effort") + 1] == "low"


def test_no_effort_means_no_flag(fake_cli):
    aix.chat("hi", model="claude-cli/haiku")
    assert "--effort" not in fake_cli[0][0]


@pytest.mark.parametrize("bad", ["huge", "", "HIGH", 3])
def test_an_unknown_effort_fails_before_any_subprocess(fake_cli, bad):
    with pytest.raises(ValueError, match="effort must be one of"):
        aix.chat("hi", model="claude-cli/haiku", effort=bad)
    with pytest.raises(ValueError, match="effort must be one of"):
        claude_cli.claude_cli_complete(
            [{"role": "user", "content": "hi"}], model="claude-cli/haiku", effort=bad
        )
    assert not fake_cli


def test_an_agent_run_takes_effort_and_validates_it_first(monkeypatch):
    made, run = _agent(
        monkeypatch, inits=[TOOLS], effort="xhigh", replies=[{"text": "ok", "calls": []}]
    )
    run("go")
    argv = made[0].argv
    assert argv[argv.index("--effort") + 1] == "xhigh"
    made, run = _agent(monkeypatch, inits=[TOOLS], effort="bogus", replies=[])
    with pytest.raises(ValueError, match="effort must be one of"):
        run("go")
    assert not made  # no process was started


# ------------------------------------------------- options for a detached, observable run (#129)


def test_an_agent_run_passes_settings_an_appended_prompt_and_reports_progress(monkeypatch, tmp_path):
    seen = []
    made, run = _agent(
        monkeypatch, inits=[TOOLS], settings="/etc/policy.json", append_system="Cite sources.",
        cwd=str(tmp_path), on_tool_call=seen.append,
        replies=[{"text": "done", "calls": ["mcp__notes__search"], "over": {"session_id": "s-42"}}],
    )
    result = run("-starts like a flag")
    argv = made[0].argv
    assert argv[argv.index("--settings") + 1] == "/etc/policy.json"
    assert argv[argv.index("--append-system-prompt") + 1] == "Cite sources."
    assert "--system-prompt" not in argv and "-starts like a flag" not in argv
    assert made[0].sent == ["-starts like a flag"]  # on stdin, never a flag
    assert made[0].kw["cwd"] == str(tmp_path)
    assert seen == [{"name": "mcp__notes__search", "input": {"q": "x"}}]
    assert result.session_id == "s-42"


def test_a_progress_callback_that_raises_stops_the_run(monkeypatch):
    def boom(call):
        raise RuntimeError("stop here")

    made, run = _agent(monkeypatch, inits=[TOOLS], on_tool_call=boom,
                       replies=[{"text": "done", "calls": ["mcp__notes__search"]}])
    with pytest.raises(claude_cli.AgentStopped) as caught:
        run("go")
    assert caught.value.reason == "callback" and isinstance(caught.value.__cause__, RuntimeError)
    assert [c["name"] for c in caught.value.run.tool_calls] == ["mcp__notes__search"]
    assert made[0].closed  # killed


def test_a_checked_run_reports_only_the_prompts_tool_calls_to_the_callback(monkeypatch):
    seen = []
    made, run = _agent(
        monkeypatch, inits=[TOOLS, TOOLS], expect_tools=TOOLS, on_tool_call=seen.append,
        replies=[{"text": "READY", "calls": ["mcp__notes__save"]}, {"text": "done", "calls": ["mcp__notes__search"]}],
    )
    result = run("go")
    assert [c["name"] for c in seen] == [c["name"] for c in result.tool_calls] == ["mcp__notes__search"]


def test_a_detached_run_is_built_then_read_from_its_files(tmp_path):
    argv, env = claude_cli.claude_cli_agent_command(
        model="claude-cli/haiku", settings="s.json", append_system="More.", mcp_config="m.json",
        allowed_tools=["mcp__notes__*"], max_turns=3, env={"PATH": "/bin", "ANTHROPIC_API_KEY": "sk-x"},
    )
    assert os.path.basename(argv[0]) == "claude" and argv[1:4] == ["-p", "--model", "haiku"]
    assert argv[argv.index("--settings") + 1] == "s.json" and argv[argv.index("--mcp-config") + 1] == "m.json"
    assert argv[argv.index("--max-turns") + 1] == "3" and "--input-format" in argv
    assert env == {"PATH": "/bin", "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}
    assert json.loads(claude_cli.agent_message("-x"))["message"]["content"] == "-x"

    out = tmp_path / "out.jsonl"
    events = [
        {"type": "system", "subtype": "init", "session_id": "s1", "tools": ["Read"]},
        {"type": "assistant", "session_id": "s1",
         "message": {"content": [{"type": "tool_use", "name": "Read", "input": {"p": 1}}]}},
    ]
    out.write_text("".join(json.dumps(e) + "\n" for e in events) + '{"type": "res')  # still writing
    seen = []
    with open(out, encoding="utf-8") as f:
        so_far = claude_cli.read_agent_stream(f, on_tool_call=seen.append)
    assert so_far.raw == {} and so_far.session_id == "s1" and so_far.tools == ("Read",)
    assert seen == [{"name": "Read", "input": {"p": 1}}]
    done = {"type": "result", "result": "ok", "num_turns": 2, "duration_ms": 1500,
            "total_cost_usd": 0.02, "terminal_reason": "completed", "session_id": "s1"}
    out.write_text("".join(json.dumps(e) + "\n" for e in [*events, done]))
    with open(out, encoding="utf-8") as f:
        run = claude_cli.read_agent_stream(f)
    assert (run.text, run.num_turns, run.duration_s, run.cost_usd) == ("ok", 2, 1.5, 0.02)
    stopped = {**done, "terminal_reason": "max_turns", "is_error": True}
    with pytest.raises(claude_cli.AgentStopped) as caught:
        claude_cli.read_agent_stream([json.dumps(e) for e in [*events, stopped]])
    assert caught.value.reason == "max_turns" and caught.value.run.tool_calls[0]["name"] == "Read"


@pytest.mark.parametrize("kw, match", [({"model": "haiku"}, "Not a claude-cli"), ({"model": "claude-cli/-x"}, "model name"),
                                       ({"model": "claude-cli/haiku", "max_turns": 0}, "at least 1")])
def test_a_detached_command_refuses_what_a_run_refuses(kw, match):
    with pytest.raises(ValueError, match=match):
        claude_cli.claude_cli_agent_command(**kw)


def test_a_detached_command_allows_its_builtin_tools_by_default():
    argv, _ = claude_cli.claude_cli_agent_command(model="claude-cli/haiku", builtin_tools=["Read"])
    assert argv[argv.index("--allowedTools") + 1] == "Read"
    argv, _ = claude_cli.claude_cli_agent_command(model="claude-cli/haiku", builtin_tools=["Read"], allowed_tools=[])
    assert "--allowedTools" not in argv  # as given


def test_a_stream_of_two_messages_has_ended_only_at_the_second_result():
    init = {"type": "system", "subtype": "init", "session_id": "s1", "tools": ["Read"]}
    call = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {}}]}}
    first = {"type": "result", "result": "READY", "num_turns": 1, "terminal_reason": "completed"}
    lines = [json.dumps(e) for e in (init, call, first, init)]
    so_far = claude_cli.read_agent_stream(lines, messages=2)
    assert so_far.raw == {} and so_far.tool_calls == ()  # the first message's call is not this run's
    final = {"type": "result", "result": "done", "num_turns": 2, "terminal_reason": "completed"}
    done = claude_cli.read_agent_stream([*lines, json.dumps(call), json.dumps(final)], messages=2)
    assert done.text == "done" and len(done.tool_calls) == 1
    assert claude_cli.read_agent_stream(lines).text == "READY"  # one message: the first result ends it


def test_a_stream_stopped_at_an_earlier_message_has_ended():
    init = {"type": "system", "subtype": "init", "tools": ["Read"]}
    stopped = {"type": "result", "result": "", "is_error": True, "terminal_reason": "budget_exhausted"}
    with pytest.raises(claude_cli.AgentStopped) as caught:
        claude_cli.read_agent_stream([json.dumps(init), json.dumps(stopped)], messages="2")
    assert caught.value.reason == "budget_exhausted"


def test_a_reader_callback_error_says_nothing_of_stopping_a_process():
    call = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {}}]}}

    def boom(_):
        raise ValueError("no")

    with pytest.raises(claude_cli.AgentStopped, match=r"raised ValueError\('no'\)$") as caught:
        claude_cli.read_agent_stream([json.dumps(call)], on_tool_call=boom)
    assert caught.value.reason == "callback"


# aix#134: a routing variable must not move a plan call off the plan


ROUTING = {
    **{name: "1" for name in claude_cli.OFF_PLAN_VARS},
    "CLAUDE_CODE_USE_SOME_NEW_CLOUD": "1",  # a provider added later: by pattern
    "ANTHROPIC_NEWCLOUD_BASE_URL": "https://x.example",
    "ANTHROPIC_NEWCLOUD_API_KEY": "k",
}


def test_routing_variables_never_reach_the_chat_child(fake_cli, monkeypatch):
    for k, v in ROUTING.items():
        monkeypatch.setenv(k, v)
    aix.chat("hi", model="claude-cli/haiku")
    _, kw = fake_cli[0]
    assert not set(ROUTING) & set(kw["env"])
    assert "PATH" in kw["env"]  # the rest of the environment is kept


@pytest.mark.parametrize(
    "name",
    ["CLAUDE_CODE_GATEWAY_TOKEN_FILE_DESCRIPTOR", "CLAUDE_CODE_HOST_GATEWAY_KEY_HELPER"],
)
def test_a_gateway_credential_is_dropped(name):
    """#137: named literally, so a name taken off the list by mistake is caught."""
    assert claude_cli.plan_env({name: "x", "PATH": "/bin"}) == {"PATH": "/bin"}


@pytest.mark.parametrize(
    "name",
    [
        "CLAUDE_CODE_OAUTH_TOKEN_FILE_DESCRIPTOR",  # the plan's own token
        "CLAUDE_CODE_RUNNER_MODEL_SOCKET",  # a self-hosted runner session's way out
        "AGENT_PROXY_AUTH_TOKEN",  # the runner's agent proxy, for its own sessions
    ],
)
def test_what_a_plan_session_needs_to_reach_anthropic_is_kept(name):
    """#137: the CLI lists these among its secrets too; dropping them would break the plan."""
    assert claude_cli.plan_env({name: "x"}) == {name: "x"}


@pytest.mark.parametrize(
    "name",
    [
        "ANTHROPIC_ORGANIZATION_ID",  # workload identity federation's organization
        "CLAUDE_CODE_API_BASE_URL",  # an API endpoint, the first once ANTHROPIC_BASE_URL goes
        "CLAUDE_CODE_HFI_BEARER_TOKEN",  # a bearer credential, reach unknown
    ],
)
def test_names_that_route_or_may_are_dropped(name):
    """#140: named literally, so a name taken off the list by mistake is caught."""
    assert claude_cli.plan_env({name: "x", "PATH": "/bin"}) == {"PATH": "/bin"}


@pytest.mark.parametrize(
    "name",
    [
        "CLAUDE_RUNNER_API_BASE_URL",  # commit signing, as far as its messages show
        "CLAUDE_CODE_ORGANIZATION_UUID",  # the plan login's own organization
    ],
)
def test_names_seen_not_to_route_are_kept(name):
    """#140: neither picks a model call's endpoint or billing; kept, with the reason beside
    ROUTING_VARS."""
    assert claude_cli.plan_env({name: "x"}) == {name: "x"}


@pytest.mark.parametrize("name", sorted(claude_cli.PLAN_SAFE_VARS))
def test_each_feature_toggle_the_pattern_matches_is_kept(name):
    assert claude_cli.plan_env({name: "1"}) == {name: "1"}


@pytest.mark.parametrize(
    "name", ["anthropic_api_key", "Anthropic_Base_Url", "claude_code_use_bedrock"]
)
def test_a_name_in_another_case_is_dropped_too(name):
    """Windows reads environment names in any case."""
    assert claude_cli.plan_env({name: "x", "PATH": "/bin"}) == {"PATH": "/bin"}


def test_claude_cli_login_accepts_a_plan_from_a_cli_that_does_not_say_the_provider():
    from aix.claude_cli import claude_cli_login

    _, run = _status('{"loggedIn": true, "authMethod": "claude.ai"}')
    assert claude_cli_login(runner=run)["method"] == "claude.ai"


def test_the_plan_token_and_harmless_switches_are_kept():
    from aix.claude_cli import plan_env

    keep = {
        "CLAUDE_CODE_OAUTH_TOKEN": "t",
        "CLAUDE_CODE_USE_POWERSHELL_TOOL": "1",
        "PATH": "/bin",
    }
    assert plan_env(keep) == keep


def test_routing_variables_never_reach_an_agent_run():
    from aix.claude_cli import _agent_env

    env = _agent_env({**ROUTING, "PATH": "/bin"})
    assert env == {"PATH": "/bin", "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}


def _status(stdout):
    import subprocess

    calls = []

    def run(argv, **kw):
        calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, 0, stdout, "")

    return calls, run


def test_claude_cli_login_returns_the_plan_and_asks_in_the_plan_env(monkeypatch):
    from aix.claude_cli import claude_cli_login

    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://elsewhere.example")
    calls, run = _status(
        '{"loggedIn": true, "authMethod": "claude.ai", "subscriptionType": "max"}'
    )
    assert claude_cli_login(runner=run) == {"method": "claude.ai", "plan": "max"}
    argv, kw = calls[0]
    assert argv == ["claude", "auth", "status", "--json"]
    assert "ANTHROPIC_BASE_URL" not in kw["env"]
    assert os.path.basename(kw["cwd"]).startswith("aix-claude-cli-")


def test_claude_cli_login_accepts_the_plan_token():
    """Review of #136: with CLAUDE_CODE_OAUTH_TOKEN the CLI says oauth_token, firstParty."""
    from aix.claude_cli import claude_cli_login

    _, run = _status('{"loggedIn": true, "authMethod": "oauth_token", "apiProvider": "firstParty"}')
    assert claude_cli_login(runner=run) == {"method": "oauth_token", "plan": None}


def test_claude_cli_login_turns_a_missing_or_silent_cli_into_a_runtime_error():
    from aix.claude_cli import claude_cli_login

    def missing(argv, **kw):
        raise FileNotFoundError(argv[0])

    def silent(argv, **kw):
        raise subprocess.TimeoutExpired(argv, kw["timeout"])

    with pytest.raises(RuntimeError, match="not found"):
        claude_cli_login(runner=missing)
    with pytest.raises(RuntimeError, match="did not answer"):
        claude_cli_login(runner=silent)


@pytest.mark.parametrize(
    "stdout",
    [
        '{"loggedIn": true, "authMethod": "console"}',  # an API login
        '{"loggedIn": true, "authMethod": "claude.ai", "apiProvider": "bedrock"}',
        '{"loggedIn": true, "authMethod": "oauth_token", "apiProvider": "vertex"}',
        '{"loggedIn": false, "authMethod": "claude.ai"}',
        '{"loggedIn": "yes", "authMethod": "claude.ai"}',
        "not json",
        "[]",
        "",
    ],
)
def test_claude_cli_login_refuses_anything_but_a_signed_in_plan(stdout):
    from aix.claude_cli import claude_cli_login

    _, run = _status(stdout)
    with pytest.raises(RuntimeError, match="Claude plan"):
        claude_cli_login(runner=run)


def test_the_cli_s_path_is_the_one_the_caller_meant(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    here = os.getcwd()
    given = os.path.join("link", os.pardir, "cl")  # what the system makes of it
    assert claude_cli._executable(given) == os.path.join(here, given)
    assert claude_cli._executable(os.path.join(here, given)) == os.path.join(here, given)
    assert claude_cli._executable("~/bin/cl") == f"{tmp_path / 'home'}/bin/cl"
    assert claude_cli._executable("claude.cmd") == "claude.cmd"


@pytest.mark.skipif(os.name == "nt", reason="starts a script by its shebang line")
def test_the_cli_named_by_the_caller_answers_both_the_login_check_and_the_call(
    tmp_path, monkeypatch
):
    """A real process is started, from a relative path: the child runs in another folder."""
    fake = tmp_path / "bin" / "other-claude"
    fake.parent.mkdir()
    status = {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max"}
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"status, reply = {status!r}, {_reply(result='from the other one')!r}\n"
        "print(json.dumps(status) if sys.argv[1] == 'auth' else reply)\n"
    )
    fake.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    claude = os.path.join("bin", "other-claude")
    assert claude_cli.claude_cli_login(claude=claude)["plan"] == "max"
    done = claude_cli.claude_cli_complete(
        [{"role": "user", "content": "hi"}], model="claude-cli/haiku", claude=claude
    )
    assert done.text == "from the other one"


PRIVATE = "The patient, Mrs Example, was seen on\nMonday; \"no change\" since then."


@pytest.mark.parametrize("quoted", [PRIVATE, json.dumps(PRIVATE), repr(PRIVATE), PRIVATE[:30], PRIVATE[9:] + PRIVATE])
@pytest.mark.parametrize("where", ["stdout", "stderr", "result"])
def test_an_error_says_what_the_cli_said_without_what_was_sent(monkeypatch, where, quoted):
    said = f"Cannot handle {quoted}: try again"

    def run(argv, **kw):
        out = _reply(is_error=True, result=said) if where == "result" else said if where == "stdout" else ""
        return subprocess.CompletedProcess(argv, 1, stdout=out, stderr=said if where == "stderr" else "")

    monkeypatch.setattr(claude_cli.shutil, "which", lambda _: "/usr/bin/claude")
    for messages in ([{"role": "user", "content": PRIVATE}],
                     [{"role": "system", "content": PRIVATE}, {"role": "user", "content": "hi"}]):
        with pytest.raises(RuntimeError) as caught:
            claude_cli.claude_cli_complete(messages, model="claude-cli/haiku", runner=run)
        text = str(caught.value)
        assert "Cannot handle" in text and "try again" in text and "[...]" in text
        assert "patient" not in text and "Monday" not in text and len(text) < 500


def test_what_the_cli_said_is_cut_after_it_is_cleaned():
    sent = "word " * 100_000
    assert claude_cli._said("a" * 290 + "a private text" + "b" * 50, "a private text") == "a" * 290 + "[...]" + "b" * 5
    assert claude_cli._said(sent + "the end", sent, last=True) == "[...]the end"
    assert claude_cli._said(None, None, "") == "None"


def test_an_agent_stop_does_not_quote_the_prompt(monkeypatch):
    made, run = _agent(monkeypatch, inits=[TOOLS], system="Look after Mrs Example.",
                       replies=[{"text": f"refused: {PRIVATE} / Look after Mrs Example.", "over": {"terminal_reason": "refusal"}}])
    with pytest.raises(claude_cli.AgentStopped) as caught:
        run(PRIVATE)
    assert "refused" in str(caught.value) and "Example" not in str(caught.value)


A_PATH = os.path.abspath(os.path.join(os.sep, "x", "claude"))  # with its drive on Windows


@pytest.mark.parametrize("claude, first", [("claude-next", "/opt/bin/claude-next"), (A_PATH, A_PATH)])
def test_the_agent_functions_run_the_cli_they_are_given(monkeypatch, claude, first):
    asked = []

    def which(name):
        asked.append(name)
        return name if os.path.isabs(name) else f"/opt/bin/{name}"

    monkeypatch.setattr(claude_cli.shutil, "which", which)
    assert claude_cli.check_claude_cli(claude=claude) and asked == [claude]
    for env, argv0 in ((None, claude), ({"PATH": "/bin"}, first)):
        argv, _ = claude_cli.claude_cli_agent_command(model="claude-cli/haiku", claude=claude, env=env)
        assert argv[0] == argv0
        made, run = _agent(monkeypatch, inits=[TOOLS], claude=claude, env=env, replies=[{"text": "ok"}])
        run("hi")
        assert made[0].argv[0] == argv0


def test_a_relative_path_to_the_cli_is_kept_from_the_folder_it_runs_in(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    argv, _ = claude_cli.claude_cli_agent_command(model="claude-cli/haiku", claude=os.path.join("bin", "claude"))
    assert argv[0] == os.path.join(os.getcwd(), "bin", "claude")
    with pytest.raises(RuntimeError, match="at that path"):
        claude_cli.check_claude_cli(claude=os.path.join("bin", "claude"))


def test_a_timeout_names_the_command_without_what_was_sent():
    def run(argv, **kw):
        raise subprocess.TimeoutExpired(argv, kw["timeout"], output=PRIVATE)

    messages = [{"role": "system", "content": PRIVATE}, {"role": "user", "content": "hi"}]
    with pytest.raises(subprocess.TimeoutExpired) as caught:
        claude_cli.claude_cli_complete(messages, model="claude-cli/haiku", timeout=5, runner=run)
    assert "haiku" in str(caught.value) and "5 seconds" in str(caught.value)
    assert "patient" not in str(caught.value) and caught.value.output is None


def test_a_quote_is_known_in_the_forms_the_cli_writes():
    sent = 'é "Bob"\nâgé "Zoé"\nmarié'
    for form in (json.dumps(sent, ensure_ascii=False), json.dumps(sent), repr(sent), sent):
        said = claude_cli._said(f"bad input {form} here", sent)
        assert "Zo" not in said and "mari" not in said and said.startswith("bad input")
    listed = {"errors": ["it's 'my' long prompt", "second"], "subtype": "error"}
    assert claude_cli._stop_detail(listed) == "it's 'my' long prompt; second"
    assert claude_cli._said(claude_cli._stop_detail(listed), "it's 'my' long prompt") == "[...]; second"


@pytest.mark.parametrize("in_json", [False, True])
@pytest.mark.parametrize("glued", [False, True])
@pytest.mark.parametrize("flag", ["--append-system-prompt", "--system-prompt"])
def test_an_error_does_not_quote_a_system_prompt_sent_as_an_extra_argument(flag, glued, in_json):
    config = "a-config-file-of-ours.json"
    args = [f"{flag}={PRIVATE}"] if glued else [flag, PRIVATE]

    def run(argv, **kw):
        assert PRIVATE in " ".join(argv)
        said = f"cannot read {config}: {PRIVATE}"
        if in_json:
            return subprocess.CompletedProcess(argv, 1, stdout=_reply(is_error=True, result=said), stderr="")
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr=said)

    with pytest.raises(RuntimeError) as e:
        claude_cli.claude_cli_complete(
            [{"role": "user", "content": "hi"}], model="claude-cli/haiku", runner=run,
            extra_args=[*args, "--mcp-config", config],
        )
    assert "Mrs Example" not in str(e.value) and config in str(e.value)


@pytest.mark.skipif(os.name == "nt", reason="an executable file has another name there")
def test_with_env_the_cli_is_a_full_path_also_on_a_relative_path_entry(tmp_path, monkeypatch):
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "claude"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", "bin")
    assert claude_cli._agent_executable("claude", {}) == str(fake)
    assert claude_cli._agent_executable("claude", None) == "claude"
    assert claude_cli._agent_executable("not-there", {}) == "not-there"


# -- what the CLI adds to the messages, and leaving it out (#153) ---------------------


def _value(argv, flag):
    return argv[argv.index(flag) + 1]


@pytest.mark.parametrize("call", [aix.chat, aix.complete])
def test_without_the_cli_context_the_added_blocks_are_switched_off(fake_cli, call):
    before = dict(os.environ)
    call("hi", model="claude-cli/haiku", cli_context=False)
    assert dict(os.environ) == before  # set for this child alone, not for later calls
    argv, kw = fake_cli[0]
    assert argv.count("--system-prompt") == 1 and _value(argv, "--system-prompt") == ""
    for name in (
        "CLAUDE_CODE_DISABLE_ENVIRONMENT_INFO",
        "CLAUDE_CODE_DISABLE_CURRENT_DATE",
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS",
    ):
        assert kw["env"][name] == "1"
    assert "ANTHROPIC_API_KEY" not in kw["env"] and "PATH" in kw["env"]


def test_without_the_cli_context_the_callers_system_message_is_the_system_prompt(fake_cli):
    messages = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "hi"}]
    aix.complete(messages, model="claude-cli/haiku", cli_context=False)
    argv = fake_cli[0][0]
    assert argv.count("--system-prompt") == 1
    assert _value(argv, "--system-prompt") == "Be brief."


@pytest.mark.parametrize("kw", [{}, {"cli_context": True}, {"cli_context": None}])
def test_by_default_a_call_is_what_it_was(fake_cli, monkeypatch, kw):
    for name in claude_cli.NO_CONTEXT_ENV:
        monkeypatch.delenv(name, raising=False)
    aix.chat("hi", model="claude-cli/haiku", **kw)
    argv, run_kw = fake_cli[0]
    assert "--system-prompt" not in argv
    assert not set(claude_cli.NO_CONTEXT_ENV) & set(run_kw["env"])


@pytest.mark.parametrize(
    "extra",
    [["--system-prompt", "Mine."], ["--system-prompt=Mine."], ["--system-prompt-file", "p.txt"]],
)
def test_a_system_prompt_in_the_extra_arguments_is_not_emptied(fake_cli, extra):
    claude_cli.claude_cli_complete(
        [{"role": "user", "content": "hi"}],
        model="claude-cli/haiku", extra_args=extra, cli_context=False,
    )  # fmt: skip
    argv = fake_cli[0][0]
    assert "" not in argv[argv.index("--disable-slash-commands") :]
    assert [a for a in argv if a.startswith("--system-prompt")] == [extra[0]]


def test_an_api_model_is_never_sent_cli_context():
    from aix.chat import _provider_kwargs

    assert _provider_kwargs({"cli_context": False, "top_p": 0.5}) == {"top_p": 0.5}
