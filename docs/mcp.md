# MCP Configuration

Quesen speaks the Model Context Protocol at `https://api.senueren.co.za/mcp`
(stateless Streamable HTTP). Any MCP client that supports Streamable HTTP can call
`quesen.validate`, `quesen.simulate`, `quesen.report`, `quesen.health`, and
`quesen.version` as tools.

These five tools are the v1 scoring engine (`PROCEED` / `REVIEW` / `SKIP`). The MCP surface
does **not** expose the TSC v2 authority decision (`POST /tsc/validate`), so a tool call
over MCP returns no `input_snapshot_hash`, no `commit_sha` and no signed receipt. For
signed, verifiable decisions use the HTTP API.

---

## Hosted MCP (Smithery / MCP.so / any Streamable HTTP client)

Hosted MCP requires no local install. Point your client at the production URL
and supply your API key as a header. Any MCP client that supports Streamable
HTTP works.

```json
{
  "mcpServers": {
    "quesen": {
      "type": "http",
      "url": "https://api.senueren.co.za/mcp",
      "headers": {
        "X-API-Key": "YOUR_KEY"
      }
    }
  }
}
```

Client hints:

- **Smithery.ai** — install via the Smithery listing (one-click). Smithery
  discovers this endpoint from [`smithery.yaml`](../smithery.yaml).
- **MCP.so** — discovers via [`mcp.json`](../mcp.json).
- **Claude Desktop ≥ 0.7** — supports HTTP MCP servers natively; use the JSON
  snippet above in `claude_desktop_config.json`.

---

## Access rules on the hosted endpoint

| Call | API key |
| --- | --- |
| `initialize`, `tools/list`, `ping`, `quesen.health`, `quesen.version` | Not required |
| `quesen.validate`, `quesen.simulate` | Not required today. Rate limited, not metered |
| `quesen.report` | **Required** (`X-API-Key`). Without a valid key the call returns JSON-RPC error `-32001` |

- The endpoint is rate limited per client address: 120 calls per minute by default. A
  batch costs one call per item. Over the limit the server answers HTTP `429` with
  `Retry-After: 60`.
- A JSON-RPC batch may hold at most 20 calls. A larger batch is refused with HTTP `400`.

---

## Local stdio

There is no installable local stdio server today. The `quesen-sdk` package on PyPI is an
HTTP client and verifier; it does not contain `quesen.mcp_server`, so
`python -m quesen.mcp_server` does not work after `pip install quesen-sdk`. The stdio
entries in [`mcp.json`](../mcp.json) and [`smithery.yaml`](../smithery.yaml) describe a
local engine build that is not distributed. Use the hosted Streamable HTTP endpoint above.

---

## Available tools (5)

- **`quesen.validate`** — the deterministic risk verdict. Returns `PROCEED`,
  `REVIEW`, or `SKIP` with `risk_score`, `confidence`, and
  `conflict_triggers`.
- **`quesen.simulate`** — counterfactual scoring with weight / threshold
  overrides. Same output shape as `quesen.validate` plus a delta.
- **`quesen.report`** — post-trade outcome feedback. Feeds the Conflict Matrix
  admission pipeline. Requires an API key on the hosted endpoint.
- **`quesen.health`** — liveness probe. Returns `engine_version` and transport
  metadata. No auth required.
- **`quesen.version`** — full engine configuration: weights, thresholds,
  protocol version, feature flags. No auth required.

---

## Registry listings

Quesen's manifests target the following autonomous-discovery registries. See
[`registries.md`](registries.md) for live state per registry.

- **Smithery** · [`smithery.yaml`](../smithery.yaml) is the source of truth.
- **MCP.so** · [`mcp.json`](../mcp.json) is the source of truth.
- **Awesome MCP Servers** · PR to https://github.com/punkpeye/awesome-mcp-servers.

See also [`.well-known/ai-plugin.json`](../.well-known/ai-plugin.json) for the
OpenAI plugin manifest.
