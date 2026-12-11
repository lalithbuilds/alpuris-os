"""ALPURIS OS MCP control-plane server.

Wraps the local city HTTP API (server.py) as five MCP tools over JSON-RPC
2.0 stdio. Pure standard library, zero dependencies.

Run with: python3 -m mcp_server.server
"""
