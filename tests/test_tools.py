"""Tests for aix.tools: run_with_tools, tool_schema and python_tool."""

import os
from types import SimpleNamespace as NS

import pytest

import aix
from aix.chat import Completion, Usage
from aix.tools import python_tool, run_with_tools, tool_schema


def _reply(message, usage=None):
    return Completion.from_response({"choices": [{"message": message}], "usage": usage})


def _call(name, arguments, id_="c1"):
    return {"id": id_, "type": "function", "function": {"name": name, "arguments": arguments}}


def _script(*messages):
    """A fake complete_func that plays the given assistant messages in order."""
    seen = []

    def fake(messages_so_far, **kwargs):
        seen.append(kwargs)
        return _reply(messages[len(seen) - 1], {"prompt_tokens": 10, "completion_tokens": 2})

    fake.seen = seen
    return fake


def add(a: int, b: int):
    """Add two integers."""
    return a + b


def test_exported():
    assert aix.run_with_tools is run_with_tools and aix.python_tool is python_tool


def test_schema_types_and_required():
    def f(text: str, n: int = 1, ratio: float = 0.5, flag: bool = False, items: list = None, other=None):
        """Do f."""

    params = tool_schema(f)["function"]["parameters"]
    assert params["required"] == ["text"]
    assert [params["properties"][k]["type"] for k in params["properties"]] == [
        "string", "integer", "number", "boolean", "array", "string"
    ]


def test_loop_runs_calls_and_sums_usage():
    fake = _script(
        {"role": "assistant", "content": None, "tool_calls": [_call("add", '{"a": 2, "b": 3}')]},
        {"role": "assistant", "content": "5"},
    )
    run = run_with_tools("2+3?", [add], complete_func=fake, max_tokens=50)
    assert (run.text, run.stop, run.turns) == ("5", "answer", 2)
    assert run.calls[0].arguments == {"a": 2, "b": 3} and run.calls[0].result == "5"
    assert run.usage == Usage(20, 4, 24)
    assert fake.seen[0]["max_tokens"] == 50 and fake.seen[0]["tools"][0]["function"]["name"] == "add"
    roles = [m["role"] for m in run.messages]
    assert roles == ["user", "assistant", "tool", "assistant"]
    assert run.messages[2]["tool_call_id"] == "c1"


def test_object_shaped_messages():
    tc = NS(id="x", function=NS(name="add", arguments='{"a": 1, "b": 1}'))
    msgs = [NS(role="assistant", content=None, tool_calls=[tc]), NS(role="assistant", content="2", tool_calls=None)]
    it = iter(msgs)

    def fake(messages, **kw):
        return Completion.from_response(NS(choices=[NS(message=next(it), finish_reason="stop")], usage=None, model="m"))

    run = run_with_tools("1+1?", {"add": add}, complete_func=fake)
    assert run.text == "2" and run.model == "m" and run.calls[0].result == "2"


@pytest.mark.parametrize(
    "call, expected",
    [
        (_call("nope", "{}"), "no tool named 'nope'"),
        (_call("add", "{not json"), "not valid JSON"),
        (_call("add", '{"a": 1}'), "TypeError"),
    ],
)
def test_errors_go_back_to_the_model(call, expected):
    fake = _script({"role": "assistant", "content": None, "tool_calls": [call]}, {"role": "assistant", "content": "ok"})
    run = run_with_tools("x", [add], complete_func=fake)
    assert expected in run.calls[0].result and run.stop == "answer"


def test_max_turns_and_keep_going():
    asking = {"role": "assistant", "content": "", "tool_calls": [_call("add", '{"a": 1, "b": 2}')]}
    run = run_with_tools("x", [add], complete_func=_script(asking, asking, asking), max_turns=2)
    assert (run.stop, run.turns, len(run.calls)) == ("max_turns", 2, 2)
    run = run_with_tools("x", [add], complete_func=_script(asking, asking), keep_going=lambda r: r.turns < 1)
    assert (run.stop, run.turns) == ("stopped", 1)


