# Hive

Hive turns one brief into campaign drafts. Users review and export the copy. See README.md for the API.

## Run locally

Use Python 3.10+ from the repo root. On Windows use `py -3` and `venv\Scripts\python.exe`.

```sh
python3 -m venv venv
venv/bin/python -m pip install -r requirements-dev.txt
venv/bin/python -m pytest -q
venv/bin/python app.py --demo --port 5050
```

Open http://127.0.0.1:5050. Check `/api/status` for `"demo": true`. Launch a sample brief and verify all four drafts are ready. Demo uses sample copy and a separate database.

For live use, stop demo. If .env is absent, copy .env.example to .env. Have the user enter OPENROUTER_API_KEY locally. Restart without --demo and check Integrations. Never display or commit keys. Ask before running live campaigns. They send inputs to providers and use quota.

## Change safely

- app.py starts Flask/Waitress. Keep it on localhost. Anyone with network access to the app can use it.
- hive/engine.py runs strategy → parallel specialists → brand review → one revision. Prompts live in hive/agents.py.
- hive/server.py handles HTTP, hive/store.py handles SQLite, and hive/llm.py handles model calls.
- Keep Markdown headings aligned across prompts, hive/demo.py and hive/static/app.js. No frontend build. Keep raw HTML disabled in hive/render.py.
- Run pytest after changes. Use demo mode for UI checks.
