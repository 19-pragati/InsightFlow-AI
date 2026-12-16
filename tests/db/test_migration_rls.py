"""Applies the migration to a throwaway local PostgreSQL and checks cross-user isolation.

Supabase's auth and storage schemas are replaced by minimal stand-ins (supabase_stubs.sql).
Skipped when PostgreSQL binaries are unavailable or when running as root (initdb refuses).
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.db

ROOT = Path(__file__).resolve().parents[2]
A = "00000000-0000-0000-0000-00000000000a"
B = "00000000-0000-0000-0000-00000000000b"
DS = "11111111-1111-1111-1111-111111111111"


def pg_bin() -> Path | None:
    found = shutil.which("initdb")
    if found:
        return Path(found).parent
    candidates = sorted(glob.glob("/usr/lib/postgresql/*/bin/initdb"))
    return Path(candidates[-1]).parent if candidates else None


BIN = pg_bin()
if BIN is None:
    pytest.skip("PostgreSQL binaries not found", allow_module_level=True)
if hasattr(os, "geteuid") and os.geteuid() == 0:
    pytest.skip("initdb cannot run as root", allow_module_level=True)


@pytest.fixture(scope="module")
def psql(tmp_path_factory):
    base = tmp_path_factory.mktemp("pg")
    data, sock = base / "data", base / "sock"
    sock.mkdir()
    subprocess.run([BIN / "initdb", "-D", data, "-A", "trust", "-U", "postgres"],
                   check=True, capture_output=True)
    subprocess.run([BIN / "pg_ctl", "-D", data, "-w", "-l", base / "log",
                    "-o", f"-k {sock} -c listen_addresses=''", "start"],
                   check=True, capture_output=True)

    def run(sql: str, user: str | None = None, *, files: list[Path] | None = None):
        prefix = ""
        if user is not None:
            prefix = f"set role authenticated; set request.jwt.claim.sub = '{user}'; "
        elif user is None and sql and sql.startswith("@anon "):
            prefix, sql = "set role anon; ", sql[6:]
        psql_bin = str(BIN / "psql") if (BIN / "psql").exists() else "psql"
        cmd = [psql_bin, "-h", str(sock), "-U", "postgres", "-X", "-q", "-A", "-t",
               "-v", "ON_ERROR_STOP=1"]
        for f in files or []:
            cmd += ["-f", str(f)]
        if sql:
            cmd += ["-c", prefix + sql]
        return subprocess.run(cmd, capture_output=True, text=True)

    stubs = ROOT / "tests/db/supabase_stubs.sql"
    migrations = sorted((ROOT / "supabase/migrations").glob("*.sql"))
    result = run("", files=[stubs, *migrations])
    assert result.returncode == 0, result.stderr
    yield run
    subprocess.run([BIN / "pg_ctl", "-D", data, "-m", "fast", "stop"], capture_output=True)


def value(result) -> str:
    assert result.returncode == 0, result.stderr
    return result.stdout.strip().splitlines()[-1] if result.stdout.strip() else ""


def workspace_of(psql, user):
    return value(psql("select id from public.workspaces", user))


@pytest.fixture(scope="module")
def seeded(psql):
    assert value(psql(f"insert into auth.users values ('{B}', 'b@example.test'); select count(*) from public.workspaces")) == "2"
    wa = workspace_of(psql, A)
    statements = (
        f"insert into public.datasets (id, workspace_id, name, original_filename, file_type, storage_path, "
        f"file_size_bytes, row_count, column_count) values ('{DS}', '{wa}', 'Sales', 's.csv', 'csv', "
        f"'{wa}/{DS}/original.csv', 100, 10, 3); "
        f"insert into public.dataset_columns (dataset_id, workspace_id, position, column_name, original_label, "
        f"detected_type, type_confidence) values ('{DS}', '{wa}', 0, 'amount', 'Amount', 'currency', 0.98); "
        f"insert into public.saved_analyses (dataset_id, workspace_id, name, source, query_spec) "
        f"values ('{DS}', '{wa}', 'Top regions', 'builder', '{{}}'); "
        f"insert into storage.objects (bucket_id, name) values ('datasets', '{wa}/{DS}/original.csv')"
    )
    result = psql(statements, A)
    assert result.returncode == 0, result.stderr
    return {"wa": wa, "wb": workspace_of(psql, B)}


def test_backfill_and_signup_trigger_create_one_workspace_each(psql, seeded):
    assert seeded["wa"] and seeded["wb"] and seeded["wa"] != seeded["wb"]


@pytest.mark.parametrize("table", ["workspaces", "datasets", "dataset_columns", "saved_analyses"])
def test_owner_sees_own_rows(psql, seeded, table):
    assert value(psql(f"select count(*) from public.{table}", A)) == "1"


@pytest.mark.parametrize("table", ["datasets", "dataset_columns", "saved_analyses", "cleaning_steps", "report_exports"])
def test_other_user_sees_nothing(psql, seeded, table):
    assert value(psql(f"select count(*) from public.{table}", B)) == "0"


def test_other_user_cannot_see_storage_object(psql, seeded):
    assert value(psql("select count(*) from storage.objects", A)) == "1"
    assert value(psql("select count(*) from storage.objects", B)) == "0"


def test_other_user_cannot_write_into_foreign_workspace(psql, seeded):
    wa, wb = seeded["wa"], seeded["wb"]
    attempts = [
        # dataset in A's workspace
        ("row-level security", f"insert into public.datasets (id, workspace_id, name, original_filename, file_type, storage_path, "
        f"file_size_bytes, row_count, column_count) values ('22222222-2222-2222-2222-222222222222', '{wa}', 'x', "
        f"'x.csv', 'csv', '{wa}/22222222-2222-2222-2222-222222222222/original.csv', 1, 1, 1)"),
        # attach a column to A's dataset from B's workspace (blocked by the composite FK)
        ("dataset_columns_dataset_fk", f"insert into public.dataset_columns (dataset_id, workspace_id, position, column_name, original_label, "
        f"detected_type, type_confidence) values ('{DS}', '{wb}', 1, 'x', 'x', 'text', 1)"),
        # upload into A's folder
        ("row-level security", f"insert into storage.objects (bucket_id, name) values ('datasets', '{wa}/hack/original.csv')"),
        # a second workspace
        ("permission denied", f"insert into public.workspaces (owner_id) values ('{B}')"),
        # own workspace but a storage path pointing into A's folder
        ("datasets_storage_path_in_workspace", f"insert into public.datasets (id, workspace_id, name, original_filename, file_type, storage_path, "
        f"file_size_bytes, row_count, column_count) values ('33333333-3333-3333-3333-333333333333', '{wb}', 'x', "
        f"'x.csv', 'csv', '{wa}/33333333-3333-3333-3333-333333333333/original.csv', 1, 1, 1)"),
        # move own workspace to another owner
        ("row-level security", f"update public.workspaces set owner_id = '{A}'"),
    ]
    for expected, sql in attempts:
        result = psql(sql, B)
        assert result.returncode != 0, sql
        assert expected in result.stderr, (sql, result.stderr)


def test_other_user_updates_and_deletes_change_nothing(psql, seeded):
    assert psql("update public.datasets set name = 'changed'", B).returncode == 0
    assert psql("delete from public.datasets", B).returncode == 0
    assert psql("delete from storage.objects", B).returncode == 0
    assert value(psql("select name from public.datasets")) == "Sales"
    assert value(psql("select count(*) from storage.objects")) == "1"


def test_anon_has_no_table_access(psql, seeded):
    for table in ("datasets", "workspaces"):
        result = psql(f"@anon select count(*) from public.{table}")
        assert result.returncode != 0 and "permission denied" in result.stderr


def test_owner_delete_cascades_to_child_rows(psql, seeded):
    assert psql(f"delete from public.datasets where id = '{DS}'", A).returncode == 0
    assert value(psql("select count(*) from public.dataset_columns")) == "0"
    assert value(psql("select count(*) from public.saved_analyses")) == "0"
