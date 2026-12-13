"""MCP stdio entry point for read-only CIR research queries."""
from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from research_service import ResearchService

service = ResearchService()
server = FastMCP("CIR Research MCP")


@server.tool()
def pinned(project_id: str, commit_sha: str, record_id: str | None = None) -> dict:
    """Read a verified research snapshot at an exact immutable commit SHA."""
    return service.pinned(project_id, commit_sha, record_id)


@server.tool()
def latest(project_id: str, record_id: str | None = None) -> dict:
    """Resolve the repository's current default-branch commit, then read its exact snapshot."""
    return service.latest(project_id, record_id)


@server.tool()
def delta(project_id: str, before_commit: str, after_commit: str) -> dict:
    """Compare records in two immutable, verified snapshots for one research project."""
    return service.delta(project_id, before_commit, after_commit)


if __name__ == "__main__":
    server.run(transport="stdio")
