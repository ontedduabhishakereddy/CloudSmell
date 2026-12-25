# cloudsmell MCP server

Lets coding agents (Cursor, Claude Code, any MCP client) scan code for cloud
smells while they write it.

## Tools

| Tool | Input | Output |
|------|-------|--------|
| `cloudsmell_scan` | `paths`: list of files/directories (absolute, or relative to the workspace) | `{"findings": [...], "waived": N, "blocking": true/false}` |
| `cloudsmell_explain` | `rule_id`, e.g. `CS-001` | name, severity, plain-English description, fix hint |

Findings use the same format as `cloudsmell scan`. Enabled rules and waivers
come from the workspace's `.cloudcostguard.yml`. `blocking` is true when an
error-severity smell would block a commit.

## Install

```bash
cd /path/to/CloudSmell
python -m venv .venv
.venv/bin/pip install -e ".[mcp]"
```

This installs the `cloudsmell-mcp` command (stdio transport).

## Cursor

Add to `.cursor/mcp.json` in your project (or `~/.cursor/mcp.json` for all projects):

```json
{
  "mcpServers": {
    "cloudsmell": {
      "command": "/path/to/CloudSmell/.venv/bin/cloudsmell-mcp",
      "env": { "CLOUDSMELL_WORKSPACE": "${workspaceFolder}" }
    }
  }
}
```

Restart Cursor (or reload MCP servers in Settings → MCP). Then ask the agent,
for example: *"Scan src/ with cloudsmell_scan and fix any CS-001 findings."*

## Claude Code

```bash
claude mcp add cloudsmell --env CLOUDSMELL_WORKSPACE="$PWD" -- /path/to/CloudSmell/.venv/bin/cloudsmell-mcp
```

## Other MCP clients

Run `/path/to/CloudSmell/.venv/bin/cloudsmell-mcp` as a stdio server and
set `CLOUDSMELL_WORKSPACE` to the project folder. Without it, relative paths
resolve against the server's working directory.