def test_long_results_are_cut():
    def big():
        """Big."""
        return "y" * 100

    fake = _script({"role": "assistant", "content": None, "tool_calls": [_call("big", "{}")]}, {"role": "assistant", "content": "k"})
    run = run_with_tools("x", [big], complete_func=fake, max_result_chars=10)
    assert run.calls[0].result.startswith("y" * 10 + "\n... (90 more")


def test_python_tool_runs_in_its_folder_without_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("SOME_API_KEY", "secret")
    run_python = python_tool(cwd=tmp_path, timeout=30)
    out = run_python("import os; open('f.txt','w').write('hi'); print(os.environ.get('SOME_API_KEY'))")
    assert out == "None\n" and (tmp_path / "f.txt").read_text() == "hi"


def test_python_tool_marks_its_programs_disposable(tmp_path):
    from aix.tools import _SAFE_ENV

    base = {k: os.environ[k] for k in _SAFE_ENV if k in os.environ}  # Windows needs SYSTEMROOT
    show = "import os; print(os.environ.get('MEM_GUARD'))"
    mark = f"disposable:{os.getpid()}\n"  # names the process that ran it
    assert python_tool(cwd=tmp_path, timeout=30)(show) == mark
    assert python_tool(cwd=tmp_path, timeout=30, env=base)(show) == mark
    opted_out = python_tool(cwd=tmp_path, timeout=30, env={**base, "MEM_GUARD": ""})
    assert opted_out(show) == "\n"


def test_python_tool_errors_and_timeout():
    run_python = python_tool(timeout=1)
    assert "(exit code 1)" in run_python("raise SystemExit(1)")
    out = run_python("print('started', flush=True); import time; time.sleep(5)")
    assert out.startswith("started") and out.endswith("longer than 1 seconds and was stopped")


def test_python_tool_notes_a_program_that_printed_nothing(tmp_path):
    from aix.tools import EMPTY_OUTPUT_NOTE

    bare = "x = 1\nx"  # a bare last expression prints nothing in a script
    assert python_tool(cwd=tmp_path, timeout=30)(bare) == EMPTY_OUTPUT_NOTE
    assert python_tool(cwd=tmp_path, timeout=30, empty_note="nothing")(bare) == "nothing"
    assert python_tool(cwd=tmp_path, timeout=30, empty_note=None)(bare) == ""
    # a program that printed, or failed, is left alone
    assert python_tool(cwd=tmp_path, timeout=30)("print('hi')") == "hi\n"
    assert "(exit code 3)" in python_tool(cwd=tmp_path, timeout=30)("raise SystemExit(3)")
    assert python_tool(cwd=tmp_path, timeout=30)("print(end='')") == EMPTY_OUTPUT_NOTE


def test_python_tool_stops_a_program_that_eats_memory():
    if os.name != "posix":
        pytest.importorskip("psutil")  # the reaper reads memory with psutil on Windows
    run_python = python_tool(timeout=30, max_memory_mb=150)
    out = run_python("import time; x = bytearray(400 * 2**20); x[::4096] = b'1' * len(x[::4096]); time.sleep(20)")
    assert "MemoryError" in out or "more than 150 MB of memory and was stopped" in out


def test_python_tool_kills_what_the_program_started():
    if os.name != "posix":
        pytest.skip("process groups are POSIX")
    run_python = python_tool(timeout=1)
    code = "import subprocess, sys, time; p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); print(p.pid, flush=True); time.sleep(30)"
    child = int(run_python(code).split()[0])
    import time
    time.sleep(0.5)
    with pytest.raises(ProcessLookupError):
        os.kill(child, 0)


# ------------------------------------------------------------- memory footprint


def test_footprint_of_a_live_process_is_at_least_what_it_holds():
    from aix.tools import _footprint_mb

    if os.name != "posix":
        pytest.importorskip("psutil")  # the only reader on Windows
    mb = _footprint_mb(os.getpid())
    assert mb is not None and mb > 10  # a Python interpreter holds more than 10 MB
    held = bytearray(50 * 2**20)
    held[::4096] = b"1" * len(held[::4096])
    assert _footprint_mb(os.getpid()) >= mb + 40
    del held


