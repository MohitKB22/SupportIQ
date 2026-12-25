# AI design

## Which engine answers

`AI_PROVIDER=auto` picks Claude if `ANTHROPIC_API_KEY` is set, then OpenAI, then built-in keyword rules. Every result stores and shows who made it. Rules are never presented as a model.

## New tickets

A background job predicts category, priority, team, sentiment and tags, each with a confidence and one sentence of explanation. Nothing changes until a person accepts. An organization can let category and team apply automatically above a chosen confidence, only where they are empty. Priority always needs a person. Accepting and rejecting are stored.

## Suggested resolutions

1. Published articles are split by heading, turned into vectors and stored with pgvector.
2. The ticket finds articles by vector and by words, and finds solved tickets that resemble it.
3. The model gets only those passages and must name its sources. Unknown source numbers are dropped.
4. Each step is marked: from the ticket, from an article, from a past ticket, or an unproven idea.

A customer never receives an internal article through this path.

## Assistant tools

The assistant can only use the tools in `app/ai/tools.py`. Each one checks the person's permission and their view of the ticket. Reading runs at once. Changing something creates a proposal: the person sees what will happen, and approving sends back a signed token that works once, for that person and that action, for a few minutes.

Text from tickets and articles is passed as data, with an instruction not to follow orders inside it. The approval step is the real protection, because it holds even if a model is fooled.

Calls are logged with tool, result and time. Private reasoning is neither requested nor stored.

## MCP

Create a token in Settings, Integrations. It carries your role. The server offers six tools that change nothing: ticket details, ticket search, SLA status, article search, related tickets and a drafted reply.

```json
{ "mcpServers": { "supportiq": {
  "command": "python", "args": ["-m", "app.mcp.server"], "cwd": "/path/to/supportiq/backend",
  "env": { "SUPPORTIQ_API_TOKEN": "siq_...", "DATABASE_URL": "postgresql+psycopg://..." } } } }
```

Over HTTP: `python -m app.mcp.server --transport streamable-http --port 8100`, with `Authorization: Bearer siq_...` on each request.
