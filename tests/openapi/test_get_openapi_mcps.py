import json
from unittest.mock import AsyncMock, patch

import httpx2
import pytest
from fastmcp import FastMCP

from biocontext_kb.openapi import get_openapi_mcps
from biocontext_kb.openapi._get_openapi_mcps import _download_spec

SPEC = {
    "openapi": "3.0.0",
    "info": {"title": "Example", "version": "2.1.0", "description": "Example API"},
    "servers": [{"url": "https://api.example.org"}],
    "paths": {
        "/genes/{gene_id}": {
            "get": {
                "operationId": "get_gene_by_id",
                "parameters": [{"name": "gene_id", "in": "path", "required": True, "schema": {"type": "string"}}],
                "responses": {"200": {"description": "OK"}},
            }
        }
    },
}


@pytest.fixture
def schema_config(tmp_path):
    """Write a schema config with one JSON and one unreachable schema."""
    config = tmp_path / "config.yaml"
    config.write_text(
        "schemas:\n"
        "  - {id: example, name: Example API, url: https://api.example.org/openapi.json, type: json}\n"
        "  - {id: broken, name: Broken, url: https://broken.example.org/openapi.json, type: json}\n",
        encoding="utf-8",
    )
    return config


@pytest.mark.asyncio
async def test_get_openapi_mcps_builds_servers(schema_config):
    """Specs that download become FastMCP servers whose routes are tools; failed downloads are skipped."""

    async def fake_download(_client, schema):
        return SPEC if schema["id"] == "example" else None

    with patch("biocontext_kb.openapi._get_openapi_mcps._download_spec", AsyncMock(side_effect=fake_download)):
        mcps = await get_openapi_mcps(schema_config)

    assert len(mcps) == 1
    assert mcps[0].name == "Example API"
    assert [tool.name for tool in await mcps[0].list_tools()] == ["get_gene_by_id"]

    parent = FastMCP("Parent")
    parent.mount(mcps[0], namespace="example-api")
    assert [tool.name for tool in await parent.list_tools()] == ["example-api_get_gene_by_id"]


@pytest.mark.asyncio
async def test_get_openapi_mcps_empty_config(tmp_path):
    """An empty config yields no servers and makes no requests."""
    config = tmp_path / "config.yaml"
    config.write_text("schemas: []\n", encoding="utf-8")

    assert await get_openapi_mcps(config) == []


@pytest.mark.asyncio
async def test_download_spec_parses_json_and_yaml_and_skips_errors():
    """JSON and YAML specs are parsed; HTTP errors give None instead of raising."""

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/spec.json":
            return httpx2.Response(200, text=json.dumps(SPEC))
        if request.url.path == "/spec.yaml":
            return httpx2.Response(200, text="openapi: 3.0.0\ninfo: {title: Example}\n")
        return httpx2.Response(503)

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
        assert await _download_spec(client, {"url": "https://x.org/spec.json", "type": "json"}) == SPEC
        assert (await _download_spec(client, {"url": "https://x.org/spec.yaml", "type": "yaml"}))["info"] == {
            "title": "Example"
        }
        assert await _download_spec(client, {"url": "https://x.org/down", "type": "json"}) is None


@pytest.mark.asyncio
async def test_download_spec_skips_unparseable_spec():
    """A body that is not valid JSON or not a mapping gives None instead of raising."""

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, text="<html>not json</html>" if request.url.path == "/bad" else "[1, 2]")

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
        assert await _download_spec(client, {"url": "https://x.org/bad", "type": "json"}) is None
        assert await _download_spec(client, {"url": "https://x.org/list", "type": "json"}) is None


@pytest.mark.asyncio
async def test_get_openapi_mcps_skips_invalid_spec(schema_config):
    """A spec that FastMCP rejects is skipped, so the other schemas still load."""
    invalid = json.loads(json.dumps(SPEC))
    invalid["paths"]["/genes/{gene_id}"]["get"]["parameters"][0]["examples"] = "BRCA1"

    async def fake_download(_client, schema):
        return SPEC if schema["id"] == "example" else invalid

    with patch("biocontext_kb.openapi._get_openapi_mcps._download_spec", AsyncMock(side_effect=fake_download)):
        mcps = await get_openapi_mcps(schema_config)

    assert [mcp.name for mcp in mcps] == ["Example API"]


@pytest.mark.asyncio
async def test_get_openapi_mcps_output_schema_is_permissive(schema_config):
    """Response schemas from the spec are not enforced, because upstream APIs often return null for typed fields."""
    typed = json.loads(json.dumps(SPEC))
    typed["paths"]["/genes/{gene_id}"]["get"]["responses"]["200"]["content"] = {
        "application/json": {
            "schema": {"type": "object", "properties": {"symbol": {"type": "string"}}, "required": ["symbol"]}
        }
    }

    async def fake_download(_client, schema):
        return typed if schema["id"] == "example" else None

    with patch("biocontext_kb.openapi._get_openapi_mcps._download_spec", AsyncMock(side_effect=fake_download)):
        mcps = await get_openapi_mcps(schema_config)

    (tool,) = await mcps[0].list_tools()
    assert tool.output_schema == {"type": "object", "additionalProperties": True}
