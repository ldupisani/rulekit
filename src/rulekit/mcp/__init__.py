"""Model Context Protocol (MCP) stdio server for the RuleKit authoring workbench."""

from __future__ import annotations

from .server import GenerationMCPServer, serve_stdio

__all__ = ["GenerationMCPServer", "serve_stdio"]
