"""In-memory stand-in for the parts of supabase-py the app uses (auth, tables, storage).

It mirrors the call shapes exactly (``client.table(t).select("*").eq(...).order(...).execute()``,
``client.storage.from_(b).upload(path, bytes, options)``, ``client.auth.sign_in_with_password``)
and scopes every table and storage call to the signed-in user's workspace, like RLS does.
Failures can be injected with ``fail_on`` to test clean-up paths.
"""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any


class FakeError(Exception):
    pass


@dataclass
class _Response:
    data: list[dict[str, Any]]


class _Query:
    def __init__(self, client: FakeSupabase, table: str):
        self.client, self.table, self.op, self.payload = client, table, "select", None
        self.filters: list[tuple[str, Any]] = []
        self.ordering: tuple[str, bool] | None = None
        self.max_rows: int | None = None

    def select(self, _columns: str = "*"):
        self.op = "select"
        return self

    def insert(self, rows):
        self.op, self.payload = "insert", rows if isinstance(rows, list) else [rows]
        return self

    def update(self, fields):
        self.op, self.payload = "update", fields
        return self

    def delete(self):
        self.op = "delete"
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def order(self, column, desc=False):
        self.ordering = (column, desc)
        return self

    def limit(self, n):
        self.max_rows = n
        return self

    def execute(self) -> _Response:
        return self.client._execute(self)


class _Bucket:
    def __init__(self, client: FakeSupabase, name: str):
        self.client, self.name = client, name

    def upload(self, path, file, file_options=None):
        self.client._check("upload")
        self.client._own_path(path)
        if path in self.client.files:
            raise FakeError("The resource already exists")
        self.client.files[path] = bytes(file)
        return SimpleNamespace(path=path)

    def download(self, path, options=None, query_params=None):
        self.client._check("download")
        self.client._own_path(path)
        if path not in self.client.files:
            raise FakeError("Object not found")
        return self.client.files[path]

    def remove(self, paths):
        self.client._check("remove")
        removed = []
        for path in paths:
            self.client._own_path(path)
            if self.client.files.pop(path, None) is not None:
                removed.append({"name": path})
        return removed


class _Auth:
    def __init__(self, client: FakeSupabase):
        self.client = client

    def sign_up(self, credentials):
        self.client._check("sign_up")
        email = credentials["email"]
        if email in self.client.accounts:
            user = SimpleNamespace(id=self.client.accounts[email]["id"], email=email, identities=[])
            return SimpleNamespace(user=user, session=None)
        user_id = str(uuid.uuid4())
        self.client.accounts[email] = {"id": user_id, "password": credentials["password"]}
        self.client.rows["workspaces"].append({
            "id": str(uuid.uuid4()), "owner_id": user_id, "name": "My workspace",
            "settings": {"currency": "INR", "date_format": "DD/MM/YYYY"}, "created_at": _now(),
        })
        session = None if self.client.confirm_email else SimpleNamespace(access_token="t")
        if session:
            self.client.current_user = user_id
        return SimpleNamespace(user=SimpleNamespace(id=user_id, email=email, identities=[{"provider": "email"}]),
                               session=session)

    def sign_in_with_password(self, credentials):
        self.client._check("sign_in")
        account = self.client.accounts.get(credentials["email"])
        if not account or account["password"] != credentials["password"]:
            raise FakeError("Invalid login credentials")
        self.client.current_user = account["id"]
        return SimpleNamespace(user=SimpleNamespace(id=account["id"], email=credentials["email"]),
                               session=SimpleNamespace(access_token="t"))

    def sign_out(self, options=None):
        self.client.current_user = None

    def reset_password_for_email(self, email, options=None):
        self.client.reset_requests.append(email)

    def update_user(self, attributes):
        for account in self.client.accounts.values():
            if account["id"] == self.client.current_user:
                account["password"] = attributes["password"]
        return SimpleNamespace(user=None)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class FakeSupabase:
    confirm_email: bool = False
    rows: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: {
        t: [] for t in ("workspaces", "datasets", "dataset_columns", "cleaning_steps", "saved_analyses", "report_exports")})
    files: dict[str, bytes] = field(default_factory=dict)
    accounts: dict[str, dict[str, str]] = field(default_factory=dict)
    reset_requests: list[str] = field(default_factory=list)
    current_user: str | None = None
    fail_on: set[str] = field(default_factory=set)

    def __post_init__(self):
        self.auth = _Auth(self)
        self.storage = SimpleNamespace(from_=lambda name: _Bucket(self, name))

    def table(self, name: str) -> _Query:
        return _Query(self, name)

    # --- RLS-like scoping ------------------------------------------------------------------
    def _workspace_ids(self) -> set[str]:
        return {w["id"] for w in self.rows["workspaces"] if w["owner_id"] == self.current_user}

    def _visible(self, table: str, row: dict[str, Any]) -> bool:
        if table == "workspaces":
            return row["owner_id"] == self.current_user
        return row.get("workspace_id") in self._workspace_ids()

    def _own_path(self, path: str) -> None:
        if path.split("/", 1)[0] not in self._workspace_ids():
            raise FakeError("new row violates row-level security policy")

    def _check(self, op: str) -> None:
        if op in self.fail_on:
            raise FakeError(f"injected failure: {op}")

    def _execute(self, q: _Query) -> _Response:
        self._check(f"{q.op}:{q.table}")
        if self.current_user is None:
            raise FakeError("permission denied (not signed in)")
        table = self.rows[q.table]
        if q.op == "insert":
            out = []
            for row in q.payload:
                row = {"id": str(uuid.uuid4()), "created_at": _now(), **copy.deepcopy(row)}
                if not self._visible(q.table, row):
                    raise FakeError("new row violates row-level security policy")
                table.append(row)
                out.append(copy.deepcopy(row))
            return _Response(out)
        matches = [r for r in table if self._visible(q.table, r) and all(r.get(c) == v for c, v in q.filters)]
        if q.op == "select":
            if q.ordering:
                column = q.ordering[0]
                matches.sort(key=lambda r: (r.get(column) is None, r.get(column)), reverse=q.ordering[1])
            if q.max_rows is not None:
                matches = matches[: q.max_rows]
            return _Response(copy.deepcopy(matches))
        if q.op == "update":
            for r in matches:
                r.update(copy.deepcopy(q.payload))
            return _Response(copy.deepcopy(matches))
        if q.op == "delete":
            ids = {id(r) for r in matches}
            self.rows[q.table] = [r for r in table if id(r) not in ids]
            if q.table == "datasets":  # cascade like the real foreign keys
                gone = {r["id"] for r in matches}
                for child in ("dataset_columns", "cleaning_steps", "saved_analyses", "report_exports"):
                    self.rows[child] = [r for r in self.rows[child] if r["dataset_id"] not in gone]
            return _Response(copy.deepcopy(matches))
        raise FakeError(f"unsupported op {q.op}")
