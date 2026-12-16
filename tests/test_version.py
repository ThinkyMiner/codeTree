"""codetree reports one version everywhere.

__init__.py said 0.1.0 while pyproject.toml said 0.2.0, and clients saw
neither: without a version, FastMCP reports its own in serverInfo.
"""
import asyncio
from importlib.metadata import version

from fastmcp import Client

import codetree
from codetree.server import create_server


def test_package_metadata_matches_dunder_version():
    assert version("mcp-server-codetree") == codetree.__version__


def _server_info(mcp):
    async def fetch():
        async with Client(mcp) as client:
            info = getattr(client, "server_info", None)  # FastMCP 4
            if info is None:  # FastMCP 3: the initialize result carries it
                info = client.initialize_result.serverInfo
            return info
    return asyncio.run(fetch())


def test_server_reports_codetree_version(sample_repo):
    info = _server_info(create_server(str(sample_repo)))
    assert info.name == "codetree"
    assert info.version == codetree.__version__
