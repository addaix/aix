"""Let a model call plain Python functions until it answers.

:func:`run_with_tools` is the step from a chatbot to an agent: it sends the
prompt with a JSON schema for each function, runs every call the model asks
for, sends the results back, and repeats until the model answers without
asking for a tool (or a limit stops it). Tools are ordinary callables; their
schema is read from the signature and the docstring, so no decorator is needed.

>>> def add(a: int, b: int) -> int:
...     '''Add two integers.'''
...     return a + b
>>> tool_schema(add)['function']['parameters']['required']
['a', 'b']

:func:`python_tool` makes the commonest tool, a local Python interpreter (what
a code-execution sandbox gives a hosted model), with your own packages
importable. It runs model-written code on this machine: it is not a sandbox.
"""

import inspect
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Optional, Union

from aix.chat import Completion, Usage, _field, complete

_JSON_TYPES = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    list: "array",
    tuple: "array",
    dict: "object",
}


def tool_schema(func: Callable, *, name: Optional[str] = None) -> dict:
    """The OpenAI-style ``{"type": "function", ...}`` schema of ``func``.

    Parameter types come from annotations (``str`` when absent or unknown);
    parameters without a default are required; the description is the
    docstring's first paragraph.

    >>> def shout(text: str, times: int = 1):
    ...     '''Repeat text in capitals.
    ...
    ...     More detail that the model does not need.'''
    >>> s = tool_schema(shout)
    >>> s['function']['name'], s['function']['description']
    ('shout', 'Repeat text in capitals.')
    >>> s['function']['parameters']['properties']['times']
    {'type': 'integer'}
    """
    sig = inspect.signature(func)
    properties, required = {}, []
    for p in sig.parameters.values():
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            continue
        annotation = getattr(p.annotation, "__origin__", p.annotation)
        properties[p.name] = {"type": _JSON_TYPES.get(annotation, "string")}
        if p.default is p.empty:
            required.append(p.name)
    doc = inspect.getdoc(func) or ""
    return {
        "type": "function",
        "function": {
            "name": name or func.__name__,
            "description": doc.split("\n\n")[0].strip(),
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }


@dataclass(frozen=True)
class ToolCall:
    """One call the model asked for, and what it got back."""

    name: str
    arguments: dict
    result: str


@dataclass(frozen=True)
class ToolRun:
    """The outcome of :func:`run_with_tools`.

    ``text`` is the model's last text, ``stop`` why the loop ended
    (``"answer"``: a reply with no tool call; ``"max_turns"``; ``"stopped"``:
    ``keep_going`` said no), ``turns`` the number of model calls, ``usage``
    their summed tokens, ``calls`` every tool call in order, and ``messages``
    the whole conversation (to continue it, or to log it).
    """

    text: str = ""
    stop: str = ""
    turns: int = 0
    usage: Usage = field(default_factory=Usage)
    calls: tuple = ()
    messages: tuple = field(default=(), repr=False)
    model: Optional[str] = None

    def __str__(self) -> str:
        return self.text


def _as_message(message: Any) -> dict:
    """The assistant message as a dict, keeping provider fields (Gemini's
    thought signatures must go back with the next request)."""
    if isinstance(message, Mapping):
        return dict(message)
    if hasattr(message, "model_dump"):
        return message.model_dump()
    return dict(vars(message))


def _call(tools: Mapping, name: str, arguments: Any, *, max_result_chars: int):
    """Run one tool call; any error becomes text the model can read."""
    try:
        args = (
            json.loads(arguments or "{}")
            if isinstance(arguments, str)
            else dict(arguments or {})
        )
    except (json.JSONDecodeError, TypeError, ValueError) as e:
        return {}, f"Error: the arguments are not valid JSON ({e})"
    if name not in tools:
        return args, f"Error: no tool named {name!r}; the tools are {sorted(tools)}"
    try:
        result = str(tools[name](**args))
    except Exception as e:  # the model sees the error and can try again
        result = f"Error: {type(e).__name__}: {e}"
    if len(result) > max_result_chars:
        result = (
            result[:max_result_chars]
            + f"\n... ({len(result) - max_result_chars} more characters cut)"
        )
    return args, result


def run_with_tools(
    prompt: Union[str, Iterable[dict]],
    tools: Union[Iterable[Callable], Mapping[str, Callable]],
    *,
    model: Optional[str] = None,
    max_turns: int = 20,
    keep_going: Optional[Callable[[ToolRun], bool]] = None,
    max_result_chars: int = 20_000,
    complete_func: Callable[..., Completion] = complete,
    **kwargs,
) -> ToolRun:
    """Send ``prompt`` with ``tools``, run the calls the model asks for, repeat.

    Args:
        prompt: A string (one user message) or a list of message dicts.
        tools: Python callables (named by ``__name__``) or a ``{name: callable}``
            mapping. Each must take JSON-able keyword arguments; its return value
            is sent back as text, and an exception as ``"Error: ..."``.
        model: As for :func:`aix.complete`; the model must support tool calls.
        max_turns: The most model calls before the loop gives up.
        keep_going: Called with the run so far after each turn of tool calls;
            returning ``False`` stops the loop (a cost cap, a deadline...).
        max_result_chars: A tool result longer than this is cut.
        complete_func: What makes one model call (``aix.complete``); a seam
            for tests and for other backends.
        **kwargs: Passed to every ``complete_func`` call (``max_tokens``, ...).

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
    """
    table = (
        dict(tools) if isinstance(tools, Mapping) else {f.__name__: f for f in tools}
    )
    schemas = [tool_schema(f, name=n) for n, f in table.items()]
    messages = (
        [{"role": "user", "content": prompt}]
        if isinstance(prompt, str)
        else list(prompt)
    )
    run = ToolRun(model=model)
    for turn in range(1, max_turns + 1):
        c = complete_func(messages, model=model, tools=schemas, **kwargs)
        choice = (_field(c.raw, "choices") or [None])[0]
        message = _field(choice, "message") or {"role": "assistant", "content": c.text}
        messages.append(_as_message(message))
        requested = _field(message, "tool_calls") or []
        calls = []
        for tc in requested:
            fn = _field(tc, "function")
            args, result = _call(
                table,
                _field(fn, "name"),
                _field(fn, "arguments"),
                max_result_chars=max_result_chars,
            )
            calls.append(ToolCall(_field(fn, "name"), args, result))
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": _field(tc, "id"),
                    "name": _field(fn, "name"),
                    "content": result,
                }
            )
        run = replace(
            run,
            text=c.text,
            turns=turn,
            usage=run.usage + (c.usage or Usage()),
            calls=run.calls + tuple(calls),
            messages=tuple(messages),
            model=c.model or run.model,
        )
        if not requested:
            return replace(run, stop="answer")
        if keep_going is not None and not keep_going(run):
            return replace(run, stop="stopped")
    return replace(run, stop="max_turns")


