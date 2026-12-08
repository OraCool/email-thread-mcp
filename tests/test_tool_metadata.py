"""What tools/list tells a client about each tool."""

import asyncio

from email_thread_mcp.server import mcp


def _tools() -> list:
    return asyncio.run(mcp.list_tools())


def test_every_tool_is_read_only_and_closed_world() -> None:
    tools = _tools()
    assert len(tools) == 6
    for t in tools:
        assert t.annotations is not None, t.name
        assert t.annotations.model_dump(by_alias=True, exclude_none=True) == {
            "readOnlyHint": True, "openWorldHint": False}, t.name
