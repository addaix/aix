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
import signal
import subprocess
import sys
import tempfile
import time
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


#: The environment variable that marks a program as disposable for a machine-wide
#: memory guard, which may then stop it without asking when memory runs short. Every
#: program ``python_tool`` runs gets ``MEM_GUARD=disposable:<pid>``, ``<pid>`` being
#: the process that runs it: by convention a process is disposable while it, or a
#: process above it, carries the marker and the process the marker names is still
#: above it (so the mark does not spread to a server the program happens to start).
#: Pass ``env={..., "MEM_GUARD": ""}`` to opt a tool out.
MARKER_ENV = "MEM_GUARD"


def disposable_marker() -> dict:
    """``{MARKER_ENV: "disposable:<this process's pid>"}``, for a child's environment."""
    return {MARKER_ENV: f"disposable:{os.getpid()}"}


_BOOTSTRAP = """\
import resource, sys
try:  # Linux: be the first process the kernel's OOM killer takes
    with open("/proc/self/oom_score_adj", "w") as f:
        f.write("1000")
except OSError:
    pass
limit = int(sys.argv[1]) * 1024 * 1024
try:
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
except (ValueError, OSError):
    pass
code = sys.argv[2]
sys.argv = ["-c"]
exec(compile(code, "<string>", "exec"), {"__name__": "__main__"})
"""  # Linux enforces RLIMIT_AS; macOS does not, so the reaper below is the guard there


#: ``struct rusage_info_v2``: a 16-byte uuid, then eighteen ``uint64`` fields, of which
#: ``ri_phys_footprint`` is the eighth (``sys/resource.h``). The kernel writes the whole
#: struct, so the buffer must hold all of it (a short one is overrun); the headroom is
#: kept in case a later macOS grows the flavour.
_RUSAGE_INFO_V2 = 2
_RUSAGE_V2_SIZE = 16 + 8 * 18
_RUSAGE_BUFFER_SIZE = 2 * _RUSAGE_V2_SIZE
_PHYS_FOOTPRINT_OFFSET = 16 + 8 * 7


def _macos_footprint_bytes(pid: int) -> Optional[int]:
    """Physical footprint of ``pid`` in bytes (what Activity Monitor shows), or ``None``.

    RSS on macOS leaves out compressed and swapped pages, so a program growing on a
    short-of-memory machine can hold far more than its RSS; ``ri_phys_footprint`` counts
    them. Read through ``proc_pid_rusage`` with ``ctypes``: no dependency.
    """
    import ctypes
    import ctypes.util
    import struct

    libproc = ctypes.CDLL(ctypes.util.find_library("proc") or "libproc.dylib")
    buf = ctypes.create_string_buffer(_RUSAGE_BUFFER_SIZE)
    if libproc.proc_pid_rusage(pid, _RUSAGE_INFO_V2, buf) != 0:
        return None
    return struct.unpack_from("<Q", buf.raw, _PHYS_FOOTPRINT_OFFSET)[0]


