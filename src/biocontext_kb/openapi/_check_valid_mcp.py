import logging

from fastmcp import FastMCP

from biocontext_kb.utils import slugify

logger = logging.getLogger(__name__)


async def check_valid_mcp(mcp: FastMCP) -> bool:
    """Check that all tools and resources are alphanumeric and at most 64 characters.

    Args:
        mcp (FastMCP): The OpenAPI-based MCP.

    Returns:
        bool: Whether the MCP server is valid.
    """
    tools = await mcp.list_tools()
    resources = await mcp.list_resources()
    templates = await mcp.list_resource_templates()

    prefix_length = len(slugify(mcp.name)) + 1

    keys = [*(t.name for t in tools), *(r.name for r in resources), *(t.name for t in templates)]
    if not keys:
        logger.error(f"No tools, resources, or templates found in MCP server {mcp.name}.")
        return False

    def is_valid_name(name: str) -> bool:
        """Check if the name is alphanumeric or contains only valid characters (a-z, A-Z, 0-9, _, -)."""
        return all(c.isalnum() or c in ["_", "-"] for c in name)

    for name in keys:
        if not is_valid_name(name) or (len(name) + prefix_length) > 64:
            logger.error(f"Invalid name `{name}` in MCP server {mcp.name}.")
            return False

    return True