def test_footprint_of_a_missing_process_is_none():
    from aix.tools import _footprint_mb

    if os.name != "posix":
        pytest.importorskip("psutil")
    assert _footprint_mb(2**22 + 12345) is None


def test_footprint_on_linux_counts_swap(monkeypatch, tmp_path):
    import builtins
    import aix.tools as tools

    status = "Name:\tx\nVmRSS:\t   2048 kB\nVmSwap:\t   1024 kB\n"
    monkeypatch.setattr(tools.sys, "platform", "linux")
    monkeypatch.setattr(tools.os.path, "exists", lambda p: p == "/proc/42/status")
    real_open = builtins.open
    monkeypatch.setattr(
        builtins,
        "open",
        lambda p, *a, **k: __import__("io").StringIO(status)
        if p == "/proc/42/status"
        else real_open(p, *a, **k),
    )
    assert tools._footprint_mb(42) == pytest.approx(3.0)  # (2048 + 1024) kB


def test_footprint_on_macos_reads_ri_phys_footprint(monkeypatch):
    """The macOS branch with ``ctypes`` faked (a real-Mac check is not done here): the
    footprint is the ``uint64`` at byte 72 of ``rusage_info_v2``, read as bytes -> MB."""
    import ctypes
    import struct
    import aix.tools as tools

    assert tools._PHYS_FOOTPRINT_OFFSET == 72 and tools._RUSAGE_V2_SIZE == 160
    asked = []

    class FakeLibproc:
        def proc_pid_rusage(self, pid, flavor, buf):
            asked.append((pid, flavor, len(buf)))
            struct.pack_into("<Q", buf, 64, 111 * 2**20)  # ri_resident_size: not it
            struct.pack_into("<Q", buf, 72, 300 * 2**20)  # ri_phys_footprint
            return 0

    monkeypatch.setattr(tools.sys, "platform", "darwin")
    monkeypatch.setattr(ctypes, "CDLL", lambda name: FakeLibproc())
    assert tools._footprint_mb(1234) == pytest.approx(300.0)
    assert asked == [(1234, 2, tools._RUSAGE_BUFFER_SIZE)]


def test_footprint_on_macos_falls_back_when_libproc_fails(monkeypatch):
    import ctypes
    import aix.tools as tools

    class Failing:
        def proc_pid_rusage(self, *a):
            return -1

    monkeypatch.setattr(tools.sys, "platform", "darwin")
    monkeypatch.setattr(ctypes, "CDLL", lambda name: Failing())
    mb = tools._footprint_mb(os.getpid())  # falls through to /proc, psutil or ps
    assert mb is None or mb > 0


def test_the_reaper_alone_stops_a_program_past_the_cap(monkeypatch):
    """Without RLIMIT_AS (as on macOS) only the reaper guards the cap."""
    if os.name != "posix":
        pytest.skip("POSIX only")
    import aix.tools as tools

    monkeypatch.setattr(tools.sys, "platform", "freebsd")  # no RLIMIT_AS, no libproc
    run_python = python_tool(timeout=30, max_memory_mb=150)
    out = run_python("import time; x = bytearray(400 * 2**20); x[::4096] = b'1' * len(x[::4096]); time.sleep(20)")
    assert "more than 150 MB of memory and was stopped" in out


def test_the_rusage_buffer_holds_the_whole_struct_the_kernel_writes():
    """``proc_pid_rusage`` writes all of ``rusage_info_v2`` (160 bytes): a shorter buffer
    is overrun. Measured with a sentinel, on macOS only."""
    import ctypes
    import ctypes.util
    import os
    import sys

    import pytest

    from aix import tools

    if sys.platform != "darwin":
        pytest.skip("proc_pid_rusage is macOS only")
    lib = ctypes.CDLL(ctypes.util.find_library("proc") or "libproc.dylib")
    buf = ctypes.create_string_buffer(b"\xaa" * 512, 512)
    assert lib.proc_pid_rusage(os.getpid(), tools._RUSAGE_INFO_V2, buf) == 0
    written = max(i for i, b in enumerate(buf.raw) if b != 0xAA) + 1
    assert written <= tools._RUSAGE_V2_SIZE <= tools._RUSAGE_BUFFER_SIZE