def _footprint_mb(pid: int) -> Optional[float]:
    """Memory process ``pid`` holds in MB, or ``None`` if it cannot be read.

    macOS: the physical footprint. Linux: ``VmRSS + VmSwap``. Elsewhere, or when those
    cannot be read: psutil's RSS, then ``ps``'s.
    """
    if sys.platform == "darwin":
        try:
            nbytes = _macos_footprint_bytes(pid)
        except (OSError, AttributeError, ValueError):
            nbytes = None
        if nbytes is not None:
            return nbytes / 2**20
    status = f"/proc/{pid}/status"
    if os.path.exists(status):
        try:
            kb = {}
            with open(status) as f:
                for line in f:
                    if line.startswith(("VmRSS:", "VmSwap:")):
                        kb[line.split(":")[0]] = int(line.split()[1])
            if "VmRSS" in kb:
                return (kb["VmRSS"] + kb.get("VmSwap", 0)) / 1024
        except (OSError, ValueError):
            return None
    try:
        import psutil

        return psutil.Process(pid).memory_info().rss / 2**20
    except ImportError:
        pass
    except Exception:  # the process is gone
        return None
    if os.name == "posix":
        try:
            out = subprocess.run(
                ["ps", "-o", "rss=", "-p", str(pid)],
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout
            return int(out.strip()) / 1024 if out.strip() else None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return None
    return None


def _kill(proc: subprocess.Popen) -> None:
    """Kill the program and anything it started (its own process group on POSIX)."""
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except (ProcessLookupError, PermissionError, OSError):
        pass


EMPTY_OUTPUT_NOTE = "(the program printed nothing; use print() to show a value)"


def python_tool(
    *,
    cwd: Optional[Union[str, os.PathLike]] = None,
    timeout: float = 60,
    max_memory_mb: Optional[float] = 2048,
    python: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    max_output_chars: int = 20_000,
    poll_seconds: float = 0.2,
    empty_note: Optional[str] = EMPTY_OUTPUT_NOTE,
) -> Callable[[str], str]:
    """A ``run_python(code)`` tool: runs a Python 3 program in a subprocess.

    Args:
        cwd: The folder it runs in (default: a new temporary folder).
        timeout: Seconds before the program is stopped.
        max_memory_mb: Memory the program holds (macOS: physical footprint;
            Linux: RSS + swap) above which it is stopped
            (``None``: no cap). Checked every ``poll_seconds``; on Linux the
            address space is also capped (``RLIMIT_AS``), so an allocation past
            it fails at once with ``MemoryError``.
        python: The interpreter (default: this one, so this environment's
            packages are importable).
        env: The program's environment (default: only ``PATH``, ``HOME``,
            locale, virtualenv and Windows system variables, so no API key
            reaches it). :func:`disposable_marker` is added either way, marking
            the program for a machine-wide memory guard; on Linux the program
            also makes itself the OOM killer's first choice.
        max_output_chars: Output past this is cut.
        poll_seconds: How often the time and memory are checked.
        empty_note: What to return when the program exits normally with no
            output at all (default: a one-line reminder to ``print()``; a bare
            last expression is not shown, and a model that does not know it
            reruns the same program until it runs out of turns). ``None``
            returns the empty string.

    A stopped program's result starts with ``"Error: the program"`` and says
    which limit it hit, so the model can change its approach (and a caller can
    count such calls). Not a sandbox: the code runs as you, on this machine;
    the limits keep a runaway program (``permutations`` of 26 letters...) from
    taking the machine down, nothing more.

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
    base_env = (
        dict(env)
        if env is not None
        else {k: os.environ[k] for k in _SAFE_ENV if k in os.environ}
    )
    use_rlimit = bool(max_memory_mb) and sys.platform.startswith("linux")

    def run_python(code: str) -> str:
        """Run a Python 3 program and return what it prints (stdout, then stderr)."""
        argv = (
            [interpreter, "-c", _BOOTSTRAP, str(int(max_memory_mb)), code]
            if use_rlimit
            else [interpreter, "-c", code]
        )
        group = (
            {"start_new_session": True}
            if os.name == "posix"
            else {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
        )
        proc = subprocess.Popen(
            argv,
            cwd=folder,
            env={
                **disposable_marker(),
                **base_env,
            },  # the pid of the process running it
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            **group,
        )
        started, stopped = time.monotonic(), None
        while True:
            try:
                stdout, stderr = proc.communicate(timeout=poll_seconds)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() - started > timeout:
                    stopped = f"Error: the program ran longer than {timeout} seconds and was stopped"
                elif max_memory_mb and (_footprint_mb(proc.pid) or 0) > max_memory_mb:
                    stopped = f"Error: the program used more than {max_memory_mb} MB of memory and was stopped"
                if stopped:
                    _kill(proc)
                    stdout, stderr = proc.communicate()
                    break
        out = stdout + (stderr or "")
        if stopped:
            out = (out + "\n" if out else "") + stopped
        elif proc.returncode:
            out += f"\n(exit code {proc.returncode})"
        elif not out and empty_note is not None:
            out = empty_note
        if len(out) > max_output_chars:
            out = (
                out[:max_output_chars]
                + f"\n... ({len(out) - max_output_chars} more characters cut)"
            )
        return out

    return run_python
