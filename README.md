# InsightFlow-AI
An intelligent multi-domain business analytics and decision support platform that transforms raw business data into actionable insights, interactive dashboards and automated reports using Python, Streamlit and Supabase.

> **Status: milestones 0 to 5 complete.** Working now: accounts (sign up, sign in, password reset and
> change, sign out) with one private workspace per user, dataset upload (CSV/XLSX with worksheet selection)
> saved to private storage, sample datasets, Prepare (profile, column types and meanings, data quality,
> cleaning with previews), Explore, an automatic dashboard for any dataset, the Analysis Builder with
> saved analyses, secure dataset deletion and Settings. Without Supabase secrets the app runs in local
> mode (session only). Ask Your Data and Reports are marked *Not built yet*.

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
  workspace.py          Per-session datasets: load, confirm meanings, cleaning recipe, working data
  ui/                   Design system (theme.py), shared components and session-state helpers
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

## Try it

Open the app, click **Try the sample data** on the home page, then explore Dashboard, Prepare,
Explore and Analysis Builder. Every number shows how it was calculated.

## Tests

```bash
pytest
```

Coverage is reported for the `insightflow` package. Tests marked `db` start a throwaway local
PostgreSQL instance and check the migration's Row Level Security; they are skipped when the
PostgreSQL binaries are missing or when run as root.

GitHub Actions runs the full suite on every push and pull request (`.github/workflows/tests.yml`).

## Deploy (Streamlit Community Cloud)

1. share.streamlit.io > **Create app** > **Deploy a public app from GitHub**.
2. Repository `19-pragati/InsightFlow-AI`, branch `main`, main file path `app.py`.
3. **Advanced settings**: Python version **3.12**; in **Secrets** paste:
   ```toml
   [supabase]
   url = "https://<project-ref>.supabase.co"
   publishable_key = "<publishable key from Supabase > Project Settings > API Keys>"
   ```
4. **Deploy**. Secrets can also be added later under the app's **Settings > Secrets**; the app restarts.
5. In Supabase: **Authentication > Sign In / Providers > Email**, turn off **Confirm email** for the demo
   (turn it back on before production use).

Database schema and policies are in `supabase/migrations/` and are already applied to the project.

## Security notes

- Never commit `.streamlit/secrets.toml`, `.env` files or real datasets; `.gitignore` blocks them.
- Only the publishable key is used by the app. Each browser session gets its own Supabase client.
- **Email confirmation is temporarily disabled for the interview demo. It must be re-enabled in
  Supabase Auth settings before any production use.**
- Migrations in `supabase/migrations/` are applied to the live project; isolation between users was tested
  on the live database (18 checks, rolled back) and locally on every CI run.
- Refreshing the browser tab starts a new Streamlit session, so you are signed out (no cookies are stored).
