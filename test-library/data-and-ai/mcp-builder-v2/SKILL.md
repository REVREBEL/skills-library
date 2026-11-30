# MCP Builder v2

A faster way to build MCP servers using FastMCP.

## Steps

1. Install FastMCP: `pip install fastmcp`
2. Create server: `from fastmcp import FastMCP; mcp = FastMCP("my-server")`
4. Add tools: `@mcp.tool()` decorator
5. Run: `mcp.run()`

## Configuration

- Transport: stdio (default) or HTTP
- Port: 8080 for HTTP mode