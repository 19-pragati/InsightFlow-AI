# InsightFlow-AI
An intelligent multi-domain business analytics and decision support platform that transforms raw business data into actionable insights, interactive dashboards and automated reports using Python, Streamlit and Supabase.

> **Status: milestones 0 to 3 complete.** Project skeleton, synthetic demo data and the analytics
> engine (ingestion, type detection, profiling, validation, cleaning, the shared `run_query`
> calculation path, formatting and chart recommendations) are built and tested. The engine is
> wired into the UI in milestone 4; until then pages are marked *Not built yet*.

## Stack

Python · Streamlit · pandas · Plotly · OpenPyXL · Supabase (Auth, Postgres with RLS, private Storage) · Pytest · GitHub Actions · Streamlit Community Cloud

## Project layout

```text
app.py                  Streamlit entry point: page config, config and secrets, navigation
pages/                  One file per screen (UI only)
insightflow/
  config.py             Upload limits, thresholds and defaults (overridable via secrets [app])
  models.py             Shared dataclasses: ColumnMeta, Filter, Metric, QuerySpec, QueryResult, ...
  core/                 Analytics engine: pure pandas functions, no Streamlit or Supabase imports
  nlq/                  Ask Your Data: deterministic question parser (no eval/exec/SQL)
  templates/            Configuration-driven industry templates
  services/             Supabase client per session, auth, table access, storage
  ui/                   Shared Streamlit components and session-state helpers
data/samples/           Synthetic demo datasets only
supabase/migrations/    Versioned SQL (schema, RLS, private storage)
tests/                  Pytest suite (unit, structure, security, app smoke, database RLS)
```

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
streamlit run app.py
```

Without secrets the app runs in local mode. To enable Supabase, copy
`.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` (git-ignored) and fill in the
project URL and **publishable** key. The app refuses secret/service-role keys, because it
relies on Row Level Security.

## Tests

```bash
pytest
```

Coverage is reported for the `insightflow` package. Tests marked `db` start a throwaway local
PostgreSQL instance and check the migration's Row Level Security; they are skipped when the
PostgreSQL binaries are missing or when run as root.

GitHub Actions runs the full suite on every push and pull request (`.github/workflows/tests.yml`).

## Deploy (Streamlit Community Cloud)

1. New app, repository `19-pragati/InsightFlow-AI`, branch `main`, main file `app.py`, Python 3.12.
2. In **App settings > Secrets**, paste the `[supabase]` table from the example file with real values.

## Security notes

- Never commit `.streamlit/secrets.toml`, `.env` files or real datasets; `.gitignore` blocks them.
- Only the publishable key is used by the app. Each browser session gets its own Supabase client.
- **Email confirmation is temporarily disabled for the interview demo. It must be re-enabled in
  Supabase Auth settings before any production use.**
- The database migration in `supabase/migrations/` has not been applied to the live project yet.
