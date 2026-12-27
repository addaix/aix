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

the child environment is [`plan_env()`](#aix.claude_cli.plan_env): without `ANTHROPIC_API_KEY` and
`ANTHROPIC_AUTH_TOKEN` (the CLI would otherwise bill them, not the subscription) and
without the variables that route a call elsewhere (`ANTHROPIC_BASE_URL`, the Bedrock,
Vertex and Foundry switches and their URLs); `--bare` is never used, since it skips the
keychain read that finds the subscription login. A caller that must stay on the plan can
check the login first with [`claude_cli_login()`](#aix.claude_cli.claude_cli_login). The call runs in a fresh private
temporary folder with no tools, MCP servers, slash commands or session persistence.

**The model reads more than your messages.** This is what was seen in the requests of
Claude Code 2.1.358 with the flags used here, not a guarantee (it changes with the CLI):

- two short lines: that the model is a Claude agent, and a billing line with the version;
- its default system prompt (about 10,000 characters), unless there is a system message,
  which replaces it (and only it);
- the e-mail address of the signed-in account, in a turn before yours;
- an environment block after your turn: the working folder and whether it is a git
  repository, the platform, shell and OS version, advice on handling files, the model’s
  name and knowledge cutoff, and the day’s date;
- in some requests, a line with the number of tokens left;
- when you pass a `cwd`: the `CLAUDE.md` files and `.claude/rules` that apply there
  (parent folders’ too), and what the hooks of its `.claude/settings.json` print.

So the same prompt can be answered differently on another day, machine or account, which
matters for measurements and for a prompt meant to hold nothing but a prepared text.
`cli_context=False` (on [`aix.chat()`](aix.html.md#aix.chat), [`aix.complete()`](aix.html.md#aix.complete) and
[`claude_cli_complete()`](#aix.claude_cli.claude_cli_complete)) leaves out the default system prompt, the environment block
with the date, and the `CLAUDE.md` and rules files. \*\*The rest stays: the two short
lines, the account’s e-mail address, the tokens line when there is one, and the hooks of
a\*\* `cwd` **you pass.** No switch that removes the address from a call on the stored
login was found. Where it must not be there, use an API model. An agent run (below) gets
the same additions.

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

| [`ROUTING_VARS`](#aix.claude_cli.ROUTING_VARS)       | each sends the call somewhere other than the signed-in plan (another endpoint, a cloud provider's Claude, a gateway) or bills another credential.                                                               |
|---------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`OFF_PLAN_PATTERN`](#aix.claude_cli.OFF_PLAN_PATTERN)   | Names shaped like a provider switch, an endpoint or an API credential, so a provider the CLI adds later is dropped too: `CLAUDE_CODE_USE_*`, and `ANTHROPIC_*` ending in `BASE_URL`, `API_KEY` or `AUTH_TOKEN`. |
| [`PLAN_SAFE_VARS`](#aix.claude_cli.PLAN_SAFE_VARS)     | kept.                                                                                                                                                                                                           |
| [`OFF_PLAN_VARS`](#aix.claude_cli.OFF_PLAN_VARS)      | Every variable [`plan_env()`](#aix.claude_cli.plan_env) removes by name (it also removes [`OFF_PLAN_PATTERN`](#aix.claude_cli.OFF_PLAN_PATTERN)'s).                               |
| [`PLAN_AUTH_METHODS`](#aix.claude_cli.PLAN_AUTH_METHODS)  | the claude.ai login, and the long-lived plan token (`CLAUDE_CODE_OAUTH_TOKEN`, from `claude setup-token`).                                                                                                      |
| [`NO_CONTEXT_ENV`](#aix.claude_cli.NO_CONTEXT_ENV)     | the CLI's own switches for the environment block, the day's date and the `CLAUDE.md` files.                                                                                                                     |
| [`UNSUPPORTED_PARAMS`](#aix.claude_cli.UNSUPPORTED_PARAMS) | refused, not dropped.                                                                                                                                                                                           |
| [`EFFORT_LEVELS`](#aix.claude_cli.EFFORT_LEVELS)      | The values `claude --effort` accepts (the CLI's reasoning-budget levels).                                                                                                                                       |
| [`HANDSHAKE_PROMPT`](#aix.claude_cli.HANDSHAKE_PROMPT)   | it carries nothing of the caller's, so the tool list can be read from the CLI's `system/init` event before the prompt is sent.                                                                                  |

### Functions

| [`agent_message`](#aix.claude_cli.agent_message)(text)                                | One user message as a line of the CLI's `stream-json` input: what an agent run reads on stdin, so a prompt starting with `-` is never read as a flag.                                                                                                |
|-----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`check_claude_cli`](#aix.claude_cli.check_claude_cli)(\*[, claude])                     | Raise `RuntimeError` with an install hint when `claude` (a command on the PATH, or a path) is not there to run.                                                                                                                                      |
| [`claude_cli_agent`](#aix.claude_cli.claude_cli_agent)(prompt, \*, model[, system, ...]) | Run `prompt` as an agent through `claude -p`, with only the tools you name.                                                                                                                                                                          |
| [`claude_cli_agent_command`](#aix.claude_cli.claude_cli_agent_command)(\*, model[, system, ...]) | The `argv` and environment of an agent run, for a caller that starts the process itself: detached, with stdin and stdout on files, in a folder of its choosing.                                                                                      |
| [`claude_cli_complete`](#aix.claude_cli.claude_cli_complete)(messages, \*, model[, ...])    | Run `messages` through `claude -p` and return an [`aix.chat.Completion`](aix.html.md#aix.Completion).                                                                                                                |
| [`claude_cli_cost`](#aix.claude_cli.claude_cli_cost)(completion)                        | The cost in USD the CLI reported for `completion` (notional on a subscription).                                                                                                                                                                      |
| [`claude_cli_login`](#aix.claude_cli.claude_cli_login)(\*[, claude, runner, env, ...])   | The login `claude` uses in [`plan_env()`](#aix.claude_cli.plan_env): `{"method": ..., "plan": ...}`.                                                                                                                              |
| [`is_claude_cli_model`](#aix.claude_cli.is_claude_cli_model)(model)                         | Whether `model` names this backend.                                                                                                                                                                                                                  |
| [`is_off_plan_var`](#aix.claude_cli.is_off_plan_var)(name)                              | Whether [`plan_env()`](#aix.claude_cli.plan_env) removes the variable `name`.                                                                                                                                                     |
| [`plan_env`](#aix.claude_cli.plan_env)([env])                                    | `env` (default: this process's environment) without the variables that bill an API key or route the call elsewhere ([`is_off_plan_var()`](#aix.claude_cli.is_off_plan_var)): the environment in which `claude` bills the signed-in plan. |
| [`read_agent_stream`](#aix.claude_cli.read_agent_stream)(lines, \*[, messages, ...])      | What the `stream-json` output of an agent run says (a file a detached run wrote, read while it runs or after): tool list, tool calls, session id and, once the run has ended, its result.                                                            |
| [`refuse_unsupported`](#aix.claude_cli.refuse_unsupported)(\*\*params)                     | Raise `ValueError` for any set parameter the CLI cannot honour: the named sampling controls, an `api_key`, and any other keyword (`top_p`, `stop`, `tools`...), which would otherwise be dropped in silence (#91).                                   |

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

### *exception* aix.claude_cli.AgentStopped(message, `*`, reason, run)

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

The run ended without completing: a limit, a CLI error, a lost process.

`reason` says which (`timeout`, `max_turns`, `budget_exhausted`, `callback`
when `on_tool_call` raised, the CLI’s own word otherwise); `run` is what had happened by then, tool calls included, so
a caller can tell what the agent already did.

### *exception* aix.claude_cli.AgentTimeout(message, `*`, reason, run)

Bases: [`AgentStopped`](#aix.claude_cli.AgentStopped), [`TimeoutError`](https://docs.python.org/3/builtins/exceptions.html#TimeoutError)

The run did not finish within `timeout` seconds; it was killed.

### aix.claude_cli.EFFORT_LEVELS *= ('low', 'medium', 'high', 'xhigh', 'max')*

The values `claude --effort` accepts (the CLI’s reasoning-budget levels).

### aix.claude_cli.HANDSHAKE_PROMPT *= 'Reply with the single word READY.'*

it carries nothing of the caller’s, so the tool
list can be read from the CLI’s `system/init` event before the prompt is sent.

* **Type:**
  The first message of a checked run

### aix.claude_cli.NO_CONTEXT_ENV *= {'CLAUDE_CODE_DISABLE_CLAUDE_MDS': '1', 'CLAUDE_CODE_DISABLE_CURRENT_DATE': '1', 'CLAUDE_CODE_DISABLE_ENVIRONMENT_INFO': '1'}*

the CLI’s own switches for the
environment block, the day’s date and the `CLAUDE.md` files. The first two are not in
its documentation; each was checked on the requests of Claude Code 2.1.358. A CLI that
does not know one ignores it, so recheck them when the CLI changes.

* **Type:**
  What `cli_context=False` sets in the `claude` child

### aix.claude_cli.OFF_PLAN_PATTERN *= re.compile('CLAUDE_CODE_USE_\\\\w+|ANTHROPIC_(?:\\\\w+_)?(?:BASE_URL|API_KEY|AUTH_TOKEN)')*

Names shaped like a provider switch, an endpoint or an API credential, so a provider
the CLI adds later is dropped too: `CLAUDE_CODE_USE_*`, and `ANTHROPIC_*` ending in
`BASE_URL`, `API_KEY` or `AUTH_TOKEN`.

### aix.claude_cli.OFF_PLAN_VARS *= frozenset({'ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_AWS_API_KEY', 'ANTHROPIC_AWS_BASE_URL', 'ANTHROPIC_BASE_URL', 'ANTHROPIC_BEDROCK_BASE_URL', 'ANTHROPIC_BEDROCK_MANTLE_BASE_URL', 'ANTHROPIC_CONFIG_DIR', 'ANTHROPIC_CUSTOM_HEADERS', 'ANTHROPIC_FEDERATION_RULE_ID', 'ANTHROPIC_FOUNDRY_API_KEY', 'ANTHROPIC_FOUNDRY_AUTH_TOKEN', 'ANTHROPIC_FOUNDRY_BASE_URL', 'ANTHROPIC_FOUNDRY_RESOURCE', 'ANTHROPIC_IDENTITY_TOKEN', 'ANTHROPIC_IDENTITY_TOKEN_FILE', 'ANTHROPIC_ORGANIZATION_ID', 'ANTHROPIC_PROFILE', 'ANTHROPIC_UNIX_SOCKET', 'ANTHROPIC_VERTEX_BASE_URL', 'AWS_BEARER_TOKEN_BEDROCK', 'CLAUDE_CODE_API_BASE_URL', 'CLAUDE_CODE_API_KEY_FILE_DESCRIPTOR', 'CLAUDE_CODE_GATEWAY_TOKEN_FILE_DESCRIPTOR', 'CLAUDE_CODE_HFI_BEARER_TOKEN', 'CLAUDE_CODE_HOST_GATEWAY_KEY_HELPER', 'CLAUDE_CODE_SKIP_BEDROCK_AUTH', 'CLAUDE_CODE_SKIP_FOUNDRY_AUTH', 'CLAUDE_CODE_SKIP_VERTEX_AUTH', 'CLAUDE_CODE_USE_ANTHROPIC_AWS', 'CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD', 'CLAUDE_CODE_USE_BEDROCK', 'CLAUDE_CODE_USE_FOUNDRY', 'CLAUDE_CODE_USE_GATEWAY', 'CLAUDE_CODE_USE_MANTLE', 'CLAUDE_CODE_USE_VERTEX'})*

Every variable [`plan_env()`](#aix.claude_cli.plan_env) removes by name (it also removes
[`OFF_PLAN_PATTERN`](#aix.claude_cli.OFF_PLAN_PATTERN)’s). `CLAUDE_CODE_OAUTH_TOKEN` is a plan token: kept.

### aix.claude_cli.PLAN_AUTH_METHODS *= ('claude.ai', 'oauth_token')*

the claude.ai
login, and the long-lived plan token (`CLAUDE_CODE_OAUTH_TOKEN`, from `claude
setup-token`).

* **Type:**
  The `authMethod` values of `claude auth status` that bill the plan

### aix.claude_cli.PLAN_SAFE_VARS *= frozenset({'CLAUDE_CODE_USE_CCR_V2', 'CLAUDE_CODE_USE_COWORK_PLUGINS', 'CLAUDE_CODE_USE_NATIVE_FILE_SEARCH', 'CLAUDE_CODE_USE_POWERSHELL_TOOL'})*

kept.
Checked against the `CLAUDE_CODE_USE_*` names of Claude Code 2.1.353.

* **Type:**
  Names the pattern matches that move nothing off the plan (feature toggles)

### aix.claude_cli.ROUTING_VARS *= frozenset({'ANTHROPIC_AWS_API_KEY', 'ANTHROPIC_AWS_BASE_URL', 'ANTHROPIC_BASE_URL', 'ANTHROPIC_BEDROCK_BASE_URL', 'ANTHROPIC_BEDROCK_MANTLE_BASE_URL', 'ANTHROPIC_CONFIG_DIR', 'ANTHROPIC_CUSTOM_HEADERS', 'ANTHROPIC_FEDERATION_RULE_ID', 'ANTHROPIC_FOUNDRY_API_KEY', 'ANTHROPIC_FOUNDRY_AUTH_TOKEN', 'ANTHROPIC_FOUNDRY_BASE_URL', 'ANTHROPIC_FOUNDRY_RESOURCE', 'ANTHROPIC_IDENTITY_TOKEN', 'ANTHROPIC_IDENTITY_TOKEN_FILE', 'ANTHROPIC_ORGANIZATION_ID', 'ANTHROPIC_PROFILE', 'ANTHROPIC_UNIX_SOCKET', 'ANTHROPIC_VERTEX_BASE_URL', 'AWS_BEARER_TOKEN_BEDROCK', 'CLAUDE_CODE_API_BASE_URL', 'CLAUDE_CODE_API_KEY_FILE_DESCRIPTOR', 'CLAUDE_CODE_GATEWAY_TOKEN_FILE_DESCRIPTOR', 'CLAUDE_CODE_HFI_BEARER_TOKEN', 'CLAUDE_CODE_HOST_GATEWAY_KEY_HELPER', 'CLAUDE_CODE_SKIP_BEDROCK_AUTH', 'CLAUDE_CODE_SKIP_FOUNDRY_AUTH', 'CLAUDE_CODE_SKIP_VERTEX_AUTH', 'CLAUDE_CODE_USE_ANTHROPIC_AWS', 'CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD', 'CLAUDE_CODE_USE_BEDROCK', 'CLAUDE_CODE_USE_FOUNDRY', 'CLAUDE_CODE_USE_GATEWAY', 'CLAUDE_CODE_USE_MANTLE', 'CLAUDE_CODE_USE_VERTEX'})*

each sends the call somewhere
other than the signed-in plan (another endpoint, a cloud provider’s Claude, a gateway)
or bills another credential. [`OFF_PLAN_PATTERN`](#aix.claude_cli.OFF_PLAN_PATTERN) catches the ones named like them.
Being on the CLI’s own list of secrets is not enough to be here: that list also holds
what carries the plan (`CLAUDE_CODE_OAUTH_TOKEN_FILE_DESCRIPTOR`), a self-hosted
runner’s model socket and its agent proxy’s token (`CLAUDE_CODE_RUNNER_MODEL_SOCKET`,
`AGENT_PROXY_AUTH_TOKEN`: the model transport a self-hosted runner offers only to its
own sessions, behind a session token; `--nested-model-access`: “the runner opens a
private socket for each session and puts the session’s model credential on the model
calls”, which is how a `claude -p` a session starts reaches the model; kept, #140).

Also kept (#140): `CLAUDE_CODE_ORGANIZATION_UUID` overrides the organization sent as
`x-organization-uuid` on cloud-session, trigger, remote-control and GitHub-app calls
(Claude Code 2.1.112’s source), never on a model call; `CLAUDE_RUNNER_API_BASE_URL`, whose only use visible in 2.1.354’s messages is
commit signing (`/sign-commit`). The 2.1.354 binary keeps each string once, so a name’s
reads cannot be counted there: recheck these when the CLI changes, and a name found to
route goes here, with a literal test.

* **Type:**
  Environment variables removed from the `claude` child

### *exception* aix.claude_cli.ToolListError(message, `*`, prompt_sent, tools)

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

### aix.claude_cli.check_claude_cli(`*`, claude='claude')

Raise `RuntimeError` with an install hint when `claude` (a command on the PATH,
or a path) is not there to run.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### aix.claude_cli.claude_cli_agent(prompt, `*`, model, system=None, mcp_servers=None, builtin_tools=(), allowed_tools=None, expect_tools=None, max_turns=20, max_budget_usd=None, timeout=600, env=None, effort=None, append_system=None, settings=None, cwd=None, on_tool_call=None, claude='claude', popen=None)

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
try elsewhere. The CLI itself is found on this process’s `PATH`: `claude` names it
(a command, or a path), as in [`claude_cli_login()`](#aix.claude_cli.claude_cli_login). The API credential
variables are removed from it too, and `ENABLE_CLAUDEAI_MCP_SERVERS=false` is
added, whatever you pass.

`effort` (`low`, `medium`, `high`, `xhigh`, `max`) sets the reasoning
budget through `--effort`; another value raises `ValueError` before any process
starts.

`append_system` is added to the CLI’s own system prompt (`system` replaces it).
`settings` (a settings file’s path, or its JSON) is passed through `--settings`,
for permission rules and a sandbox kept outside the call, and `cwd` is the folder
the run works in (default: an empty private one). **Both lift the isolation as far as
they say**: a settings file, or the `.claude/settings.json` of `cwd` (loaded by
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

### aix.claude_cli.claude_cli_agent_command(`*`, model, system=None, append_system=None, settings=None, mcp_config=None, builtin_tools=(), allowed_tools=None, max_turns=20, max_budget_usd=None, effort=None, env=None, claude='claude')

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
lift the isolation as far as they say (see [`claude_cli_agent()`](#aix.claude_cli.claude_cli_agent)). `claude` names
the CLI to run, as in [`claude_cli_login()`](#aix.claude_cli.claude_cli_login). With `env`
given, it is looked up on this process’s `PATH`, as the agent run does.

```pycon
>>> argv, env = claude_cli_agent_command(model="claude-cli/haiku", env={"PATH": "/bin"})
>>> os.path.basename(argv[0]), argv[1:4], env["ENABLE_CLAUDEAI_MCP_SERVERS"]
('claude', ['-p', '--model', 'haiku'], 'false')
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### aix.claude_cli.claude_cli_complete(messages, `*`, model, timeout=600, cwd=None, extra_args=(), effort=None, cli_context=True, claude='claude', runner=None)

Run `messages` through `claude -p` and return an [`aix.chat.Completion`](aix.html.md#aix.Completion).

`model` is `"claude-cli/<name>"` (`haiku`, `sonnet`, `opus` or a full id).
`effort` (`low`, `medium`, `high`, `xhigh` or `max`) sets the model’s
reasoning budget through `--effort`; any other value raises `ValueError` before
the CLI starts. `cli_context=False` leaves out what the CLI adds to the messages, as
far as it can: not the account’s e-mail address (the module’s docstring lists what is
added and what stays); `None` is the default, `True`. `claude` names the CLI to
run, as in [`claude_cli_login()`](#aix.claude_cli.claude_cli_login): give
both the same one (and the login check no `env` of its own), so that the login
checked is the login used. `runner` is the
`subprocess.run` seam (default: looked up at call time).

A CLI error
(`is_error`, or a `terminal_reason` other than `completed`) raises `RuntimeError`.
One that takes longer than `timeout` raises `subprocess.TimeoutExpired`, without
what it had written.

### aix.claude_cli.claude_cli_cost(completion)

The cost in USD the CLI reported for `completion` (notional on a subscription).

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### aix.claude_cli.claude_cli_login(`*`, claude='claude', runner=None, env=None, timeout=60)

The login `claude` uses in [`plan_env()`](#aix.claude_cli.plan_env): `{"method": ..., "plan": ...}`.

Runs `claude auth status --json` in [`plan_env()`](#aix.claude_cli.plan_env) and in a fresh private folder.
It reads the user’s settings files, which [`claude_cli_complete()`](#aix.claude_cli.claude_cli_complete) does not (it
reads project settings only), so a routing `env` block there makes this refuse a
login the call itself would use (it fails safe). It raises `RuntimeError` unless it reports a
signed-in plan login ([`PLAN_AUTH_METHODS`](#aix.claude_cli.PLAN_AUTH_METHODS)) to Anthropic itself (`apiProvider`
`firstParty` when it says), so a caller that must stay on the plan can check before
its first call (a plan token is reported as present, not checked as valid). A
console API login, a cloud provider, no login, a missing `claude`
or one that does not answer within `timeout` are all refused. `plan` is the
subscription type when the CLI says it (not for a plan token), else `None`. Never
returns the login itself. `claude` names the CLI to ask: a command on the PATH, or a
path. `runner` is the `subprocess.run` seam.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### aix.claude_cli.is_claude_cli_model(model)

Whether `model` names this backend.

```pycon
>>> is_claude_cli_model("claude-cli/haiku"), is_claude_cli_model("gpt-4o")
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### aix.claude_cli.is_off_plan_var(name)

Whether [`plan_env()`](#aix.claude_cli.plan_env) removes the variable `name`.

```pycon
>>> [is_off_plan_var(n) for n in ("ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_NEWCLOUD",
...  "ANTHROPIC_NEW_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "PATH")]
[True, True, True, False, False]
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### aix.claude_cli.plan_env(env=None)

`env` (default: this process’s environment) without the variables that bill an API
key or route the call elsewhere ([`is_off_plan_var()`](#aix.claude_cli.is_off_plan_var)): the environment in which
`claude` bills the signed-in plan.

Not covered: a routing `env` block in a settings file ([`claude_cli_complete()`](#aix.claude_cli.claude_cli_complete)
reads only a fresh private folder’s, empty, project settings; an agent run reads the
settings you pass it), and an active `ant` profile under `~/.config/anthropic/`,
which the CLI reads with no variable set (dropping `ANTHROPIC_CONFIG_DIR` does not
stop that). [`claude_cli_login()`](#aix.claude_cli.claude_cli_login) is the check for those, as far as `claude auth
status` reports them: whether an active profile wins over a claude.ai login, and is
then reported, is not established yet. Names are compared in upper case, as Windows
reads them.

```pycon
>>> plan_env({"PATH": "/bin", "ANTHROPIC_BASE_URL": "https://x", "ANTHROPIC_API_KEY": "k"})
{'PATH': '/bin'}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### aix.claude_cli.read_agent_stream(lines, `*`, messages=1, on_tool_call=None)

What the `stream-json` output of an agent run says (a file a detached run wrote,
read while it runs or after): tool list, tool calls, session id and, once the run has
ended, its result. A stream with no result yet gives what happened so far (`raw`
empty); a result that is not a completed run raises [`AgentStopped`](#aix.claude_cli.AgentStopped).
`on_tool_call` is called with each tool call (`{"name", "input"}`) as it is read.
The error of a stopped run says what the CLI said, which may quote the prompt.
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
