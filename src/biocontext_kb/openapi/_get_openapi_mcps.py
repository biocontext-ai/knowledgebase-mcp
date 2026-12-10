import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import httpx2
import yaml
from fastmcp import FastMCP
from fastmcp.server.providers.openapi import MCPType, RouteMap

from biocontext_kb.openapi._check_valid_mcp import check_valid_mcp

logger = logging.getLogger(__name__)

# Upper bound for downloading one OpenAPI spec, so a slow upstream cannot block server startup.
SCHEMA_DOWNLOAD_TIMEOUT = httpx2.Timeout(15.0, connect=5.0)

# Timeout for the requests the generated tools send to the upstream API.
API_REQUEST_TIMEOUT = httpx2.Timeout(30.0, connect=10.0)


async def _download_spec(client: httpx2.AsyncClient, schema: dict[str, Any]) -> dict[str, Any] | None:
    """Download and parse one OpenAPI spec, returning None if it cannot be used."""
    try:
        response = await client.get(schema["url"])
        response.raise_for_status()
    except httpx2.HTTPError as e:
        logger.error(f"Failed to download schema from {schema['url']}: {e}")
        return None

    try:
        if schema["type"] == "json":
            spec = json.loads(response.text)
        elif schema["type"] == "yaml":
            spec = yaml.safe_load(response.text)
        else:
            raise ValueError(f"Unsupported schema type: {schema['type']}")
    except (ValueError, yaml.YAMLError) as e:
        logger.error(f"Failed to parse schema from {schema['url']}: {e}")
        return None

    if not isinstance(spec, dict):
        logger.error(f"Schema from {schema['url']} is not an OpenAPI document")
        return None
    return spec


def _get_base_path(spec: dict[str, Any], schema: dict[str, Any]) -> str | None:
    """Return the first absolute server URL of the spec, else the `base` from the schema config."""
    servers = spec.get("servers")
    if isinstance(servers, list) and servers and str(servers[0].get("url", "")).startswith("http"):
        return servers[0]["url"]
    return schema.get("base") or None


async def get_openapi_mcps(schema_config_path: Path | None = None) -> list[FastMCP]:
    """Build one MCP server per OpenAPI schema listed in the config.

    Args:
        schema_config_path (Path | None): Schema config file. Defaults to the bundled config.yaml.

    Returns:
        list[FastMCP]: The MCP servers whose specs could be downloaded and whose names are valid.
    """
    schema_config_path = schema_config_path or Path(__file__).parent / "config.yaml"
    if not schema_config_path.exists():
        raise FileNotFoundError(f"Config file {schema_config_path} not found.")

    schema_config = yaml.safe_load(schema_config_path.read_text(encoding="utf-8"))
    openapi_mcps: list[FastMCP] = []

    schemas = schema_config.get("schemas", [])
    if not schemas:
        logger.warning("No OpenAPI schemas found in the configuration.")
        return openapi_mcps

    async with httpx2.AsyncClient(timeout=SCHEMA_DOWNLOAD_TIMEOUT, follow_redirects=True) as client:
        specs = await asyncio.gather(*(_download_spec(client, schema) for schema in schemas))

    tool_mapping = [
        RouteMap(
            methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
            pattern=r".*",
            mcp_type=MCPType.TOOL,
        ),
    ]

    for schema, spec in zip(schemas, specs, strict=True):
        if spec is None:
            continue

        base_path = _get_base_path(spec, schema)
        if not base_path:
            logger.error(f"Base path not found in schema: {schema['url']}")
            continue

        try:
            mcp = FastMCP.from_openapi(
                openapi_spec=spec,
                client=httpx2.AsyncClient(base_url=base_path, timeout=API_REQUEST_TIMEOUT),
                name=schema["name"],
                route_maps=tool_mapping,
                # Upstream APIs often return null where their spec declares a type,
                # so strict output schemas would make valid responses fail on the client.
                validate_output=False,
                version=spec.get("info", {}).get("version", "1.0.0"),
                instructions=spec.get("info", {}).get("description", ""),
            )
        except ValueError as e:
            logger.error(f"Skipping invalid OpenAPI schema from {schema['url']}: {str(e)[:300]}")
            continue

        if not await check_valid_mcp(mcp):
            continue

        openapi_mcps.append(mcp)

    return openapi_mcps
