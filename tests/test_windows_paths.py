"""Paths work with either separator.

Index keys are POSIX (``pkg/mod.py``) on every platform. They used to be built
with ``str(Path.relative_to(...))``, which gives backslashes on Windows, so the
documented ``pkg/mod.py`` form failed there for every file in a subfolder.
Agents also pass ``pkg\\mod.py`` on any platform, which is how these tests
exercise the same lookups on Linux and macOS.
"""
import subprocess
import threading

import pytest

from codetree import index_state
from codetree.indexer import Indexer
from codetree.server import create_server


def _tool(mcp, name):
    return mcp.local_provider._components[f"tool:{name}@"].fn


def _git(cwd, *args):
    subprocess.run(
        ["git", "-c", "user.email=test@test.com", "-c", "user.name=Test", *args],
        cwd=cwd, capture_output=True, text=True, timeout=30, check=True,
    )


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "mod.py").write_text(
        "import os\n"
        "\n"
        "def add(a, b):\n"
        "    return a + b\n"
        "\n"
        "def helper():\n"
        "    return add(1, 2)\n"
    )
    (root / "tests").mkdir()
    (root / "tests" / "test_mod.py").write_text(
        "from pkg.mod import add\n"
        "\n"
        "def test_add():\n"
        "    assert add(1, 2) == 3\n"
    )
    (root / ".gitignore").write_text(".codetree/\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    return root


class TestIndexKeys:
    def test_keys_are_posix(self, repo):
        idx = Indexer(repo)
        idx.build()
        assert "pkg/mod.py" in idx._index
        assert not any("\\" in key for key in idx._index)

    @pytest.mark.parametrize("path", ["pkg/mod.py", "pkg\\mod.py"])
    def test_lookups_accept_either_separator(self, repo, path):
        idx = Indexer(repo)
        idx.build()
        assert idx.get_entry(path) is not None
        assert idx.get_skeleton(path)
        assert idx.get_symbol(path, "add") is not None
        assert idx.get_call_graph(path, "helper")["calls"]


# (tool, kwargs for a given path): every tool that takes a file path.
TOOL_CASES = [
    ("get_file_skeleton", lambda p: {"file_path": p}),
    ("get_symbol", lambda p: {"file_path": p, "symbol_name": "add"}),
    ("get_call_graph", lambda p: {"file_path": p, "function_name": "helper"}),
    ("get_imports", lambda p: {"file_path": p}),
    ("get_skeletons", lambda p: {"file_paths": [p]}),
    ("get_symbols", lambda p: {"symbols": [{"file_path": p, "symbol_name": "add"}]}),
    ("get_complexity", lambda p: {"file_path": p, "function_name": "add"}),
    ("find_dead_code", lambda p: {"file_path": p}),
    ("get_blast_radius", lambda p: {"file_path": p, "symbol_name": "add"}),
    ("detect_clones", lambda p: {"file_path": p}),
    ("find_tests", lambda p: {"file_path": p, "symbol_name": "add"}),
    ("analyze_dataflow", lambda p: {"file_path": p, "function_name": "helper"}),
    ("analyze_dataflow", lambda p: {"file_path": p, "function_name": "helper", "mode": "cross_taint"}),
    ("get_dependency_graph", lambda p: {"file_path": p}),
    ("git_history", lambda p: {"mode": "blame", "file_path": p}),
    ("suggest_docs", lambda p: {"file_path": p}),
    ("resolve_symbol", lambda p: {"query": "add", "path_hint": p}),
    ("search_graph", lambda p: {"file_pattern": p}),
]


def _separator_blind(result) -> str:
    """Results may echo the requested path back; compare them without it."""
    return str(result).replace("\\\\", "/").replace("\\", "/")


@pytest.mark.parametrize(
    "tool, kwargs", TOOL_CASES,
    ids=[f"{name}-{i}" for i, (name, _) in enumerate(TOOL_CASES)],
)
def test_tools_accept_backslash_paths(repo, tool, kwargs):
    fn = _tool(create_server(str(repo)), tool)

    expected = fn(**kwargs("pkg/mod.py"))
    assert "not found" not in str(expected).lower()
    assert not (isinstance(expected, dict) and "error" in expected)

    assert _separator_blind(fn(**kwargs("pkg\\mod.py"))) == _separator_blind(expected)


def test_backslash_traversal_is_rejected(repo):
    # On Linux and macOS a backslash is an ordinary filename character, so the
    # path must be checked in the POSIX form the tools go on to use.
    result = _tool(create_server(str(repo)), "get_file_skeleton")(
        file_path="..\\..\\etc\\passwd")
    assert "outside the repo root" in result


@pytest.fixture
def gate(monkeypatch):
    """Hold the background index thread until released; join it after."""
    release = threading.Event()
    started = []
    original_index_file = Indexer.index_file
    original_start = index_state.IndexState.start_background

    def gated_index_file(self, path, mtime=None):
        if threading.current_thread().name == "codetree-index":
            release.wait(10)
        return original_index_file(self, path, mtime)

    def tracking_start(self):
        started.append(self)
        original_start(self)

    monkeypatch.setattr(Indexer, "index_file", gated_index_file)
    monkeypatch.setattr(index_state.IndexState, "start_background", tracking_start)
    yield release
    release.set()
    for state in started:
        if state._thread is not None:
            state._thread.join(15)


def test_on_demand_parsing_accepts_backslash_path(repo, gate):
    # While the first index runs, single-file tools parse on demand and look
    # the argument up in the discovered set, which holds POSIX keys.
    mcp = create_server(str(repo), background=True)
    state = mcp._codetree_state
    assert state.files_ready.wait(10)
    assert not state.index_ready.is_set(), "the gate should hold the full index back"

    result = _tool(mcp, "get_file_skeleton")(file_path="pkg\\mod.py")

    assert "add" in result
