"""A chat backend that runs prompts through the Claude Code CLI (``claude -p``).

With a Claude subscription and the CLI installed, ``claude -p`` answers prompts without
an API key, billed to the subscription. Use a model id with the ``claude-cli/`` prefix
and :func:`aix.chat` / :func:`aix.complete` route it here instead of to LiteLLM::

    >>> from aix import chat
    >>> chat("Say hi in one word.", model="claude-cli/haiku")  # doctest: +SKIP
    'Hi!'

The CLI exposes no sampling controls, so ``temperature``, ``max_tokens``, ``seed``,
``stream`` and the like raise ``ValueError`` instead of being ignored in silence. The
cost the CLI reports is on ``Completion.raw["total_cost_usd"]`` (see
:func:`claude_cli_cost`).

Notes: ``ANTHROPIC_API_KEY`` and ``ANTHROPIC_AUTH_TOKEN`` are removed from the child
environment (the CLI would otherwise bill them, not the subscription); ``--bare`` is never used, since it skips
the keychain read that finds the subscription login; the call runs in a fresh private
temporary folder with
no tools, MCP servers, slash commands or session persistence.

A run that needs tools is :func:`claude_cli_agent`: the same CLI with a set of tools you
name (the tools of MCP servers you pass, built-in tools only on request), limits on
turns, spend and time, and the tool list the run really had, which can be checked
before the prompt is sent::

    >>> run = claude_cli_agent(  # doctest: +SKIP
    ...     "Summarise today's notes.",
    ...     mcp_servers={"notes": {"command": "python", "args": ["notes_server.py"]}},
    ...     expect_tools=["mcp__notes__search", "mcp__notes__save_summary"],
    ... )
    >>> run.text, run.num_turns, run.cost_usd  # doctest: +SKIP
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Optional

CLAUDE_CLI_PREFIX = "claude-cli/"
CLAUDE_CLI_INSTALL_URL = "https://docs.claude.com/en/docs/claude-code/setup"

#: Environment variables removed from the ``claude`` child: either one would bill the API.
_API_CREDENTIAL_VARS = frozenset({"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"})

#: ``chat``/``complete`` arguments the CLI cannot honour: refused, not dropped.
UNSUPPORTED_PARAMS = (
    "temperature",
    "max_tokens",
    "seed",
    "response_format",
    "response_schema",
)


def is_claude_cli_model(model: Optional[str]) -> bool:
    """Whether ``model`` names this backend.

    >>> is_claude_cli_model("claude-cli/haiku"), is_claude_cli_model("gpt-4o")
    (True, False)
    """
    return isinstance(model, str) and model.startswith(CLAUDE_CLI_PREFIX)


def check_claude_cli() -> bool:
    """Raise ``RuntimeError`` with an install hint when ``claude`` is not on PATH."""
    if shutil.which("claude") is None:
        raise RuntimeError(
            "The `claude-cli/` models need the Claude Code CLI (`claude`) on your PATH. "
            f"Install it from {CLAUDE_CLI_INSTALL_URL}"
        )
    return True


def _split_messages(messages: Iterable[dict]) -> tuple[str, str]:
    """``(system, stdin_text)``: system turns joined; one user turn as-is, else a transcript."""
    system, turns = [], []
    for m in messages:
        content = m.get("content")
        if isinstance(content, str) or content is None:
            text = content or ""
        else:
            parts = list(content)
            other = [
                p
                for p in parts
                if not (isinstance(p, dict) and p.get("type", "text") == "text")
            ]
            if other:  # an image or audio part would be dropped in silence (#91)
                kinds = sorted(
                    {
                        str(p.get("type")) if isinstance(p, dict) else type(p).__name__
                        for p in other
                    }
                )
                raise ValueError(
                    f"claude-cli/ models take text only; this message has {', '.join(kinds)} "
                    "content. Use an API model for it."
                )
            text = "".join(p.get("text", "") for p in parts)
        (system if m.get("role") == "system" else turns).append((m.get("role"), text))
    if len(turns) == 1 and turns[0][0] == "user":
        stdin = turns[0][1]
    else:
        stdin = "\n\n".join(f"{role.capitalize()}: {text}" for role, text in turns)
    return "\n\n".join(t for _, t in system), stdin


def claude_cli_complete(
    messages: list[dict],
    *,
    model: str,
    timeout: float = 600,
    cwd: Optional[str] = None,
    extra_args: Iterable[str] = (),
    runner: Optional[Callable[..., Any]] = None,
):
    """Run ``messages`` through ``claude -p`` and return an :class:`aix.chat.Completion`.

    ``model`` is ``"claude-cli/<name>"`` (``haiku``, ``sonnet``, ``opus`` or a full id).
    ``runner`` is the ``subprocess.run`` seam (default: looked up at call time). A CLI error
    (``is_error``, or a ``terminal_reason`` other than ``completed``) raises ``RuntimeError``.
    """
    from aix.chat import Completion, Usage

    name = model[len(CLAUDE_CLI_PREFIX) :]
    if not name or name.startswith("-") or any(c.isspace() for c in name):
        raise ValueError(
            f"Not a claude-cli/ model name: {name!r} (e.g. 'haiku', 'opus')"
        )
    system, stdin = _split_messages(messages)
    argv = [
        "claude", "-p", "--model", name, "--output-format", "json",
        "--no-session-persistence", "--tools", "", "--strict-mcp-config",
        "--disable-slash-commands", "--setting-sources", "project",
        *extra_args,
    ]  # fmt: skip
    if system:
        argv += ["--system-prompt", system]
    # Both credentials would make the CLI bill the API rather than the subscription.
    env = {k: v for k, v in os.environ.items() if k not in _API_CREDENTIAL_VARS}
    # A fresh private folder, not the shared temp dir: with --setting-sources project,
    # a .claude/settings.json someone planted there would be loaded (#91).
    with tempfile.TemporaryDirectory(prefix="aix-claude-cli-") as neutral:
        proc = (runner or subprocess.run)(
            argv,
            input=stdin,
            capture_output=True,
            text=True,
            env=env,
            cwd=cwd or neutral,
            timeout=timeout,
        )
    try:
        data = json.loads(proc.stdout)
    except (TypeError, ValueError):
        raise RuntimeError(
            f"`claude -p` returned no JSON (exit {proc.returncode}): "
            f"{(proc.stderr or proc.stdout or '')[:300]!r}"
        ) from None
    if data.get("is_error") or data.get("terminal_reason") not in (None, "completed"):
        raise RuntimeError(
            f"{model}: {data.get('terminal_reason')} {str(data.get('result'))[:200]!r}"
        )
    u = data.get("usage") or {}
    prompt = int(u.get("input_tokens") or 0)
    cached = int(u.get("cache_read_input_tokens") or 0)
    created = int(u.get("cache_creation_input_tokens") or 0)
    out = int(u.get("output_tokens") or 0)
    return Completion(
        texts=(str(data.get("result", "")),),
        finish_reasons=("stop",),
        usage=Usage(
            prompt_tokens=prompt + cached + created,
            completion_tokens=out,
            total_tokens=prompt + cached + created + out,
            cached_prompt_tokens=cached,
            cache_creation_tokens=created,
        ),
        model=model,
        raw=data,
    )


def claude_cli_cost(completion) -> float:
    """The cost in USD the CLI reported for ``completion`` (notional on a subscription)."""
    raw = completion.raw if isinstance(completion.raw, dict) else {}
    return float(raw.get("total_cost_usd") or 0)


def refuse_unsupported(**params: Any) -> None:
    """Raise ``ValueError`` for any set parameter the CLI cannot honour: the named
    sampling controls, an ``api_key``, and any other keyword (``top_p``, ``stop``,
    ``tools``...), which would otherwise be dropped in silence (#91)."""
    known = {*UNSUPPORTED_PARAMS, "stream", "n", "api_key", "max_repairs"}
    set_ = [k for k in UNSUPPORTED_PARAMS if params.get(k) is not None]
    set_ += [k for k in ("api_key", "max_repairs") if params.get(k) is not None]
    set_ += [k for k, v in params.items() if k not in known and v is not None]
    if params.get("stream"):
        set_.append("stream")
    if params.get("n", 1) != 1:
        set_.append("n")
    if set_:
        raise ValueError(
            f"claude-cli/ models cannot honour {', '.join(set_)}: the Claude Code CLI "
            "exposes no such control. Drop the argument, or use an API model."
        )


# --------------------------------------------------------------------------- agent runs

#: The first message of a checked run: it carries nothing of the caller's, so the tool
#: list can be read from the CLI's ``system/init`` event before the prompt is sent.
HANDSHAKE_PROMPT = "Reply with the single word READY."
DFLT_AGENT_MAX_TURNS = 20


class ToolListError(RuntimeError):
    """The run's tools are not the ones the caller expected; the prompt was not sent."""


@dataclass(frozen=True)
class AgentRun:
    """What one :func:`claude_cli_agent` run did.

    ``tools`` is the tool list the CLI reported for the run; ``tool_calls`` the calls
    the model made, in order (``{"name", "input"}``); ``cost_usd`` what the CLI
    estimates at list price (notional on a subscription); ``usage`` its token counts;
    ``raw`` its final result event.
    """

    text: str
    tools: tuple[str, ...] = ()
    tool_calls: tuple[dict, ...] = ()
    num_turns: int = 0
    cost_usd: float = 0.0
    usage: Mapping[str, Any] = field(default_factory=dict)
    duration_s: float = 0.0
    permission_denials: tuple = ()
    raw: Mapping[str, Any] = field(default_factory=dict)


def _agent_argv(
    name: str,
    *,
    system: Optional[str],
    mcp_config: Optional[str],
    tools: Iterable[str],
    allowed_tools: Iterable[str],
    max_turns: int,
    max_budget_usd: Optional[float],
    extra_args: Iterable[str],
) -> list[str]:
    argv = [
        "claude", "-p", "--model", name,
        "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
        "--no-session-persistence", "--strict-mcp-config", "--disable-slash-commands",
        "--setting-sources", "project", "--permission-mode", "dontAsk",
        "--permission-prompts", "none", "--tools", ",".join(tools),
        # A backstop: connectors of the signed-in account are never part of a run.
        "--disallowedTools", "mcp__claude_ai_*",
        "--max-turns", str(int(max_turns)),
    ]  # fmt: skip
    allowed = list(allowed_tools)
    if allowed:
        argv += ["--allowedTools", *allowed]
    if mcp_config:
        argv += ["--mcp-config", mcp_config]
    if max_budget_usd is not None:
        argv += ["--max-budget-usd", str(max_budget_usd)]
    if system:
        argv += ["--system-prompt", system]
    return [*argv, *extra_args]


def _kill(proc: Any) -> None:
    """Stop the CLI and everything it started (its MCP servers are its children)."""
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (OSError, AttributeError, TypeError):
        try:
            proc.kill()
        except OSError:
            pass


def claude_cli_agent(
    prompt: str,
    *,
    model: str = "claude-cli/sonnet",
    system: Optional[str] = None,
    mcp_servers: Optional[Mapping[str, Mapping[str, Any]]] = None,
    tools: Iterable[str] = (),
    allowed_tools: Optional[Iterable[str]] = None,
    expect_tools: Optional[Iterable[str]] = None,
    max_turns: int = DFLT_AGENT_MAX_TURNS,
    max_budget_usd: Optional[float] = None,
    timeout: float = 600,
    cwd: Optional[str] = None,
    extra_args: Iterable[str] = (),
    popen: Optional[Callable[..., Any]] = None,
) -> AgentRun:
    """Run ``prompt`` as an agent through ``claude -p``, with only the tools you name.

    The run gets the tools of ``mcp_servers`` (``{name: {"command", "args", "env"}}``,
    the ``mcpServers`` table of an MCP config) and the built-in ``tools`` you list
    (none by default: no shell, no file access, no web). Nothing else is loaded: no
    user settings, hooks, plugins, slash commands or MCP servers configured elsewhere,
    and no connector of the signed-in account. ``allowed_tools`` are the permission
    rules (default: every tool of each server, and each built-in tool listed); a call
    outside them is denied, never asked about, and reported in ``permission_denials``.

    ``expect_tools`` makes the run **checked**: a first message that carries nothing of
    yours is sent, the tool list the CLI reports is compared with ``expect_tools``, and
    only when they are the same set is ``prompt`` sent. Otherwise the run is stopped and
    :class:`ToolListError` raised. Use it when the prompt holds text you do not trust.

    Limits: ``max_turns``, ``max_budget_usd`` (the CLI's own estimate) and ``timeout``
    seconds for the whole run, after which the CLI and its servers are killed and
    ``TimeoutError`` raised. A CLI error, or a run that stopped on a limit, raises
    ``RuntimeError``. ``popen`` is the ``subprocess.Popen`` seam.
    """
    name = model[len(CLAUDE_CLI_PREFIX) :] if is_claude_cli_model(model) else model
    if not name or name.startswith("-") or any(c.isspace() for c in name):
        raise ValueError(f"Not a claude-cli/ model name: {name!r} (e.g. 'haiku', 'opus')")
    tools = list(tools)
    servers = dict(mcp_servers or {})
    if allowed_tools is None:
        allowed_tools = [f"mcp__{server}__*" for server in servers] + tools
    expected = None if expect_tools is None else set(expect_tools)
    env = {k: v for k, v in os.environ.items() if k not in _API_CREDENTIAL_VARS}
    # The signed-in account's connectors (mail, chat...) stay out of an agent run.
    env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
    deadline = time.monotonic() + timeout
    with tempfile.TemporaryDirectory(prefix="aix-claude-cli-") as neutral:
        config_path = None
        if servers:
            config_path = os.path.join(neutral, "mcp.json")
            with open(config_path, "w", encoding="utf-8") as f:
                json.dump({"mcpServers": servers}, f)
        # The config file sits in the same private folder, but outside the working
        # directory, so ``--setting-sources project`` finds nothing there.
        workdir = cwd or os.path.join(neutral, "cwd")
        os.makedirs(workdir, exist_ok=True)
        argv = _agent_argv(
            name, system=system, mcp_config=config_path, tools=tools,
            allowed_tools=allowed_tools, max_turns=max_turns,
            max_budget_usd=max_budget_usd, extra_args=extra_args,
        )  # fmt: skip
        proc = (popen or subprocess.Popen)(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=env, cwd=workdir, start_new_session=True,
        )  # fmt: skip
        events: queue.Queue = queue.Queue()

        def pump() -> None:
            for line in proc.stdout:
                events.put(line)
            events.put(None)

        threading.Thread(target=pump, daemon=True).start()
        seen_tools: list[str] = []
        calls: list[dict] = []

        def send(text: str) -> None:
            message = {"type": "user", "message": {"role": "user", "content": text}}
            proc.stdin.write(json.dumps(message) + "\n")
            proc.stdin.flush()

        def until_result(*, check: bool) -> dict:
            while True:
                try:
                    line = events.get(timeout=max(0.0, deadline - time.monotonic()))
                except queue.Empty:
                    raise TimeoutError(f"{model}: no result within {timeout:g} s") from None
                if line is None:
                    raise RuntimeError(
                        f"`claude -p` ended without a result: {(proc.stderr.read() or '')[:300]!r}"
                    )
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                kind = event.get("type")
                if kind == "system" and event.get("subtype") == "init":
                    seen_tools[:] = list(event.get("tools") or [])
                    if check and set(seen_tools) != expected:
                        raise ToolListError(
                            f"{model}: the run has tools {sorted(seen_tools)}, "
                            f"expected {sorted(expected)}; the prompt was not sent"
                        )
                elif kind == "assistant":
                    for part in (event.get("message") or {}).get("content") or []:
                        if isinstance(part, dict) and part.get("type") == "tool_use":
                            calls.append({"name": part.get("name"), "input": part.get("input")})
                elif kind == "result":
                    return event

        started = time.monotonic()
        try:
            if expected is not None:
                send(HANDSHAKE_PROMPT)
                first = until_result(check=True)
                if first.get("is_error"):
                    raise RuntimeError(f"{model}: {str(first.get('result'))[:200]!r}")
                calls.clear()
            send(prompt)
            # The CLI reports the tool list again for each message: checked again.
            data = until_result(check=expected is not None)
        except BaseException:
            _kill(proc)
            raise
        try:  # the result is in hand: a CLI slow to exit does not fail the run
            proc.stdin.close()
            proc.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            _kill(proc)
    if data.get("is_error") or data.get("terminal_reason") not in (None, "completed"):
        raise RuntimeError(
            f"{model}: {data.get('terminal_reason') or data.get('subtype')} "
            f"{str(data.get('result'))[:200]!r}"
        )
    return AgentRun(
        text=str(data.get("result", "")),
        tools=tuple(seen_tools),
        tool_calls=tuple(calls),
        num_turns=int(data.get("num_turns") or 0),
        cost_usd=float(data.get("total_cost_usd") or 0),
        usage=dict(data.get("usage") or {}),
        duration_s=round(time.monotonic() - started, 3),
        permission_denials=tuple(data.get("permission_denials") or ()),
        raw=data,
    )
