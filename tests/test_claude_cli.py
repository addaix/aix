"""The claude-cli/ backend: routing, argv, refusal of unsupported params, errors."""

import json
import subprocess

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
    written to stdin with an init event, optional tool calls and a result event."""

    def __init__(self, argv, *, tools, replies, **kw):
        import io
        import queue as _queue

        self.argv, self.kw, self.pid, self.sent = argv, kw, 4242, []
        self._lines: _queue.Queue = _queue.Queue()
        self._tools, self._replies = tools, list(replies)
        self.stderr = io.StringIO("")
        self.stdin, self.stdout = self, self
        self.closed = False

    # stdin
    def write(self, text):
        self.sent.append(json.loads(text)["message"]["content"])
        self._lines.put(json.dumps({"type": "system", "subtype": "init", "tools": self._tools}) + "\n")
        reply = self._replies.pop(0)
        for call in reply.get("calls", ()):
            content = [{"type": "tool_use", "name": call, "input": {"q": "x"}}]
            self._lines.put(json.dumps({"type": "assistant", "message": {"content": content}}) + "\n")
        result = {"type": "result", "result": reply["text"], "num_turns": 1 + len(reply.get("calls", ())),
                  "total_cost_usd": 0.01, "usage": {"output_tokens": 7}, "terminal_reason": "completed",
                  **reply.get("over", {})}
        self._lines.put(json.dumps(result) + "\n")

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
        return 0

    def kill(self):
        self.close()


def _agent(monkeypatch, *, tools, replies, **kw):
    made = []

    def popen(argv, **popen_kw):
        made.append(FakeAgentCli(argv, tools=tools, replies=replies, **popen_kw))
        return made[-1]

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-must-not-leak")
    monkeypatch.setattr(claude_cli.os, "killpg", lambda *a: made[-1].kill())
    monkeypatch.setattr(claude_cli.os, "getpgid", lambda pid: pid)
    return made, lambda prompt: claude_cli.claude_cli_agent(prompt, popen=popen, **kw)


SERVER = {"notes": {"command": "python", "args": ["server.py"]}}
TOOLS = ["mcp__notes__search", "mcp__notes__save"]


def test_an_agent_run_has_only_the_named_tools_and_limits(monkeypatch):
    made, run = _agent(
        monkeypatch, tools=TOOLS, mcp_servers=SERVER, model="claude-cli/haiku", max_turns=5,
        max_budget_usd=0.5, system="Be brief.",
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
    assert cli.sent == ["summarise"]  # unchecked: no handshake
    assert result.text == "done" and result.tools == tuple(TOOLS)
    assert [c["name"] for c in result.tool_calls] == ["mcp__notes__search", "mcp__notes__save"]
    assert result.num_turns == 3 and result.cost_usd == pytest.approx(0.01)
    assert result.usage == {"output_tokens": 7}


def test_a_checked_run_sends_the_prompt_only_after_the_tool_list_matches(monkeypatch):
    made, run = _agent(
        monkeypatch, tools=TOOLS, mcp_servers=SERVER, expect_tools=TOOLS,
        replies=[{"text": "READY"}, {"text": "done", "calls": ["mcp__notes__save"]}],
    )
    result = run("the text of a stranger")
    assert made[0].sent == [claude_cli.HANDSHAKE_PROMPT, "the text of a stranger"]
    assert [c["name"] for c in result.tool_calls] == ["mcp__notes__save"]


def test_a_checked_run_with_other_tools_never_sends_the_prompt(monkeypatch):
    made, run = _agent(
        monkeypatch, tools=[*TOOLS, "Bash"], mcp_servers=SERVER, expect_tools=TOOLS,
        replies=[{"text": "READY"}],
    )
    with pytest.raises(claude_cli.ToolListError, match="Bash"):
        run("the text of a stranger")
    assert made[0].sent == [claude_cli.HANDSHAKE_PROMPT]  # the prompt was never written
    assert made[0].closed  # and the process was stopped


def test_an_agent_run_stopped_on_a_limit_raises(monkeypatch):
    _, run = _agent(
        monkeypatch, tools=TOOLS, mcp_servers=SERVER,
        replies=[{"text": "", "over": {"terminal_reason": "max_turns", "subtype": "error_max_turns"}}],
    )
    with pytest.raises(RuntimeError, match="max_turns"):
        run("go")


def test_an_agent_run_that_goes_silent_is_killed(monkeypatch):
    class Silent(FakeAgentCli):
        def write(self, text):
            self.sent.append(text)

    made = []

    def popen(argv, **kw):
        made.append(Silent(argv, tools=TOOLS, replies=[], **kw))
        return made[-1]

    monkeypatch.setattr(claude_cli.os, "killpg", lambda *a: made[-1].kill())
    monkeypatch.setattr(claude_cli.os, "getpgid", lambda pid: pid)
    with pytest.raises(TimeoutError):
        claude_cli.claude_cli_agent("go", popen=popen, timeout=0.2)
    assert made[0].closed
