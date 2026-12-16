"""Static checks of the SQL migration (no database needed)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = sorted((ROOT / "supabase/migrations").glob("*.sql"))
SQL = "\n".join(p.read_text() for p in MIGRATIONS).lower()
TABLES = re.findall(r"create table public\.(\w+)", SQL)


def test_migration_files_are_numbered():
    assert MIGRATIONS
    assert all(re.match(r"^\d{14}_[a-z0-9_]+\.sql$", p.name) for p in MIGRATIONS)


def test_expected_tables():
    assert set(TABLES) == {
        "workspaces", "datasets", "dataset_columns",
        "cleaning_steps", "saved_analyses", "report_exports",
    }


def test_rls_enabled_and_policies_on_every_table():
    for table in TABLES:
        assert f"alter table public.{table} enable row level security" in re.sub(r"\s+", " ", SQL), table
        assert re.search(rf"create policy \w+ on public\.{table}\b", SQL), table


def test_anon_gets_nothing():
    assert not re.search(r"grant [^;]* to [^;]*\banon\b", SQL)
    assert "from anon, authenticated" in SQL


def test_private_bucket_and_four_storage_policies():
    assert re.search(r"'datasets',\s*'datasets',\s*false,\s*10485760", SQL)
    assert len(re.findall(r"create policy \w+ on storage\.objects", SQL)) == 4


def test_security_definer_functions_pin_search_path():
    for block in re.findall(r"create or replace function.*?\$\$", SQL, flags=re.S):
        if "security definer" in block:
            assert "set search_path = ''" in block
