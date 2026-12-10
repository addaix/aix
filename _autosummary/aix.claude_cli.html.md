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

| [`agent_message`](#aix.claude_cli.agent_message)(text)                                | One user message as a line of the CLI's `stream-json` input: what an agent run reads on stdin, so a prompt starting with `-` is never read as a flag.                                                              |
|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`check_claude_cli`](#aix.claude_cli.check_claude_cli)()                                 | Raise `RuntimeError` with an install hint when `claude` is not on PATH.                                                                                                                                            |
| [`claude_cli_agent`](#aix.claude_cli.claude_cli_agent)(prompt, \*, model[, system, ...]) | Run `prompt` as an agent through `claude -p`, with only the tools you name.                                                                                                                                        |
| [`claude_cli_agent_command`](#aix.claude_cli.claude_cli_agent_command)(\*, model[, system, ...]) | The `argv` and environment of an agent run, for a caller that starts the process itself: detached, with stdin and stdout on files, in a folder of its choosing.                                                    |
| [`claude_cli_complete`](#aix.claude_cli.claude_cli_complete)(messages, \*, model[, ...])    | Run `messages` through `claude -p` and return an [`aix.chat.Completion`](aix.html.md#aix.Completion).                                                                              |
| [`claude_cli_cost`](#aix.claude_cli.claude_cli_cost)(completion)                        | The cost in USD the CLI reported for `completion` (notional on a subscription).                                                                                                                                    |
| [`is_claude_cli_model`](#aix.claude_cli.is_claude_cli_model)(model)                         | Whether `model` names this backend.                                                                                                                                                                                |
| [`read_agent_stream`](#aix.claude_cli.read_agent_stream)(lines, \*[, messages, ...])      | What the `stream-json` output of an agent run says (a file a detached run wrote, read while it runs or after): tool list, tool calls, session id and, once the run has ended, its result.                          |
| [`refuse_unsupported`](#aix.claude_cli.refuse_unsupported)(\*\*params)                     | Raise `ValueError` for any set parameter the CLI cannot honour: the named sampling controls, an `api_key`, and any other keyword (`top_p`, `stop`, `tools`...), which would otherwise be dropped in silence (#91). |

### Classes

| [`AgentRun`](#aix.claude_cli.AgentRun)([text, tools, tool_calls, ...])   | What one [`claude_cli_agent()`](#aix.claude_cli.claude_cli_agent) run did.   |
|---------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------|

### Exceptions

| [`AgentStopped`](#aix.claude_cli.AgentStopped)(message, \*, reason, run)         | The run ended without completing: a limit, a CLI error, a lost process.   |
|-------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------|
| [`AgentTimeout`](#aix.claude_cli.AgentTimeout)(message, \*, reason, run)         | The run did not finish within `timeout` seconds; it was killed.           |
| [`ToolListError`](#aix.claude_cli.ToolListError)(message, \*, prompt_sent, tools) | A checked run's tools are not the expected ones; the run was stopped.     |

### *class* aix.claude_cli.AgentRun(text='', tools=(), tool_calls=(), num_turns=0, cost_usd=0.0, usage=dict(), duration_s=0.0, permission_denials=(), raw=dict(), session_id='')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What one [`claude_cli_agent()`](#aix.claude_cli.claude_cli_agent) run did.

`tools` is every tool the CLI reported for the run (MCP tools and built-in ones);
`tool_calls` the calls the model made for the prompt, in order
(`{"name", "input"}`); `num_turns` and `usage` (token counts) are the
prompt’s; `cost_usd` is what the CLI estimates for the whole process at list
price (notional on a subscription), the check’s first message included; `raw` is
the final result event (empty when the run was stopped before one); `session_id`
is the CLI’s id for the run (the same in every event).

### *exception* aix.claude_cli.AgentStopped(message, , reason, run)

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

The run ended without completing: a limit, a CLI error, a lost process.

`reason` says which (`timeout`, `max_turns`, `budget_exhausted`, `callback`
when `on_tool_call` raised, the CLI’s own word otherwise); `run` is what had happened by then, tool calls included, so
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

### aix.claude_cli.agent_message(text)

One user message as a line of the CLI’s `stream-json` input: what an agent run
reads on stdin, so a prompt starting with `-` is never read as a flag.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### aix.claude_cli.check_claude_cli()

Raise `RuntimeError` with an install hint when `claude` is not on PATH.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### aix.claude_cli.claude_cli_agent(prompt, , model, system=None, mcp_servers=None, builtin_tools=(), allowed_tools=None, expect_tools=None, max_turns=20, max_budget_usd=None, timeout=600, env=None, effort=None, append_system=None, settings=None, cwd=None, on_tool_call=None, popen=None)

Run `prompt` as an agent through `claude -p`, with only the tools you name.

`model` is `"claude-cli/<name>"`. The run gets the tools of `mcp_servers`
(`{name: {"command", "args", "env"}}`, the `mcpServers` table of an MCP config)
and the `builtin_tools` you list (none by default: no shell, no file access, no
web). It runs in a fresh private folder, and nothing else is loaded: no user
settings, hooks, plugins, slash commands or MCP servers configured elsewhere, and
no connector of the signed-in account (`settings` and `cwd`, below, can lift
part of this). `allowed_tools` are the permission rules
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

`append_system` is added to the CLI’s own system prompt (`system` replaces it).
`settings` (a settings file’s path, or its JSON) is passed through `--settings`,
for permission rules and a sandbox kept outside the call, and `cwd` is the folder
the run works in (default: an empty private one). \*\*Both lift the isolation as far as
they say\*\*: a settings file, or the `.claude/settings.json` of `cwd` (loaded by
`--setting-sources project`, with its `CLAUDE.md`), can add hooks that run
commands, an `env` block (API keys included), an `apiKeyHelper`, and permission
rules wider than `allowed_tools`, and their hooks see the prompt. What holds whatever
they say: the `--tools` list of built-in tools, and the `expect_tools` check, which
catches any tool added, MCP servers and connectors included.

`on_tool_call` is called with each tool call (`{"name", "input"}`) as it arrives,
on the calling thread (not during a checked run’s first message). An exception it
raises stops the run with [`AgentStopped`](#aix.claude_cli.AgentStopped) (reason `callback`; an
[`AgentStopped`](#aix.claude_cli.AgentStopped) it raises passes through unchanged); the time it takes is not
bounded by `timeout`.
`session_id` in the result is the CLI’s id for the run. For a run that outlives
its starter, build the command with [`claude_cli_agent_command()`](#aix.claude_cli.claude_cli_agent_command) and read its
output with [`read_agent_stream()`](#aix.claude_cli.read_agent_stream).

`popen` is the `subprocess.Popen` seam.

* **Return type:**
  [`AgentRun`](#aix.claude_cli.AgentRun)

### aix.claude_cli.claude_cli_agent_command(, model, system=None, append_system=None, settings=None, mcp_config=None, builtin_tools=(), allowed_tools=None, max_turns=20, max_budget_usd=None, effort=None, env=None)

The `argv` and environment of an agent run, for a caller that starts the process
itself: detached, with stdin and stdout on files, in a folder of its choosing.

The same command [`claude_cli_agent()`](#aix.claude_cli.claude_cli_agent) runs, with the same isolation flags; the
tool-list check, the limits on time and the cleanup are then the caller’s. Feed the
prompt on stdin as [`agent_message()`](#aix.claude_cli.agent_message) lines (`--input-format stream-json`),
read stdout with [`read_agent_stream()`](#aix.claude_cli.read_agent_stream). `mcp_config` is the path of a file
holding `{"mcpServers": {...}}`; `allowed_tools` are the permission rules
(default: the `builtin_tools`; list the servers’ tools, e.g. `mcp__notes__*`, or
every call to them is denied without a word). `settings` (a settings file’s path, or its JSON) is
passed through `--settings`, for permission rules and a sandbox kept outside the
call; `append_system` is added to the CLI’s system prompt, where `system`
replaces it. Run it in an empty folder: `--setting-sources project` loads the
settings, hooks and `CLAUDE.md` of the folder it runs in. `settings` and the folder
lift the isolation as far as they say (see [`claude_cli_agent()`](#aix.claude_cli.claude_cli_agent)). With `env`
given, `claude` is looked up on this process’s `PATH`, as the agent run does.

```pycon
>>> argv, env = claude_cli_agent_command(model="claude-cli/haiku", env={"PATH": "/bin"})
>>> os.path.basename(argv[0]), argv[1:4], env["ENABLE_CLAUDEAI_MCP_SERVERS"]
('claude', ['-p', '--model', 'haiku'], 'false')
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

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

### aix.claude_cli.read_agent_stream(lines, , messages=1, on_tool_call=None)

What the `stream-json` output of an agent run says (a file a detached run wrote,
read while it runs or after): tool list, tool calls, session id and, once the run has
ended, its result. A stream with no result yet gives what happened so far (`raw`
empty); a result that is not a completed run raises [`AgentStopped`](#aix.claude_cli.AgentStopped).
`on_tool_call` is called with each tool call (`{"name", "input"}`) as it is read.
`messages` is how many user messages the run was fed: the CLI ends each with a result,
so the run has ended at the `messages`-th; the tool calls reported are those of the
last message, as in a checked run. A stop at an earlier message ends the read too (the
process, fed every message at once, may still be running the next one).

```pycon
>>> lines = [
...     '{"type": "system", "subtype": "init", "session_id": "s1", "tools": ["Read"]}',
...     '{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {}}]}}',
...     '{"type": "result", "result": "done", "num_turns": 2, "terminal_reason": "completed"}',
... ]
>>> run = read_agent_stream(lines)
>>> run.text, run.session_id, [c["name"] for c in run.tool_calls]
('done', 's1', ['Read'])
```

* **Return type:**
  [`AgentRun`](#aix.claude_cli.AgentRun)

### aix.claude_cli.refuse_unsupported(\*\*params)

Raise `ValueError` for any set parameter the CLI cannot honour: the named
sampling controls, an `api_key`, and any other keyword (`top_p`, `stop`,
`tools`…), which would otherwise be dropped in silence (#91).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)