# What a Python subprocess needs to start, and nothing secret. On Windows, Python
# cannot even seed its hash randomization without SYSTEMROOT.
_SAFE_ENV = (
    "PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "PYENV_VERSION", "VIRTUAL_ENV",
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP",
    "USERPROFILE", "APPDATA", "LOCALAPPDATA",
)  # fmt: skip


def python_tool(
    *,
    cwd: Optional[Union[str, os.PathLike]] = None,
    timeout: float = 120,
    python: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    max_output_chars: int = 20_000,
) -> Callable[[str], str]:
    """A ``run_python(code)`` tool: runs a Python 3 program in a subprocess.

    Args:
        cwd: The folder it runs in (default: a new temporary folder).
        timeout: Seconds before the program is stopped.
        python: The interpreter (default: this one, so this environment's
            packages are importable).
        env: The program's environment (default: only ``PATH``, ``HOME``,
            locale, virtualenv and Windows system variables, so no API key
            reaches it).
        max_output_chars: Output past this is cut.

    Not a sandbox: the code runs as you, on this machine.

    >>> run_python = python_tool(timeout=30)
    >>> run_python("print(6 * 7)")
    '42\\n'
    >>> 'ZeroDivisionError' in run_python("1/0")
    True
    """
    folder = (
        os.fspath(cwd) if cwd is not None else tempfile.mkdtemp(prefix="aix-python-")
    )
    interpreter = python or sys.executable
    environment = (
        dict(env)
        if env is not None
        else {k: os.environ[k] for k in _SAFE_ENV if k in os.environ}
    )

    def run_python(code: str) -> str:
        """Run a Python 3 program and return what it prints (stdout, then stderr)."""
        try:
            p = subprocess.run(
                [interpreter, "-c", code],
                cwd=folder,
                env=environment,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return (
                f"Error: the program ran longer than {timeout} seconds and was stopped"
            )
        out = p.stdout + (p.stderr if p.stderr else "")
        if p.returncode:
            out += f"\n(exit code {p.returncode})"
        if len(out) > max_output_chars:
            out = (
                out[:max_output_chars]
                + f"\n... ({len(out) - max_output_chars} more characters cut)"
            )
        return out

    return run_python
