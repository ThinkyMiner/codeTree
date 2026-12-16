"""Graph stores are closed deterministically.

Windows cannot delete .codetree/graph.db while its handle is open, so a temp
repo must close its store before the directory goes away. These assertions
hold on every platform; only the consequence of breaking them is
Windows-specific (WinError 32 on cleanup).
"""
from pathlib import Path

from codetree import server as server_mod
from codetree.server import create_server
from tests.temp_repo import temp_repo


def test_temp_repo_closes_graph_store():
    with temp_repo() as tmp:
        (Path(tmp) / "calc.py").write_text("def add(a, b):\n    return a + b\n")
        create_server(tmp)
        assert server_mod._OPEN_STORES, "server did not register its store"
    assert not server_mod._OPEN_STORES, "store outlived the temp repo"


def test_closed_store_releases_the_database(sample_repo):
    mcp = create_server(str(sample_repo))
    store = mcp._codetree_state.graph_store
    server_mod.close_all_stores()
    assert store._conn is None
    (sample_repo / ".codetree" / "graph.db").unlink()


def test_close_all_stores_is_idempotent(sample_repo):
    create_server(str(sample_repo))
    server_mod.close_all_stores()
    server_mod.close_all_stores()
    assert not server_mod._OPEN_STORES


def test_one_atexit_hook_for_many_servers(sample_repo, monkeypatch):
    registered = []
    monkeypatch.setattr("codetree.server.atexit.register", registered.append)
    monkeypatch.setattr(server_mod, "_ATEXIT_REGISTERED", False)
    create_server(str(sample_repo))
    create_server(str(sample_repo))
    assert registered == [server_mod.close_all_stores]
    assert len(server_mod._OPEN_STORES) == 2
