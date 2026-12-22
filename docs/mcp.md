# Read-only MCP server

`investment-signals mcp` serves portfolio tools on stdin and stdout. It does not open a network port. An OpenClaw assistant, or another MCP client, can call the tools and answer a chat question with the figures the tools return. The model writes the sentence. The tools compute the numbers.

The tools are read-only:

| Tool | What it returns |
| --- | --- |
| `portfolio_summary` | Total value, cash, and each holding's euro value and return. |
| `holding_return` | One holding's quantity, value, cost, and return versus cost. |
| `tax_year` | One year's realized gains and losses, the 1,000 euro rule, and the tax estimate. |
| `sale_preview` | The tax effect of selling a quantity at the latest euro price, with the same calculation as the dashboard's sale simulator: actual and deemed cost lot by lot, the 1,000 euro limit, and how losses are used. `fee_eur` and `account` are optional. The sale is not recorded. |
| `search_documents` | Local news and report excerpts. A document that tries to override the instructions is dropped and named. |

There is no buy, sell, or order tool.

## Start it

From a checkout, after the private portfolio exists:

```bash
uv run investment-signals mcp
```

The process reads `data/private/` the same way the dashboard does. On first start it copies the fictional examples there if those files are missing.

## Connect an OpenClaw assistant

OpenClaw starts a local MCP server from `mcp.servers`. Put the checkout path in `cwd`. Do not put an API key in this file.

```json
{
  "mcp": {
    "servers": {
      "investment-signals": {
        "command": "uv",
        "args": ["run", "investment-signals", "mcp"],
        "cwd": "/path/to/investment-signals"
      }
    }
  }
}
```

The same entry is in [`examples/openclaw-mcp.json`](../examples/openclaw-mcp.json). Then:

```bash
openclaw mcp add investment-signals --command uv --arg run --arg investment-signals --arg mcp --cwd /path/to/investment-signals
openclaw gateway restart
openclaw mcp list
```

Ask your OpenClaw assistant in its chat app, for example, for Pohjola Telecom's return or for the tax effect of selling 10 Pohjola Telecom shares. Tell the assistant to use the tool figures and not to invent a number. A sale preview does not record a trade. Nothing here is investment advice or tax advice.

## What leaves the machine

The MCP server itself stays on this machine. When an assistant answers, the tool result, including amounts, is part of the prompt that assistant's model sees. If that model is Poe or another external provider, that provider receives those portfolio figures. The dashboard brief is different: that prompt names companies and does not carry amounts. See [SECURITY.md](../SECURITY.md).
