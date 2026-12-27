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

Notes: the child environment is :func:`plan_env`: without ``ANTHROPIC_API_KEY`` and
``ANTHROPIC_AUTH_TOKEN`` (the CLI would otherwise bill them, not the subscription) and
without the variables that route a call elsewhere (``ANTHROPIC_BASE_URL``, the Bedrock,
Vertex and Foundry switches and their URLs); ``--bare`` is never used, since it skips the
keychain read that finds the subscription login. A caller that must stay on the plan can
check the login first with :func:`claude_cli_login`. The call runs in a fresh private
temporary folder with no tools, MCP servers, slash commands or session persistence.

**The model reads more than your messages.** This is what was seen in the requests of
Claude Code 2.1.358 with the flags used here, not a guarantee (it changes with the CLI):

- two short lines: that the model is a Claude agent, and a billing line with the version;
- its default system prompt (about 10,000 characters), unless there is a system message,
  which replaces it (and only it);
- the e-mail address of the signed-in account, in a turn before yours;
- an environment block after your turn: the working folder and whether it is a git
  repository, the platform, shell and OS version, advice on handling files, the model's
  name and knowledge cutoff, and the day's date;
- in some requests, a line with the number of tokens left;
- when you pass a ``cwd``: the ``CLAUDE.md`` files and ``.claude/rules`` that apply there
  (parent folders' too), and what the hooks of its ``.claude/settings.json`` print.

So the same prompt can be answered differently on another day, machine or account, which
matters for measurements and for a prompt meant to hold nothing but a prepared text.
``cli_context=False`` (on :func:`aix.chat`, :func:`aix.complete` and
:func:`claude_cli_complete`) leaves out the default system prompt, the environment block
with the date, and the ``CLAUDE.md`` and rules files. **The rest stays: the two short
lines, the account's e-mail address, the tokens line when there is one, and the hooks of
a** ``cwd`` **you pass.** No switch that removes the address from a call on the stored
login was found. Where it must not be there, use an API model. An agent run (below) gets
the same additions.

A run that needs tools is :func:`claude_cli_agent`: the same CLI with a set of tools you
name (the tools of MCP servers you pass, built-in tools only on request), limits on
turns, spend and time, and the tool list the run really had, which can be checked
before the prompt is sent::

    >>> run = claude_cli_agent(  # doctest: +SKIP
    ...     "Summarise today's notes.",
    ...     model="claude-cli/sonnet",
    ...     mcp_servers={"notes": {"command": "python", "args": ["notes_server.py"]}},
    ...     expect_tools=["mcp__notes__search", "mcp__notes__save_summary"],
    ... )
    >>> run.text, run.num_turns, run.cost_usd  # doctest: +SKIP
"""

from __future__ import annotations

import json
import os
import queue
import re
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

#: Environment variables removed from the ``claude`` child: each sends the call somewhere
#: other than the signed-in plan (another endpoint, a cloud provider's Claude, a gateway)
#: or bills another credential. :data:`OFF_PLAN_PATTERN` catches the ones named like them.
#: Being on the CLI's own list of secrets is not enough to be here: that list also holds
#: what carries the plan (``CLAUDE_CODE_OAUTH_TOKEN_FILE_DESCRIPTOR``), a self-hosted
#: runner's model socket and its agent proxy's token (``CLAUDE_CODE_RUNNER_MODEL_SOCKET``,
#: ``AGENT_PROXY_AUTH_TOKEN``: the model transport a self-hosted runner offers only to its
#: own sessions, behind a session token; ``--nested-model-access``: "the runner opens a
#: private socket for each session and puts the session's model credential on the model
#: calls", which is how a ``claude -p`` a session starts reaches the model; kept, #140).
#:
#: Also kept (#140): ``CLAUDE_CODE_ORGANIZATION_UUID`` overrides the organization sent as
#: ``x-organization-uuid`` on cloud-session, trigger, remote-control and GitHub-app calls
#: (Claude Code 2.1.112's source), never on a model call; ``CLAUDE_RUNNER_API_BASE_URL``, whose only use visible in 2.1.354's messages is
#: commit signing (``/sign-commit``). The 2.1.354 binary keeps each string once, so a name's
#: reads cannot be counted there: recheck these when the CLI changes, and a name found to
#: route goes here, with a literal test.
ROUTING_VARS = frozenset(
    {
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_BEDROCK_BASE_URL",
        "ANTHROPIC_BEDROCK_MANTLE_BASE_URL",
        "ANTHROPIC_VERTEX_BASE_URL",
        "ANTHROPIC_FOUNDRY_BASE_URL",
        "ANTHROPIC_AWS_BASE_URL",
        "ANTHROPIC_FOUNDRY_RESOURCE",
        "ANTHROPIC_FOUNDRY_API_KEY",
        "ANTHROPIC_FOUNDRY_AUTH_TOKEN",
        "ANTHROPIC_AWS_API_KEY",
        "ANTHROPIC_UNIX_SOCKET",
        "ANTHROPIC_IDENTITY_TOKEN",
        "ANTHROPIC_IDENTITY_TOKEN_FILE",
        "ANTHROPIC_FEDERATION_RULE_ID",
        # the other half of workload identity federation ("Workload identity federation is
        # configured in this environment (ANTHROPIC_FEDERATION_RULE_ID and
        # ANTHROPIC_ORGANIZATION_ID), and it takes precedence over the default profile";
        # an oidc_federation profile also takes it from here): a sign-in off the plan (#140)
        "ANTHROPIC_ORGANIZATION_ID",
        # an API endpoint after ANTHROPIC_BASE_URL (2.1.112: `ANTHROPIC_BASE_URL ||
        # CLAUDE_CODE_API_BASE_URL || "https://api.anthropic.com"`, for the Files API, sent
        # with the plan's token): with ANTHROPIC_BASE_URL dropped it would be the first (#140)
        "CLAUDE_CODE_API_BASE_URL",
        # a bearer credential on the CLI's list of secrets, beside the gateway and host-auth
        # credentials; what it reaches is not established, and a plan login never needs it
        # (#140)
        "CLAUDE_CODE_HFI_BEARER_TOKEN",
        "ANTHROPIC_PROFILE",
        "AWS_BEARER_TOKEN_BEDROCK",
        "CLAUDE_CODE_API_KEY_FILE_DESCRIPTOR",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
        "CLAUDE_CODE_USE_FOUNDRY",
        "CLAUDE_CODE_USE_GATEWAY",
        "CLAUDE_CODE_USE_MANTLE",
        "CLAUDE_CODE_USE_ANTHROPIC_AWS",
        "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD",
        "CLAUDE_CODE_SKIP_BEDROCK_AUTH",
        "CLAUDE_CODE_SKIP_VERTEX_AUTH",
        "CLAUDE_CODE_SKIP_FOUNDRY_AUTH",
        # a customer gateway's credential, used under CLAUDE_CODE_USE_GATEWAY: a second
        # line when that switch is in the environment (dropped by name and by the pattern),
        # the first when a settings file or managed settings set it, out of plan_env's reach
        "CLAUDE_CODE_GATEWAY_TOKEN_FILE_DESCRIPTOR",
        "CLAUDE_CODE_HOST_GATEWAY_KEY_HELPER",
        # an `ant` profile (it may take precedence, #138, and carries an endpoint and a
        # credential)
        "ANTHROPIC_CONFIG_DIR",
        # headers can carry an `x-api-key` or `authorization` of their own
        "ANTHROPIC_CUSTOM_HEADERS",
    }
)

#: Names shaped like a provider switch, an endpoint or an API credential, so a provider
#: the CLI adds later is dropped too: ``CLAUDE_CODE_USE_*``, and ``ANTHROPIC_*`` ending in
#: ``BASE_URL``, ``API_KEY`` or ``AUTH_TOKEN``.
OFF_PLAN_PATTERN = re.compile(
    r"CLAUDE_CODE_USE_\w+|ANTHROPIC_(?:\w+_)?(?:BASE_URL|API_KEY|AUTH_TOKEN)"
)

#: Names the pattern matches that move nothing off the plan (feature toggles): kept.
#: Checked against the ``CLAUDE_CODE_USE_*`` names of Claude Code 2.1.353.
PLAN_SAFE_VARS = frozenset(
    {
        "CLAUDE_CODE_USE_POWERSHELL_TOOL",
        "CLAUDE_CODE_USE_COWORK_PLUGINS",
        "CLAUDE_CODE_USE_NATIVE_FILE_SEARCH",
        "CLAUDE_CODE_USE_CCR_V2",
    }
)

#: Every variable :func:`plan_env` removes by name (it also removes
#: :data:`OFF_PLAN_PATTERN`'s). ``CLAUDE_CODE_OAUTH_TOKEN`` is a plan token: kept.
OFF_PLAN_VARS = _API_CREDENTIAL_VARS | ROUTING_VARS


def is_off_plan_var(name: str) -> bool:
    """Whether :func:`plan_env` removes the variable ``name``.

    >>> [is_off_plan_var(n) for n in ("ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_NEWCLOUD",
    ...  "ANTHROPIC_NEW_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "PATH")]
    [True, True, True, False, False]
    """
    name = name.upper()  # Windows reads environment names in any case
    if name in PLAN_SAFE_VARS:
        return False
    return name in OFF_PLAN_VARS or bool(OFF_PLAN_PATTERN.fullmatch(name))


def plan_env(env: Optional[Mapping[str, str]] = None) -> dict[str, str]:
    """``env`` (default: this process's environment) without the variables that bill an API
    key or route the call elsewhere (:func:`is_off_plan_var`): the environment in which
    ``claude`` bills the signed-in plan.

    Not covered: a routing ``env`` block in a settings file (:func:`claude_cli_complete`
    reads only a fresh private folder's, empty, project settings; an agent run reads the
    settings you pass it), and an active ``ant`` profile under ``~/.config/anthropic/``,
    which the CLI reads with no variable set (dropping ``ANTHROPIC_CONFIG_DIR`` does not
    stop that). :func:`claude_cli_login` is the check for those, as far as ``claude auth
    status`` reports them: whether an active profile wins over a claude.ai login, and is
    then reported, is not established yet. Names are compared in upper case, as Windows
    reads them.

    >>> plan_env({"PATH": "/bin", "ANTHROPIC_BASE_URL": "https://x", "ANTHROPIC_API_KEY": "k"})
    {'PATH': '/bin'}
    """
    return {
        k: v
        for k, v in (os.environ if env is None else env).items()
        if not is_off_plan_var(k)
    }


#: The ``authMethod`` values of ``claude auth status`` that bill the plan: the claude.ai
#: login, and the long-lived plan token (``CLAUDE_CODE_OAUTH_TOKEN``, from ``claude
#: setup-token``).
PLAN_AUTH_METHODS = ("claude.ai", "oauth_token")


def _executable(claude: str) -> str:
    """``claude`` as the child process can find it: a name stays a name (looked up on the
    PATH), a path becomes absolute, since the CLI is started in another folder.

    >>> _executable("claude")
    'claude'
    >>> os.path.isabs(_executable(os.path.join("bin", "claude")))
    True
    """
    claude = os.path.expanduser(claude)
    if not os.path.dirname(claude):
        return claude
    return os.path.join(os.getcwd(), claude)  # not abspath: ".." may follow a symlink


#: How much of what the CLI said goes into an error, and the shortest run of characters
#: that counts as a quote of what was sent.
_SAID_CHARS, _QUOTE_CHARS = 300, 12


def _texts_in(args: Iterable[Any]) -> list[str]:
    """The system prompts among the CLI arguments ``args``, for :func:`_said`.

    >>> _texts_in(["--append-system-prompt", "Be brief.", "--mcp-config", "x.json"])
    ['Be brief.']
    >>> _texts_in(["--system-prompt=Be kind."])
    ['Be kind.']
    """
    args = [str(arg) for arg in args]
    texts = []
    for flag in ("--system-prompt", "--append-system-prompt"):
        texts += [text for name, text in zip(args, args[1:]) if name == flag]
        texts += [a[len(flag) + 1 :] for a in args if a.startswith(f"{flag}=")]
    return texts


def _said(text: Any, *sent: Optional[str], last: bool = False) -> str:
    """What the CLI said, for an error message: its first (or ``last``) characters, without
    the runs of :data:`_QUOTE_CHARS` characters or more that quote what was ``sent`` to it.
    A shorter quote, or a reworded one, stays.

    >>> _said("Bad request: my long private text. Try again", "This is my long private text.")
    'Bad request:[...] Try again'
    >>> _said("unknown option '--foo'", "hi")
    "unknown option '--foo'"
    """
    text = str(text)
    text = text[-10 * _SAID_CHARS :] if last else text[: 10 * _SAID_CHARS]
    n = _QUOTE_CHARS
    starts: dict[str, list[int]] = {}
    for i in range(len(text) - n + 1):
        starts.setdefault(text[i : i + n], []).append(i)
    quoted = [False] * len(text)
    for source in filter(None, sent):
        in_json = (json.dumps(source, ensure_ascii=a)[1:-1] for a in (True, False))
        for form in {source, *in_json, repr(source)[1:-1]}:
            for i in range(len(form) - n + 1):
                for at in starts.pop(form[i : i + n], ()):  # marked once is enough
                    quoted[at : at + n] = [True] * n
    out = []
    for i, char in enumerate(text):
        if not quoted[i]:
            out.append(char)
        elif i == 0 or not quoted[i - 1]:
            out.append("[...]")
    said = "".join(out)
    return said[-_SAID_CHARS:] if last else said[:_SAID_CHARS]


def claude_cli_login(
    *,
    claude: str = "claude",
    runner: Optional[Callable[..., Any]] = None,
    env: Optional[Mapping[str, str]] = None,
    timeout: float = 60,
) -> dict:
    """The login ``claude`` uses in :func:`plan_env`: ``{"method": ..., "plan": ...}``.

    Runs ``claude auth status --json`` in :func:`plan_env` and in a fresh private folder.
    It reads the user's settings files, which :func:`claude_cli_complete` does not (it
    reads project settings only), so a routing ``env`` block there makes this refuse a
    login the call itself would use (it fails safe). It raises ``RuntimeError`` unless it reports a
    signed-in plan login (:data:`PLAN_AUTH_METHODS`) to Anthropic itself (``apiProvider``
    ``firstParty`` when it says), so a caller that must stay on the plan can check before
    its first call (a plan token is reported as present, not checked as valid). A
    console API login, a cloud provider, no login, a missing ``claude``
    or one that does not answer within ``timeout`` are all refused. ``plan`` is the
    subscription type when the CLI says it (not for a plan token), else ``None``. Never
    returns the login itself. ``claude`` names the CLI to ask: a command on the PATH, or a
    path. ``runner`` is the ``subprocess.run`` seam.
    """
    try:
        with tempfile.TemporaryDirectory(prefix="aix-claude-cli-") as neutral:
            proc = (runner or subprocess.run)(
                [_executable(claude), "auth", "status", "--json"],
                capture_output=True,
                text=True,
                env=plan_env(env),
                cwd=neutral,
                timeout=timeout,
            )
    except FileNotFoundError:
        raise RuntimeError(
            f"`{claude}` was not found: install the Claude Code CLI from "
            f"{CLAUDE_CLI_INSTALL_URL}"
        ) from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"`{claude} auth status` did not answer within {timeout}s"
        ) from None
    try:
        status = json.loads(proc.stdout or "{}")
    except ValueError:
        status = {}
    if not isinstance(status, dict):
        status = {}
    # an older CLI does not say the provider: the method alone decides then
    method, provider = status.get("authMethod"), status.get("apiProvider", "firstParty")
    if (
        status.get("loggedIn") is not True
        or method not in PLAN_AUTH_METHODS
        or provider != "firstParty"
    ):
        raise RuntimeError(
            "claude is not signed in to a Claude plan "
            f"(logged in: {status.get('loggedIn')!r}, method: {method!r}, "
            f"provider: {provider!r}); run `claude auth login`"
        )
    plan = status.get("subscriptionType")
    return {"method": method, "plan": plan if isinstance(plan, str) else None}


#: What ``cli_context=False`` sets in the ``claude`` child: the CLI's own switches for the
#: environment block, the day's date and the ``CLAUDE.md`` files. The first two are not in
#: its documentation; each was checked on the requests of Claude Code 2.1.358. A CLI that
#: does not know one ignores it, so recheck them when the CLI changes.
NO_CONTEXT_ENV = {
    "CLAUDE_CODE_DISABLE_ENVIRONMENT_INFO": "1",
    "CLAUDE_CODE_DISABLE_CURRENT_DATE": "1",
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
}


#: ``chat``/``complete`` arguments the CLI cannot honour: refused, not dropped.
UNSUPPORTED_PARAMS = (
    "temperature",
    "max_tokens",
    "seed",
    "response_format",
    "response_schema",
)


#: The values ``claude --effort`` accepts (the CLI's reasoning-budget levels).
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


def _effort_args(effort: Optional[str]) -> list[str]:
    """``["--effort", level]`` for a valid ``effort``, ``[]`` for ``None``.

    Raises ``ValueError`` (before any subprocess starts) for any other value.

    >>> _effort_args(None), _effort_args("high")
    ([], ['--effort', 'high'])
    >>> _effort_args("huge")
    Traceback (most recent call last):
      ...
    ValueError: effort must be one of low, medium, high, xhigh, max (or None), not 'huge'
    """
    if effort is None:
        return []
    if not isinstance(effort, str) or effort not in EFFORT_LEVELS:
        raise ValueError(
            f"effort must be one of {', '.join(EFFORT_LEVELS)} (or None), not {effort!r}"
        )
    return ["--effort", EFFORT_LEVELS[EFFORT_LEVELS.index(effort)]]  # the plain str


def is_claude_cli_model(model: Optional[str]) -> bool:
    """Whether ``model`` names this backend.

    >>> is_claude_cli_model("claude-cli/haiku"), is_claude_cli_model("gpt-4o")
    (True, False)
    """
    return isinstance(model, str) and model.startswith(CLAUDE_CLI_PREFIX)


def check_claude_cli(*, claude: str = "claude") -> bool:
    """Raise ``RuntimeError`` with an install hint when ``claude`` (a command on the PATH,
    or a path) is not there to run."""
    if shutil.which(_executable(claude)) is None:
        where = "at that path" if os.path.dirname(claude) else "on your PATH"
        raise RuntimeError(
            f"The `claude-cli/` models need the Claude Code CLI (`{claude}`) {where}. "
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
    effort: Optional[str] = None,
    cli_context: Optional[bool] = True,
    claude: str = "claude",
    runner: Optional[Callable[..., Any]] = None,
):
    """Run ``messages`` through ``claude -p`` and return an :class:`aix.chat.Completion`.

    ``model`` is ``"claude-cli/<name>"`` (``haiku``, ``sonnet``, ``opus`` or a full id).
    ``effort`` (``low``, ``medium``, ``high``, ``xhigh`` or ``max``) sets the model's
    reasoning budget through ``--effort``; any other value raises ``ValueError`` before
    the CLI starts. ``cli_context=False`` leaves out what the CLI adds to the messages, as
    far as it can: not the account's e-mail address (the module's docstring lists what is
    added and what stays); ``None`` is the default, ``True``. ``claude`` names the CLI to
    run, as in :func:`claude_cli_login`: give
    both the same one (and the login check no ``env`` of its own), so that the login
    checked is the login used. ``runner`` is the
    ``subprocess.run`` seam (default: looked up at call time).

    A CLI error
    (``is_error``, or a ``terminal_reason`` other than ``completed``) raises ``RuntimeError``.
    One that takes longer than ``timeout`` raises ``subprocess.TimeoutExpired``, without
    what it had written.
    """
    from aix.chat import Completion, Usage

    name = model[len(CLAUDE_CLI_PREFIX) :]
    if not name or name.startswith("-") or any(c.isspace() for c in name):
        raise ValueError(
            f"Not a claude-cli/ model name: {name!r} (e.g. 'haiku', 'opus')"
        )
    effort_args = _effort_args(effort)
    extra_args = list(extra_args)
    if effort_args and "--effort" in extra_args:
        raise ValueError("Pass the effort once: `effort=`, not also in `extra_args`.")
    system, stdin = _split_messages(messages)
    sent = [stdin, system, *_texts_in(extra_args)]
    argv = [
        _executable(claude), "-p", "--model", name, "--output-format", "json",
        "--no-session-persistence", "--tools", "", "--strict-mcp-config",
        "--disable-slash-commands", "--setting-sources", "project",
        *effort_args, *extra_args,
    ]  # fmt: skip
    # A credential would bill the API, a routing variable send the call elsewhere.
    env = plan_env()
    bare = cli_context is not None and not cli_context
    if bare:
        env.update(NO_CONTEXT_ENV)
    given = {str(arg).partition("=")[0] for arg in extra_args}
    own_prompt = given & {"--system-prompt", "--system-prompt-file"}
    if system or (bare and not own_prompt):
        argv += ["--system-prompt", system]  # an empty one leaves out the CLI's default
    # A fresh private folder, not the shared temp dir: with --setting-sources project,
    # a .claude/settings.json someone planted there would be loaded (#91).
    with tempfile.TemporaryDirectory(prefix="aix-claude-cli-") as neutral:
        try:
            proc = (runner or subprocess.run)(
                argv,
                input=stdin,
                capture_output=True,
                text=True,
                env=env,
                cwd=cwd or neutral,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as e:  # its message is the whole command line
            raise subprocess.TimeoutExpired(argv[:4], e.timeout) from None
    try:
        data = json.loads(proc.stdout)
    except (TypeError, ValueError):
        raise RuntimeError(
            f"`claude -p` returned no JSON (exit {proc.returncode}): "
            f"{_said(proc.stderr or proc.stdout or '', *sent)!r}"
        ) from None
    if data.get("is_error") or data.get("terminal_reason") not in (None, "completed"):
        raise RuntimeError(
            f"{model}: {data.get('terminal_reason')} "
            f"{_said(data.get('result'), *sent)!r}"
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


@dataclass(frozen=True)
class AgentRun:
    """What one :func:`claude_cli_agent` run did.

    ``tools`` is every tool the CLI reported for the run (MCP tools and built-in ones);
    ``tool_calls`` the calls the model made for the prompt, in order
    (``{"name", "input"}``); ``num_turns`` and ``usage`` (token counts) are the
    prompt's; ``cost_usd`` is what the CLI estimates for the whole process at list
    price (notional on a subscription), the check's first message included; ``raw`` is
    the final result event (empty when the run was stopped before one); ``session_id``
    is the CLI's id for the run (the same in every event).
    """

    text: str = ""
    tools: tuple[str, ...] = ()
    tool_calls: tuple[dict, ...] = ()
    num_turns: int = 0
    cost_usd: float = 0.0
    usage: Mapping[str, Any] = field(default_factory=dict)
    duration_s: float = 0.0
    permission_denials: tuple = ()
    raw: Mapping[str, Any] = field(default_factory=dict)
    session_id: str = ""


class AgentStopped(RuntimeError):
    """The run ended without completing: a limit, a CLI error, a lost process.

    ``reason`` says which (``timeout``, ``max_turns``, ``budget_exhausted``, ``callback``
    when ``on_tool_call`` raised, the CLI's own word otherwise); ``run`` is what had happened by then, tool calls included, so
    a caller can tell what the agent already did.
    """

    def __init__(self, message: str, *, reason: str, run: AgentRun):
        super().__init__(message)
        self.reason, self.run = reason, run


class AgentTimeout(AgentStopped, TimeoutError):
    """The run did not finish within ``timeout`` seconds; it was killed."""


class ToolListError(RuntimeError):
    """A checked run's tools are not the expected ones; the run was stopped.

    ``prompt_sent`` is ``False`` when the difference was found before the caller's
    prompt was written (the usual case), ``True`` when the tool list changed after it.
    """

    def __init__(self, message: str, *, prompt_sent: bool, tools: tuple[str, ...]):
        super().__init__(message)
        self.prompt_sent, self.tools = prompt_sent, tools


def _agent_argv(
    name: str,
    *,
    system: Optional[str],
    mcp_config: Optional[str],
    builtin_tools: Iterable[str],
    allowed_tools: Iterable[str],
    max_turns: int,
    max_budget_usd: Optional[float],
    effort: Optional[str] = None,
    append_system: Optional[str] = None,
    settings: Optional[str] = None,
) -> list[str]:
    argv = [
        "claude", "-p", "--model", name,
        "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
        "--no-session-persistence", "--strict-mcp-config", "--disable-slash-commands",
        "--setting-sources", "project", "--permission-mode", "dontAsk",
        "--permission-prompts", "none", "--tools", ",".join(builtin_tools),
        # A backstop: connectors of the signed-in account are never part of a run.
        "--disallowedTools", "mcp__claude_ai_*",
        "--max-turns", str(max_turns),
    ]  # fmt: skip
    allowed = list(allowed_tools)
    if allowed:
        argv += ["--allowedTools", *allowed]
    if mcp_config:
        argv += ["--mcp-config", mcp_config]
    if max_budget_usd is not None:
        argv += ["--max-budget-usd", str(max_budget_usd)]
    argv += _effort_args(effort)
    if system:
        argv += ["--system-prompt", system]
    if append_system:
        argv += ["--append-system-prompt", append_system]
    if settings:
        argv += ["--settings", settings]
    return argv


def _kill(proc: Any) -> None:
    """Stop the CLI and what it started (its MCP servers share its process group), and
    reap it. Where there are no process groups (Windows) only the CLI itself is killed."""
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (OSError, AttributeError, TypeError):
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _stop_reason(event: Mapping[str, Any]) -> Optional[str]:
    """Why a result event is not a completed run, or ``None`` when it is one."""
    reason = event.get("terminal_reason")
    if event.get("is_error") or reason not in (None, "completed"):
        return str(reason or event.get("subtype") or "error")
    return None


@dataclass
class _Stream:
    """What a run's stream-json events have said so far (shared by a live run and
    :func:`read_agent_stream`)."""

    on_tool_call: Optional[Callable[[dict], None]] = None
    live: bool = True
    started: float = field(default_factory=time.monotonic)
    tools: list = field(default_factory=list)
    calls: list = field(default_factory=list)
    cost: float = 0.0
    session_id: str = ""

    def take(self, event: Mapping[str, Any]) -> Optional[str]:
        """Read one event; its kind: ``init`` (a tool list was reported), ``result``, or ``None``."""
        self.session_id = str(event.get("session_id") or self.session_id)
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            reported = event.get("tools")
            if isinstance(reported, list):
                self.tools[:] = [str(t) for t in reported]
                return "init"
        elif kind == "assistant":
            for part in (event.get("message") or {}).get("content") or []:
                if isinstance(part, dict) and part.get("type") == "tool_use":
                    call = {"name": part.get("name"), "input": part.get("input")}
                    self.calls.append(call)
                    if self.on_tool_call is not None:
                        try:
                            self.on_tool_call(dict(call))
                        except AgentStopped:
                            raise
                        except Exception as error:
                            raise AgentStopped(
                                f"on_tool_call raised {error!r}"
                                + ("; the run was stopped" if self.live else ""),
                                reason="callback", run=self.run(),
                            ) from error  # fmt: skip
        elif kind == "result":
            self.cost = float(event.get("total_cost_usd") or self.cost)
            return "result"
        return None

    def run(self, event: Optional[Mapping[str, Any]] = None) -> AgentRun:
        event = event or {}
        duration = (
            time.monotonic() - self.started
            if self.live
            else float(event.get("duration_ms") or 0) / 1000
        )
        return AgentRun(
            text=str(event.get("result") or ""),
            tools=tuple(self.tools),
            tool_calls=tuple(self.calls),
            num_turns=int(event.get("num_turns") or 0),
            cost_usd=float(event.get("total_cost_usd") or self.cost),
            usage=dict(event.get("usage") or {}),
            duration_s=round(duration, 3),
            permission_denials=tuple(event.get("permission_denials") or ()),
            raw=dict(event),
            session_id=self.session_id,
        )


def _stop_detail(event: Mapping[str, Any]) -> str:
    """What the CLI says of a run that stopped, in its own words."""
    detail = event.get("result") or event.get("errors") or event.get("subtype")
    return "; ".join(map(str, detail)) if isinstance(detail, list) else str(detail)


def _cli_name(model: str) -> str:
    """The CLI's model name in ``claude-cli/<name>``; a flag-shaped or empty one is refused."""
    if not is_claude_cli_model(model):
        raise ValueError(
            f"Not a claude-cli/ model: {model!r} (e.g. 'claude-cli/sonnet')"
        )
    name = model[len(CLAUDE_CLI_PREFIX) :]
    if not name or name.startswith("-") or any(c.isspace() for c in name):
        raise ValueError(
            f"Not a claude-cli/ model name: {name!r} (e.g. 'haiku', 'opus')"
        )
    return name


def _agent_env(env: Optional[Mapping[str, str]]) -> dict[str, str]:
    """The environment of an agent run: :func:`plan_env` of ``env`` (default: this
    process's), with the signed-in account's connectors turned off."""
    child_env = plan_env(env)
    child_env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
    return child_env


def _agent_executable(claude: str, env: Optional[Mapping[str, str]]) -> str:
    """The first word of an agent run's command. With ``env`` given, ``claude`` is found
    here: ``Popen`` would look on the PATH of ``env``, not of this process. It is a full
    path then, also where the PATH has a relative entry: the CLI runs in another folder."""
    executable = _executable(claude)
    found = None if env is None else shutil.which(executable)
    if found is None:
        return executable
    rooted = os.path.splitdrive(found)[1][:1] in ("/", os.sep)
    return found if rooted else os.path.join(os.getcwd(), found)


def agent_message(text: str) -> str:
    """One user message as a line of the CLI's ``stream-json`` input: what an agent run
    reads on stdin, so a prompt starting with ``-`` is never read as a flag."""
    message = {"type": "user", "message": {"role": "user", "content": text}}
    return json.dumps(message) + "\n"


def claude_cli_agent_command(
    *,
    model: str,
    system: Optional[str] = None,
    append_system: Optional[str] = None,
    settings: Optional[str] = None,
    mcp_config: Optional[str] = None,
    builtin_tools: Iterable[str] = (),
    allowed_tools: Optional[Iterable[str]] = None,
    max_turns: int = DFLT_AGENT_MAX_TURNS,
    max_budget_usd: Optional[float] = None,
    effort: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    claude: str = "claude",
) -> tuple[list[str], dict[str, str]]:
    """The ``argv`` and environment of an agent run, for a caller that starts the process
    itself: detached, with stdin and stdout on files, in a folder of its choosing.

    The same command :func:`claude_cli_agent` runs, with the same isolation flags; the
    tool-list check, the limits on time and the cleanup are then the caller's. Feed the
    prompt on stdin as :func:`agent_message` lines (``--input-format stream-json``),
    read stdout with :func:`read_agent_stream`. ``mcp_config`` is the path of a file
    holding ``{"mcpServers": {...}}``; ``allowed_tools`` are the permission rules
    (default: the ``builtin_tools``; list the servers' tools, e.g. ``mcp__notes__*``, or
    every call to them is denied without a word). ``settings`` (a settings file's path, or its JSON) is
    passed through ``--settings``, for permission rules and a sandbox kept outside the
    call; ``append_system`` is added to the CLI's system prompt, where ``system``
    replaces it. Run it in an empty folder: ``--setting-sources project`` loads the
    settings, hooks and ``CLAUDE.md`` of the folder it runs in. ``settings`` and the folder
    lift the isolation as far as they say (see :func:`claude_cli_agent`). ``claude`` names
    the CLI to run, as in :func:`claude_cli_login`. With ``env``
    given, it is looked up on this process's ``PATH``, as the agent run does.

    >>> argv, env = claude_cli_agent_command(model="claude-cli/haiku", env={"PATH": "/bin"})
    >>> os.path.basename(argv[0]), argv[1:4], env["ENABLE_CLAUDEAI_MCP_SERVERS"]
    ('claude', ['-p', '--model', 'haiku'], 'false')
    """
    name = _cli_name(model)
    if int(max_turns) < 1:  # the CLI reads 0 as "no limit"
        raise ValueError(f"max_turns must be at least 1, not {max_turns!r}")
    builtin_tools = list(builtin_tools)
    argv = _agent_argv(
        name, system=system, mcp_config=mcp_config, builtin_tools=builtin_tools,
        allowed_tools=builtin_tools if allowed_tools is None else allowed_tools,
        max_turns=int(max_turns), max_budget_usd=max_budget_usd, effort=effort,
        append_system=append_system, settings=settings,
    )  # fmt: skip
    argv[0] = _agent_executable(claude, env)
    return argv, _agent_env(env)


def read_agent_stream(
    lines: Iterable[str],
    *,
    messages: int = 1,
    on_tool_call: Optional[Callable[[dict], None]] = None,
) -> AgentRun:
    """What the ``stream-json`` output of an agent run says (a file a detached run wrote,
    read while it runs or after): tool list, tool calls, session id and, once the run has
    ended, its result. A stream with no result yet gives what happened so far (``raw``
    empty); a result that is not a completed run raises :class:`AgentStopped`.
    ``on_tool_call`` is called with each tool call (``{"name", "input"}``) as it is read.
    The error of a stopped run says what the CLI said, which may quote the prompt.
    ``messages`` is how many user messages the run was fed: the CLI ends each with a result,
    so the run has ended at the ``messages``-th; the tool calls reported are those of the
    last message, as in a checked run. A stop at an earlier message ends the read too (the
    process, fed every message at once, may still be running the next one).

    >>> lines = [
    ...     '{"type": "system", "subtype": "init", "session_id": "s1", "tools": ["Read"]}',
    ...     '{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {}}]}}',
    ...     '{"type": "result", "result": "done", "num_turns": 2, "terminal_reason": "completed"}',
    ... ]
    >>> run = read_agent_stream(lines)
    >>> run.text, run.session_id, [c["name"] for c in run.tool_calls]
    ('done', 's1', ['Read'])
    """
    messages = int(messages)
    if messages < 1:
        raise ValueError(f"messages must be at least 1, not {messages!r}")
    stream = _Stream(on_tool_call=on_tool_call, live=False)
    last: Optional[dict] = None
    results = 0
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue  # a partial last line, or the CLI's own noise
        if not isinstance(event, dict):
            continue
        if stream.take(event) == "result":
            results += 1
            # the end, or a stop at an earlier message (the process may still be running)
            if results >= messages or _stop_reason(event):
                last = event
                break
            stream.calls.clear()  # an earlier message's calls: not this run's answer
    if last is None:
        return stream.run()
    reason = _stop_reason(last)
    if reason:
        detail = _stop_detail(last)
        raise AgentStopped(
            f"the run stopped ({reason}): {str(detail)[:200]}",
            reason=reason, run=stream.run(last),
        )  # fmt: skip
    return stream.run(last)


def claude_cli_agent(
    prompt: str,
    *,
    model: str,
    system: Optional[str] = None,
    mcp_servers: Optional[Mapping[str, Mapping[str, Any]]] = None,
    builtin_tools: Iterable[str] = (),
    allowed_tools: Optional[Iterable[str]] = None,
    expect_tools: Optional[Iterable[str]] = None,
    max_turns: int = DFLT_AGENT_MAX_TURNS,
    max_budget_usd: Optional[float] = None,
    timeout: float = 600,
    env: Optional[Mapping[str, str]] = None,
    effort: Optional[str] = None,
    append_system: Optional[str] = None,
    settings: Optional[str] = None,
    cwd: Optional[str] = None,
    on_tool_call: Optional[Callable[[dict], None]] = None,
    claude: str = "claude",
    popen: Optional[Callable[..., Any]] = None,
) -> AgentRun:
    """Run ``prompt`` as an agent through ``claude -p``, with only the tools you name.

    ``model`` is ``"claude-cli/<name>"``. The run gets the tools of ``mcp_servers``
    (``{name: {"command", "args", "env"}}``, the ``mcpServers`` table of an MCP config)
    and the ``builtin_tools`` you list (none by default: no shell, no file access, no
    web). It runs in a fresh private folder, and nothing else is loaded: no user
    settings, hooks, plugins, slash commands or MCP servers configured elsewhere, and
    no connector of the signed-in account (``settings`` and ``cwd``, below, can lift
    part of this). ``allowed_tools`` are the permission rules
    (default: ``expect_tools`` when given, else every tool of each server and each
    built-in tool listed); a call outside them is denied, never asked about, and
    reported in ``permission_denials``.

    ``expect_tools`` makes the run **checked**: a first message that carries nothing of
    yours is sent, the tool list the CLI reports is compared with ``expect_tools``, and
    only when they are the same set is ``prompt`` sent. A different list, or no list
    at all, stops the run with :class:`ToolListError`. Use it when the prompt holds text
    you do not trust. The servers' own code is yours to trust: the check covers which
    tools the model can call, not what a tool does.

    Limits: ``max_turns`` (per message), ``max_budget_usd`` (the CLI's own estimate, for
    the whole process) and ``timeout`` seconds for the whole run. A run that does not
    complete raises :class:`AgentStopped` (:class:`AgentTimeout` for the time limit,
    after the CLI and its servers are killed), which carries what the run had done.

    ``env`` is the environment ``claude`` runs in (default: this process's, without
    the API credential variables). **The MCP servers inherit ``claude``'s environment**,
    on top of the ``env`` of their own entry in ``mcp_servers``, so by default a server
    sees every variable of the caller. Pass a mapping to give ``claude`` (and so its
    servers) only that. A signed-in ``claude`` was measured to need ``HOME``, ``USER``,
    ``LOGNAME``, ``PATH``, ``TMPDIR``, ``LANG``, ``SHELL`` and ``TERM`` (and
    ``CLAUDE_CONFIG_DIR`` when set) on macOS; ``HOME`` and ``PATH`` are the minimum to
    try elsewhere. The CLI itself is found on this process's ``PATH``: ``claude`` names it
    (a command, or a path), as in :func:`claude_cli_login`. The API credential
    variables are removed from it too, and ``ENABLE_CLAUDEAI_MCP_SERVERS=false`` is
    added, whatever you pass.

    ``effort`` (``low``, ``medium``, ``high``, ``xhigh``, ``max``) sets the reasoning
    budget through ``--effort``; another value raises ``ValueError`` before any process
    starts.

    ``append_system`` is added to the CLI's own system prompt (``system`` replaces it).
    ``settings`` (a settings file's path, or its JSON) is passed through ``--settings``,
    for permission rules and a sandbox kept outside the call, and ``cwd`` is the folder
    the run works in (default: an empty private one). **Both lift the isolation as far as
    they say**: a settings file, or the ``.claude/settings.json`` of ``cwd`` (loaded by
    ``--setting-sources project``, with its ``CLAUDE.md``), can add hooks that run
    commands, an ``env`` block (API keys included), an ``apiKeyHelper``, and permission
    rules wider than ``allowed_tools``, and their hooks see the prompt. What holds whatever
    they say: the ``--tools`` list of built-in tools, and the ``expect_tools`` check, which
    catches any tool added, MCP servers and connectors included.

    ``on_tool_call`` is called with each tool call (``{"name", "input"}``) as it arrives,
    on the calling thread (not during a checked run's first message). An exception it
    raises stops the run with :class:`AgentStopped` (reason ``callback``; an
    :class:`AgentStopped` it raises passes through unchanged); the time it takes is not
    bounded by ``timeout``.
    ``session_id`` in the result is the CLI's id for the run. For a run that outlives
    its starter, build the command with :func:`claude_cli_agent_command` and read its
    output with :func:`read_agent_stream`.

    ``popen`` is the ``subprocess.Popen`` seam.
    """
    name = _cli_name(model)
    if int(max_turns) < 1:  # the CLI reads 0 as "no limit"
        raise ValueError(f"max_turns must be at least 1, not {max_turns!r}")
    _effort_args(effort)  # fail before anything starts
    builtin_tools = list(builtin_tools)
    servers = dict(mcp_servers or {})
    expected = None if expect_tools is None else set(expect_tools)
    if allowed_tools is None:
        allowed_tools = (
            sorted(expected)
            if expected is not None
            else [f"mcp__{server}__*" for server in servers] + builtin_tools
        )
    # The signed-in account's connectors (mail, chat...) stay out of an agent run.
    child_env = _agent_env(env)
    stream = _Stream(on_tool_call=on_tool_call)
    deadline = stream.started + timeout
    seen_tools, calls, so_far = stream.tools, stream.calls, stream.run

    with tempfile.TemporaryDirectory(prefix="aix-claude-cli-") as neutral:
        config_path = None
        if servers:
            config_path = os.path.join(neutral, "mcp.json")
            with open(config_path, "w", encoding="utf-8") as f:
                json.dump({"mcpServers": servers}, f)
        # By default the working directory is an empty folder of its own, so that
        # ``--setting-sources project`` finds no settings, hooks or MCP config in it.
        workdir = cwd
        if workdir is None:
            workdir = os.path.join(neutral, "cwd")
            os.makedirs(workdir)
        argv = _agent_argv(
            name, system=system, mcp_config=config_path, builtin_tools=builtin_tools,
            allowed_tools=allowed_tools, max_turns=int(max_turns),
            max_budget_usd=max_budget_usd, effort=effort,
            append_system=append_system, settings=settings,
        )  # fmt: skip
        argv[0] = _agent_executable(claude, env)
        with open(
            os.path.join(neutral, "stderr.txt"), "w+", encoding="utf-8"
        ) as errors:
            proc = (popen or subprocess.Popen)(
                argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                text=True, encoding="utf-8", errors="replace", env=child_env, cwd=workdir,
                start_new_session=True,
            )  # fmt: skip
            events: queue.Queue = queue.Queue()

            def pump() -> None:
                try:
                    for line in proc.stdout:
                        events.put(line)
                finally:
                    events.put(None)

            threading.Thread(target=pump, daemon=True).start()

            def said() -> str:
                try:
                    errors.seek(0)
                    return _said(
                        errors.read(), prompt, system, append_system, last=True
                    )
                except (OSError, ValueError):
                    return ""

            def send(text: str) -> None:
                proc.stdin.write(agent_message(text))
                proc.stdin.flush()

            def until_result(*, prompt_sent: bool) -> dict:
                """The next result event. In a checked run, the tool list must have
                been reported for this message, and be the expected one."""
                listed = False
                while True:
                    try:
                        line = events.get(timeout=max(0.0, deadline - time.monotonic()))
                    except queue.Empty:
                        raise AgentTimeout(
                            f"{model}: no result within {timeout:g} s; the run was killed",
                            reason="timeout", run=so_far(),
                        ) from None  # fmt: skip
                    if line is None:
                        raise AgentStopped(
                            f"{model}: `claude -p` ended without a result: {said()!r}",
                            reason="ended", run=so_far(),
                        )  # fmt: skip
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    kind = stream.take(event)
                    if kind == "init":
                        listed = True
                        if expected is not None and set(seen_tools) != expected:
                            raise ToolListError(
                                f"{model}: the run has tools {sorted(seen_tools)}, expected "
                                f"{sorted(expected)}; "
                                + ("the prompt had been sent, the run was killed"
                                   if prompt_sent else "the prompt was not sent"),
                                prompt_sent=prompt_sent, tools=tuple(seen_tools),
                            )  # fmt: skip
                    elif kind == "result":
                        if expected is not None and not listed:
                            raise ToolListError(
                                f"{model}: the CLI reported no tool list, so the run's tools "
                                "could not be checked; "
                                + ("the prompt had been sent, the run was killed"
                                   if prompt_sent else "the prompt was not sent"),
                                prompt_sent=prompt_sent, tools=tuple(seen_tools),
                            )  # fmt: skip
                        return event

            def completed(event: dict, what: str) -> dict:
                reason = _stop_reason(event)
                if reason:
                    detail = _stop_detail(event)
                    detail = _said(detail, prompt, system, append_system)
                    raise AgentStopped(
                        f"{model}: {what} stopped ({reason}): {detail}",
                        reason=reason, run=so_far(event),
                    )  # fmt: skip
                return event

            try:
                if expected is not None:
                    stream.on_tool_call = None  # the check's calls are not the run's
                    send(HANDSHAKE_PROMPT)
                    completed(until_result(prompt_sent=False), "the tool-list check")
                    calls.clear()
                    stream.on_tool_call = on_tool_call
                send(prompt)
                data = completed(until_result(prompt_sent=True), "the run")
            except BaseException:
                _kill(proc)
                raise
            try:  # the result is in hand: a CLI slow to exit does not fail the run
                proc.stdin.close()
                proc.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                _kill(proc)
    return so_far(data)
