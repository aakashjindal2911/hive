# Hive

Hive is an AI marketing team you run on your own computer. You write one campaign brief. A Chief of Staff agent turns it into a strategy, four specialist agents write the campaign at the same time, and a Brand Voice Guardian reviews every piece before you see it.

Try the built-in demo with sample copy, or use an OpenRouter key for live drafts.

## What you get from one brief

| Agent | What it hands over |
|---|---|
| Chief of Staff | Strategy: product name, audience, positioning, core message, call to action, tone, and a list of every assumption it made about your brief |
| Content Strategist | Content plan: pillars, a four-week calendar, and a flagship article |
| Social Media Manager | Social media pack: LinkedIn, X and Instagram posts with a two-week schedule |
| Email Marketer | Email sequence: four emails with subject lines, preview text and send timing |
| SEO Analyst | SEO brief: keywords by intent, landing page tags, content ideas, on-page checklist |
| Brand Voice Guardian | Brand review: a verdict on each piece, with the exact changes it asked for |

You can read each piece, copy it, ask its author for changes in your own words, approve it, and download the whole campaign as one Markdown file.

## How a campaign runs

```
brief + brand profile
        |
  Chief of Staff ........ one strategy that every agent must follow
        |
  +-----+------+-------+
Content  Social  Email   SEO ........ written in parallel, text streams in live
  +-----+------+-------+
        |
  Brand Voice Guardian .. approves each piece or sends it back with notes
        |
  flagged pieces are revised once, then the campaign is ready
```

Three things keep the pieces consistent:

1. **A brand profile.** You describe your company, audience, voice, facts the team may use, and things never to say. Every agent reads it before writing.
2. **A shared strategy.** Each specialist receives the original brief, the brand profile and the full strategy, not just a one-line task. They are told to use the exact product name and call to action from it.
3. **A review that acts.** Pieces the Guardian flags are rewritten with its notes. There is one round of revisions, then the user reviews the result.

Agents are told not to invent statistics, customers or prices, and not to leave fill-in blanks such as `[Brand Name]`. They are still AI models: read the copy before you publish it.

## Set up

Coding agents: start with [AGENTS.md](AGENTS.md). For a key-free demo, install the dependencies below and run `venv/bin/python app.py --demo --port 5050`. Open http://127.0.0.1:5050.


You need Python 3.10 or newer (built and tested on 3.12).

```bash
python3 -m venv venv
venv/bin/pip install -r requirements.txt
test -f .env || cp .env.example .env
```

Create a key at [openrouter.ai/keys](https://openrouter.ai/keys), put it in `.env` as `OPENROUTER_API_KEY`, then start Hive:

```bash
venv/bin/python app.py
```

Open http://127.0.0.1:5000, fill in **Brand profile**, and launch a campaign.

### Try it without a key

```bash
venv/bin/python app.py --demo
```

Demo mode runs the whole workflow with built-in sample copy. No AI model is called, nothing counts against your allowance, and every sample says it is a sample. It keeps its data in a separate `hive-demo.db`.

### Options

| Setting | Where | What it does |
|---|---|---|
| `OPENROUTER_API_KEY` | `.env` | Your OpenRouter key. Required unless you use `--demo`. |
| `HIVE_MODELS` | `.env` | Models to try, in order, separated by commas. |
| `HIVE_BASE_URL` | `.env` | Another OpenAI-compatible endpoint, if you do not use OpenRouter. |
| `HIVE_DB` | `.env` | Path of the SQLite file that stores campaigns and the brand profile. |
| `--port`, `--host`, `--db`, `--demo` | command line | `venv/bin/python app.py --help` lists them. |

## Running a campaign

- **Models and quota.** Check Integrations for model availability and the sidebar for remaining requests. A four-channel campaign uses at least six requests. Revisions and retries use more.
- **Privacy.** Keep Hive bound to localhost. In live mode, OpenRouter and the selected provider receive your brief and brand profile. Check their data policies before sharing sensitive material.
- **Review.** The Guardian checks brand consistency. Verify facts before using a draft. A configured webhook shares the campaign with the selected destination.

## Connect it to other tools

The interface is built on a JSON API that your other systems can use too.

```bash
curl -X POST http://127.0.0.1:5000/api/campaigns \
  -H "Content-Type: application/json" \
  -d '{"brief": "We are launching ...", "channels": ["content", "email"]}'
```

| Method | Address | What it does |
|---|---|---|
| `GET` | `/api/status` | Key status, today's allowance, model availability |
| `GET` | `/api/agents` | The team: names, roles and deliverables |
| `GET`, `PUT` | `/api/profile` | Read or update the brand profile |
| `GET` | `/api/campaigns` | Campaign history |
| `POST` | `/api/campaigns` | Start a campaign. Body: `brief`, optional `channels` (`content`, `social`, `email`, `seo`). Answers `202` with the campaign |
| `GET` | `/api/campaigns/{id}` | Progress, strategy and every piece, as Markdown and as HTML |
| `DELETE` | `/api/campaigns/{id}` | Delete a finished campaign |
| `GET` | `/api/campaigns/{id}/export.md` | The whole campaign as one Markdown file |
| `POST` | `/api/campaigns/{id}/deliverables/{piece}/revise` | Body: `feedback`. Rewrites one piece |
| `PUT` | `/api/campaigns/{id}/deliverables/{piece}/approval` | Body: `approved` (true or false) |
| `GET`, `PUT` | `/api/webhook` | Read or set the address Hive notifies |
| `POST` | `/api/webhook/test` | Send a test notification |

Errors come back as `{"error": "what went wrong"}` with a matching status code.

**Webhook.** Set an address under Integrations and Hive sends it a `campaign.completed` or `campaign.failed` event with the strategy and every piece when a campaign finishes. Point it at an automation tool to push copy into a document, a chat channel or a scheduler.

## Project layout

```
app.py              starts the server
hive/
  config.py         settings from .env
  store.py          SQLite storage for campaigns, pieces and settings
  llm.py            OpenRouter client: streaming, model fallback, plain-language errors
  agents.py         the six agents and their prompts
  engine.py         the pipeline: plan, write in parallel, review, revise
  render.py         Markdown to safe HTML, and the Markdown export
  webhook.py        outgoing notifications
  demo.py           sample content for demo mode and tests
  server.py         the JSON API and the web interface
  static/           the interface (plain HTML, CSS and JavaScript)
tests/              automated tests, run against a fake AI so they use no requests
```

A few design decisions worth knowing:

- **Work is saved as it happens.** Each agent's text is written to the database while it streams, so a page reload or a second browser tab shows the same live state. If the server stops mid-campaign, finished pieces are kept and the campaign is marked as stopped.
- **One failed piece does not sink a campaign.** The other pieces still finish, and the failed one can be written again on its own.
- **AI output is never trusted as HTML.** Markdown is rendered on the server with raw HTML switched off, and the page runs under a content security policy that blocks inline scripts.
- **The API key stays on the server.** No endpoint returns it.

The interface loads the Archivo typeface from Google Fonts and falls back to a system font when offline.

## Tests

```bash
venv/bin/pip install -r requirements-dev.txt
venv/bin/python -m pytest
```

The tests cover the pipeline (happy path, failed pieces, unreadable plans, skipped reviews, revisions), the OpenRouter client (streaming, fallback, rate limits, rejected keys), and the API (validation, export, approvals, webhook delivery, safe rendering). They use a fake AI and a local webhook receiver, and a local webhook receiver.

## License

[MIT](LICENSE)
