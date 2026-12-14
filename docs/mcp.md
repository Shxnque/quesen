# MCP Configuration

Quesen speaks the Model Context Protocol at `https://api.senueren.co.za/mcp`
(stateless Streamable HTTP). Any MCP client that supports Streamable HTTP can call the
eight tools below (the live list is at `GET /mcp/tools`).

There are two different engines behind these tools. Do not confuse them:

- **`quesen.tsc_validate`** is the TSC v2 authority decision (`PASS` / `REVIEW` / `BLOCK` /
  `SKIP`). It runs the same code as `POST /tsc/validate` and returns the same response,
  including `input_snapshot_hash`, `commit_sha`, the v1 `signature` and the signed
  `envelope`. Use this one to decide whether an agent action may proceed.
- **`quesen.validate`** and **`quesen.simulate`** are the older v1 token-risk scoring engine
  (`PROCEED` / `REVIEW` / `SKIP`). They return no signed receipt and do not evaluate a
  security context.

Execution grants ([`execution-grants.md`](execution-grants.md)) are available over MCP as
**`quesen.grant_request`** and **`quesen.grant_consume`**. They run the same code as
`POST /tsc/grants` and `POST /tsc/grants/consume` and need an API key.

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
| `quesen.tsc_validate` | **Required** (`X-API-Key`), same key, per-key rate limit and metering as `POST /tsc/validate`. Without a valid key: JSON-RPC error `-32001` |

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

## Available tools (8)

The input schema of every tool is returned by JSON-RPC `tools/list`. The same catalogue is
readable without an MCP client at `GET https://api.senueren.co.za/mcp/tools`.

- **`quesen.tsc_validate`** — TSC v2 decision. The `arguments` object is the request body
  of `POST /tsc/validate` (`tsc_version: "2.0"`, `subject`, `action`, `provenance`, ...).
  The result carries the full response in `structuredContent` and as JSON text.
  `REVIEW`, `BLOCK` and `SKIP` are normal results (`isError: false`); invalid input returns
  the typed error envelope with `isError: true`. Requires an API key.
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
