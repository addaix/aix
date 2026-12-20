# aix.tools

Let a model call plain Python functions until it answers.

[`run_with_tools()`](#aix.tools.run_with_tools) is the step from a chatbot to an agent: it sends the
prompt with a JSON schema for each function, runs every call the model asks
for, sends the results back, and repeats until the model answers without
asking for a tool (or a limit stops it). Tools are ordinary callables; their
schema is read from the signature and the docstring, so no decorator is needed.

```pycon
>>> def add(a: int, b: int) -> int:
...     '''Add two integers.'''
...     return a + b
>>> tool_schema(add)['function']['parameters']['required']
['a', 'b']
```

[`python_tool()`](#aix.tools.python_tool) makes the commonest tool, a local Python interpreter (what
a code-execution sandbox gives a hosted model), with your own packages
importable. It runs model-written code on this machine: it is not a sandbox.

### Module Attributes

| [`MARKER_ENV`](#aix.tools.MARKER_ENV)   | The environment variable that marks a program as disposable for a machine-wide memory guard, which may then stop it without asking when memory runs short.   |
|---------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|

### Functions

| [`disposable_marker`](#aix.tools.disposable_marker)()                             | `{MARKER_ENV: "disposable:<this process's pid>"}`, for a child's environment.   |
|--------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------|
| [`python_tool`](#aix.tools.python_tool)(\*[, cwd, timeout, ...])            | A `run_python(code)` tool: runs a Python 3 program in a subprocess.             |
| [`run_with_tools`](#aix.tools.run_with_tools)(prompt, tools, \*[, model, ...]) | Send `prompt` with `tools`, run the calls the model asks for, repeat.           |
| [`tool_schema`](#aix.tools.tool_schema)(func, \*[, name])                   | The OpenAI-style `{"type": "function", ...}` schema of `func`.                  |

### Classes

| [`ToolCall`](#aix.tools.ToolCall)(name, arguments, result)               | One call the model asked for, and what it got back.                               |
|--------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------|
| [`ToolRun`](#aix.tools.ToolRun)([text, stop, turns, usage, calls, ...]) | The outcome of [`run_with_tools()`](#aix.tools.run_with_tools). |

### aix.tools.MARKER_ENV *= 'MEM_GUARD'*

The environment variable that marks a program as disposable for a machine-wide
memory guard, which may then stop it without asking when memory runs short. Every
program `python_tool` runs gets `MEM_GUARD=disposable:<pid>`, `<pid>` being
the process that runs it: by convention a process is disposable while it, or a
process above it, carries the marker and the process the marker names is still
above it (so the mark does not spread to a server the program happens to start).
Pass `env={..., "MEM_GUARD": ""}` to opt a tool out.

### *class* aix.tools.ToolCall(name, arguments, result)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One call the model asked for, and what it got back.

### *class* aix.tools.ToolRun(text='', stop='', turns=0, usage=Usage(), calls=(), messages=(), model=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The outcome of [`run_with_tools()`](#aix.tools.run_with_tools).

`text` is the model’s last text, `stop` why the loop ended
(`"answer"`: a reply with no tool call; `"max_turns"`; `"stopped"`:
`keep_going` said no), `turns` the number of model calls, `usage`
their summed tokens, `calls` every tool call in order, and `messages`
the whole conversation (to continue it, or to log it).

### aix.tools.disposable_marker()

`{MARKER_ENV: "disposable:<this process's pid>"}`, for a child’s environment.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### aix.tools.python_tool(`*`, cwd=None, timeout=60, max_memory_mb=2048, python=None, env=None, max_output_chars=20000, poll_seconds=0.2, empty_note='(the program printed nothing; use print() to show a value)')

A `run_python(code)` tool: runs a Python 3 program in a subprocess.

* **Parameters:**
  * **cwd** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`PathLike`](https://docs.python.org/3/library/os.html#os.PathLike), [`None`](https://docs.python.org/3/builtins/constants.html#None)]) – The folder it runs in (default: a new temporary folder).
  * **timeout** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Seconds before the program is stopped.
  * **max_memory_mb** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`float`](https://docs.python.org/3/builtins/functions.html#float)]) – Memory the program holds (macOS: physical footprint;
    Linux: RSS + swap) above which it is stopped
    (`None`: no cap). Checked every `poll_seconds`; on Linux the
    address space is also capped (`RLIMIT_AS`), so an allocation past
    it fails at once with `MemoryError`.
  * **python** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – The interpreter (default: this one, so this environment’s
    packages are importable).
  * **env** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]) – The program’s environment (default: only `PATH`, `HOME`,
    locale, virtualenv and Windows system variables, so no API key
    reaches it). [`disposable_marker()`](#aix.tools.disposable_marker) is added either way, marking
    the program for a machine-wide memory guard; on Linux the program
    also makes itself the OOM killer’s first choice.
  * **max_output_chars** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Output past this is cut.
  * **poll_seconds** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – How often the time and memory are checked.
  * **empty_note** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – What to return when the program exits normally with no
    output at all (default: a one-line reminder to `print()`; a bare
    last expression is not shown, and a model that does not know it
    reruns the same program until it runs out of turns). `None`
    returns the empty string.
* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

A stopped program’s result starts with `"Error: the program"` and says
which limit it hit, so the model can change its approach (and a caller can
count such calls). Not a sandbox: the code runs as you, on this machine;
the limits keep a runaway program (`permutations` of 26 letters…) from
taking the machine down, nothing more.

```pycon
>>> run_python = python_tool(timeout=30)
>>> run_python("print(6 * 7)")
'42\n'
>>> 'ZeroDivisionError' in run_python("1/0")
True
```

### aix.tools.run_with_tools(prompt, tools, \*, model=None, max_turns=20, keep_going=None, max_result_chars=20000, complete_func=<function complete>, \*\*kwargs)

Send `prompt` with `tools`, run the calls the model asks for, repeat.

* **Parameters:**
  * **prompt** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]]) – A string (one user message) or a list of message dicts.
  * **tools** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)], [`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)]]) – Python callables (named by `__name__`) or a `{name: callable}`
    mapping. Each must take JSON-able keyword arguments; its return value
    is sent back as text, and an exception as `"Error: ..."`.
  * **model** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – As for [`aix.complete()`](aix.html.md#aix.complete); the model must support tool calls.
  * **max_turns** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – The most model calls before the loop gives up.
  * **keep_going** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`ToolRun`](#aix.tools.ToolRun)], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)]]) – Called with the run so far after each turn of tool calls;
    returning `False` stops the loop (a cost cap, a deadline…).
  * **max_result_chars** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – A tool result longer than this is cut.
  * **complete_func** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis), [`Completion`](aix.html.md#aix.Completion)]) – What makes one model call (`aix.complete`); a seam
    for tests and for other backends.
  * **\*\*kwargs** – Passed to every `complete_func` call (`max_tokens`, …).
* **Return type:**
  [`ToolRun`](#aix.tools.ToolRun)

```pycon
>>> from types import SimpleNamespace as NS
>>> def fake(messages, **kw):  # asks for add(2, 3), then answers
...     if messages[-1]['role'] == 'user':
...         call = {'id': '1', 'type': 'function',
...                 'function': {'name': 'add', 'arguments': '{"a": 2, "b": 3}'}}
...         msg = {'role': 'assistant', 'content': None, 'tool_calls': [call]}
...     else:
...         msg = {'role': 'assistant', 'content': 'It is ' + messages[-1]['content']}
...     return Completion.from_response({'choices': [{'message': msg}]})
>>> def add(a: int, b: int):
...     '''Add two integers.'''
...     return a + b
>>> run = run_with_tools('What is 2 + 3?', [add], complete_func=fake)
>>> run.text, run.stop, run.turns, run.calls[0].result
('It is 5', 'answer', 2, '5')
```

### aix.tools.tool_schema(func, `*`, name=None)

The OpenAI-style `{"type": "function", ...}` schema of `func`.

Parameter types come from annotations (`str` when absent or unknown);
parameters without a default are required; the description is the
docstring’s first paragraph.

```pycon
>>> def shout(text: str, times: int = 1):
...     '''Repeat text in capitals.
...
...     More detail that the model does not need.'''
>>> s = tool_schema(shout)
>>> s['function']['name'], s['function']['description']
('shout', 'Repeat text in capitals.')
>>> s['function']['parameters']['properties']['times']
{'type': 'integer'}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)
