# aix.claude_cli

A chat backend that runs prompts through the Claude Code CLI (`claude -p`).

With a Claude subscription and the CLI installed, `claude -p` answers prompts without
an API key, billed to the subscription. Use a model id with the `claude-cli/` prefix
and [`aix.chat()`](aix.html.md#aix.chat) / [`aix.complete()`](aix.html.md#aix.complete) route it here instead of to LiteLLM:

```default
>>> from aix import chat
>>> chat("Say hi in one word.", model="claude-cli/haiku")
'Hi!'
```

The CLI exposes no sampling controls, so `temperature`, `max_tokens`, `seed`,
`stream` and the like raise `ValueError` instead of being ignored in silence. The
cost the CLI reports is on `Completion.raw["total_cost_usd"]` (see
[`claude_cli_cost()`](#aix.claude_cli.claude_cli_cost)).

### Notes

`ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` are removed from the child
environment (the CLI would otherwise bill them, not the subscription); `--bare` is never used, since it skips
the keychain read that finds the subscription login; the call runs in a fresh private
temporary folder with
no tools, MCP servers, slash commands or session persistence.

A run that needs tools is [`claude_cli_agent()`](#aix.claude_cli.claude_cli_agent): the same CLI with a set of tools you
name (the tools of MCP servers you pass, built-in tools only on request), limits on
turns, spend and time, and the tool list the run really had, which can be checked
before the prompt is sent:

```default
>>> run = claude_cli_agent(
...     "Summarise today's notes.",
...     model="claude-cli/sonnet",
...     mcp_servers={"notes": {"command": "python", "args": ["notes_server.py"]}},
...     expect_tools=["mcp__notes__search", "mcp__notes__save_summary"],
... )
>>> run.text, run.num_turns, run.cost_usd
```

### Module Attributes

| [`UNSUPPORTED_PARAMS`](#aix.claude_cli.UNSUPPORTED_PARAMS)   | refused, not dropped.                                                                                                          |
|-----------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------|
| [`EFFORT_LEVELS`](#aix.claude_cli.EFFORT_LEVELS)        | The values `claude --effort` accepts (the CLI's reasoning-budget levels).                                                      |
| [`HANDSHAKE_PROMPT`](#aix.claude_cli.HANDSHAKE_PROMPT)     | it carries nothing of the caller's, so the tool list can be read from the CLI's `system/init` event before the prompt is sent. |

### Functions

| [`check_claude_cli`](#aix.claude_cli.check_claude_cli)()                                 | Raise `RuntimeError` with an install hint when `claude` is not on PATH.                                                                                                                                            |
|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`claude_cli_agent`](#aix.claude_cli.claude_cli_agent)(prompt, \*, model[, system, ...]) | Run `prompt` as an agent through `claude -p`, with only the tools you name.                                                                                                                                        |
| [`claude_cli_complete`](#aix.claude_cli.claude_cli_complete)(messages, \*, model[, ...])    | Run `messages` through `claude -p` and return an [`aix.chat.Completion`](aix.html.md#aix.Completion).                                                                              |
| [`claude_cli_cost`](#aix.claude_cli.claude_cli_cost)(completion)                        | The cost in USD the CLI reported for `completion` (notional on a subscription).                                                                                                                                    |
| [`is_claude_cli_model`](#aix.claude_cli.is_claude_cli_model)(model)                         | Whether `model` names this backend.                                                                                                                                                                                |
| [`refuse_unsupported`](#aix.claude_cli.refuse_unsupported)(\*\*params)                     | Raise `ValueError` for any set parameter the CLI cannot honour: the named sampling controls, an `api_key`, and any other keyword (`top_p`, `stop`, `tools`...), which would otherwise be dropped in silence (#91). |

### Classes

| [`AgentRun`](#aix.claude_cli.AgentRun)([text, tools, tool_calls, ...])   | What one [`claude_cli_agent()`](#aix.claude_cli.claude_cli_agent) run did.   |
|---------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------|

### Exceptions

| [`AgentStopped`](#aix.claude_cli.AgentStopped)(message, \*, reason, run)         | The run ended without completing: a limit, a CLI error, a lost process.   |
|-------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------|
| [`AgentTimeout`](#aix.claude_cli.AgentTimeout)(message, \*, reason, run)         | The run did not finish within `timeout` seconds; it was killed.           |
| [`ToolListError`](#aix.claude_cli.ToolListError)(message, \*, prompt_sent, tools) | A checked run's tools are not the expected ones; the run was stopped.     |

### *class* aix.claude_cli.AgentRun(text='', tools=(), tool_calls=(), num_turns=0, cost_usd=0.0, usage=dict(), duration_s=0.0, permission_denials=(), raw=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What one [`claude_cli_agent()`](#aix.claude_cli.claude_cli_agent) run did.

`tools` is every tool the CLI reported for the run (MCP tools and built-in ones);
`tool_calls` the calls the model made for the prompt, in order
(`{"name", "input"}`); `num_turns` and `usage` (token counts) are the
prompt’s; `cost_usd` is what the CLI estimates for the whole process at list
price (notional on a subscription), the check’s first message included; `raw` is
the final result event (empty when the run was stopped before one).

### *exception* aix.claude_cli.AgentStopped(message, , reason, run)

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

The run ended without completing: a limit, a CLI error, a lost process.

`reason` says which (`timeout`, `max_turns`, `budget_exhausted`, the CLI’s
own word otherwise); `run` is what had happened by then, tool calls included, so
a caller can tell what the agent already did.

### *exception* aix.claude_cli.AgentTimeout(message, , reason, run)

Bases: [`AgentStopped`](#aix.claude_cli.AgentStopped), [`TimeoutError`](https://docs.python.org/3/builtins/exceptions.html#TimeoutError)

The run did not finish within `timeout` seconds; it was killed.

### aix.claude_cli.EFFORT_LEVELS *= ('low', 'medium', 'high', 'xhigh', 'max')*

The values `claude --effort` accepts (the CLI’s reasoning-budget levels).

### aix.claude_cli.HANDSHAKE_PROMPT *= 'Reply with the single word READY.'*

it carries nothing of the caller’s, so the tool
list can be read from the CLI’s `system/init` event before the prompt is sent.

* **Type:**
  The first message of a checked run

### *exception* aix.claude_cli.ToolListError(message, , prompt_sent, tools)

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

A checked run’s tools are not the expected ones; the run was stopped.

`prompt_sent` is `False` when the difference was found before the caller’s
prompt was written (the usual case), `True` when the tool list changed after it.

### aix.claude_cli.UNSUPPORTED_PARAMS *= ('temperature', 'max_tokens', 'seed', 'response_format', 'response_schema')*

refused, not dropped.

* **Type:**
  `chat`/`complete` arguments the CLI cannot honour

### aix.claude_cli.check_claude_cli()

Raise `RuntimeError` with an install hint when `claude` is not on PATH.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### aix.claude_cli.claude_cli_agent(prompt, , model, system=None, mcp_servers=None, builtin_tools=(), allowed_tools=None, expect_tools=None, max_turns=20, max_budget_usd=None, timeout=600, env=None, effort=None, popen=None)

Run `prompt` as an agent through `claude -p`, with only the tools you name.

`model` is `"claude-cli/<name>"`. The run gets the tools of `mcp_servers`
(`{name: {"command", "args", "env"}}`, the `mcpServers` table of an MCP config)
and the `builtin_tools` you list (none by default: no shell, no file access, no
web). It runs in a fresh private folder, and nothing else is loaded: no user
settings, hooks, plugins, slash commands or MCP servers configured elsewhere, and
no connector of the signed-in account. `allowed_tools` are the permission rules
(default: `expect_tools` when given, else every tool of each server and each
built-in tool listed); a call outside them is denied, never asked about, and
reported in `permission_denials`.

`expect_tools` makes the run **checked**: a first message that carries nothing of
yours is sent, the tool list the CLI reports is compared with `expect_tools`, and
only when they are the same set is `prompt` sent. A different list, or no list
at all, stops the run with [`ToolListError`](#aix.claude_cli.ToolListError). Use it when the prompt holds text
you do not trust. The servers’ own code is yours to trust: the check covers which
tools the model can call, not what a tool does.

Limits: `max_turns` (per message), `max_budget_usd` (the CLI’s own estimate, for
the whole process) and `timeout` seconds for the whole run. A run that does not
complete raises [`AgentStopped`](#aix.claude_cli.AgentStopped) ([`AgentTimeout`](#aix.claude_cli.AgentTimeout) for the time limit,
after the CLI and its servers are killed), which carries what the run had done.

`env` is the environment `claude` runs in (default: this process’s, without
the API credential variables). \*\*The MCP servers inherit `claude`’s environment\*\*,
on top of the `env` of their own entry in `mcp_servers`, so by default a server
sees every variable of the caller. Pass a mapping to give `claude` (and so its
servers) only that. A signed-in `claude` was measured to need `HOME`, `USER`,
`LOGNAME`, `PATH`, `TMPDIR`, `LANG`, `SHELL` and `TERM` (and
`CLAUDE_CONFIG_DIR` when set) on macOS; `HOME` and `PATH` are the minimum to
try elsewhere. `claude` itself is found on this process’s `PATH`. The API credential
variables are removed from it too, and `ENABLE_CLAUDEAI_MCP_SERVERS=false` is
added, whatever you pass.

`effort` (`low`, `medium`, `high`, `xhigh`, `max`) sets the reasoning
budget through `--effort`; another value raises `ValueError` before any process
starts.

`popen` is the `subprocess.Popen` seam.

* **Return type:**
  [`AgentRun`](#aix.claude_cli.AgentRun)

### aix.claude_cli.claude_cli_complete(messages, , model, timeout=600, cwd=None, extra_args=(), effort=None, runner=None)

Run `messages` through `claude -p` and return an [`aix.chat.Completion`](aix.html.md#aix.Completion).

`model` is `"claude-cli/<name>"` (`haiku`, `sonnet`, `opus` or a full id).
`effort` (`low`, `medium`, `high`, `xhigh` or `max`) sets the model’s
reasoning budget through `--effort`; any other value raises `ValueError` before
the CLI starts. `runner` is the `subprocess.run` seam (default: looked up at
call time).

A CLI error
(`is_error`, or a `terminal_reason` other than `completed`) raises `RuntimeError`.

### aix.claude_cli.claude_cli_cost(completion)

The cost in USD the CLI reported for `completion` (notional on a subscription).

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### aix.claude_cli.is_claude_cli_model(model)

Whether `model` names this backend.

```pycon
>>> is_claude_cli_model("claude-cli/haiku"), is_claude_cli_model("gpt-4o")
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### aix.claude_cli.refuse_unsupported(\*\*params)

Raise `ValueError` for any set parameter the CLI cannot honour: the named
sampling controls, an `api_key`, and any other keyword (`top_p`, `stop`,
`tools`…), which would otherwise be dropped in silence (#91).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)
