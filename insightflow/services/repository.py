"""Table reads and writes for workspaces, datasets, columns, cleaning steps and saved analyses.

All calls go through the signed-in session's client, so Row Level Security limits every
query to the user's own workspace. Functions return plain dicts / lists and raise
:class:`RepositoryError` with a user-facing message when the database refuses or fails.
"""

from __future__ import annotations

from typing import Any

from insightflow.models import CleaningStep, ColumnMeta

DETECTION_KEYS = ("format", "ratio", "ambiguous", "order", "native", "currency", "user_set", "confirmed_order")


class RepositoryError(RuntimeError):
    """A database call failed; the message is safe to show to the user."""


def _run(query: Any, action: str) -> list[dict[str, Any]]:
    try:
        response = query.execute()
    except Exception as exc:  # noqa: BLE001 - converted to a user-facing message
        raise RepositoryError(f"Could not {action}. Your changes are kept in this session; try again.") from exc
    return list(getattr(response, "data", None) or [])


# --- workspaces ---------------------------------------------------------------------------

def get_workspace(client: Any) -> dict[str, Any]:
    rows = _run(client.table("workspaces").select("*").limit(1), "load your workspace")
    if not rows:
        raise RepositoryError("Your workspace was not found. Sign out and sign in again.")
    return rows[0]


def update_workspace(client: Any, workspace_id: str, *, name: str | None = None,
                     settings: dict[str, Any] | None = None) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    if name is not None:
        name = name.strip()
        if not 1 <= len(name) <= 100:
            raise RepositoryError("The workspace name must be 1 to 100 characters.")
        fields["name"] = name
    if settings is not None:
        fields["settings"] = settings
    rows = _run(client.table("workspaces").update(fields).eq("id", workspace_id), "save your settings")
    return rows[0] if rows else fields


# --- datasets -----------------------------------------------------------------------------

def list_datasets(client: Any, workspace_id: str) -> list[dict[str, Any]]:
    query = client.table("datasets").select("*").eq("workspace_id", workspace_id).order("created_at", desc=True)
    return _run(query, "load your datasets")


def insert_dataset(client: Any, record: dict[str, Any]) -> dict[str, Any]:
    rows = _run(client.table("datasets").insert(record), "save the dataset")
    return rows[0] if rows else record


def update_dataset(client: Any, dataset_id: str, fields: dict[str, Any]) -> None:
    _run(client.table("datasets").update(fields).eq("id", dataset_id), "update the dataset")


def delete_dataset(client: Any, dataset_id: str) -> None:
    """Deletes the row; columns, cleaning steps, analyses and exports cascade in the database."""
    _run(client.table("datasets").delete().eq("id", dataset_id), "delete the dataset")


# --- columns --------------------------------------------------------------------------------

def column_to_row(meta: ColumnMeta, position: int, dataset_id: str, workspace_id: str) -> dict[str, Any]:
    detection = {k: v for k, v in meta.profile.get("detection", {}).items() if k in DETECTION_KEYS}
    profile = {"detection": detection}
    if meta.profile.get("role_reason"):
        profile["role_reason"] = meta.profile["role_reason"]
    return {
        "dataset_id": dataset_id, "workspace_id": workspace_id, "position": position,
        "column_name": meta.name, "original_label": meta.label, "detected_type": meta.detected_type,
        "type_confidence": round(float(meta.type_confidence), 3),
        "semantic_role": meta.role, "role_confidence": None if meta.role_confidence is None else round(float(meta.role_confidence), 3),
        "role_confirmed": bool(meta.role_confirmed and meta.role), "profile": profile,
    }


def row_to_column(row: dict[str, Any]) -> ColumnMeta:
    return ColumnMeta(
        name=row["column_name"], label=row["original_label"], detected_type=row["detected_type"],
        type_confidence=float(row["type_confidence"]), role=row.get("semantic_role"),
        role_confidence=None if row.get("role_confidence") is None else float(row["role_confidence"]),
        role_confirmed=bool(row.get("role_confirmed")), profile=dict(row.get("profile") or {}),
    )


def replace_columns(client: Any, dataset_id: str, workspace_id: str, columns: list[ColumnMeta]) -> None:
    _run(client.table("dataset_columns").delete().eq("dataset_id", dataset_id), "save the column settings")
    rows = [column_to_row(m, i, dataset_id, workspace_id) for i, m in enumerate(columns)]
    if rows:
        _run(client.table("dataset_columns").insert(rows), "save the column settings")


def get_columns(client: Any, dataset_id: str) -> list[ColumnMeta]:
    rows = _run(client.table("dataset_columns").select("*").eq("dataset_id", dataset_id).order("position"),
                "load the column settings")
    return [row_to_column(r) for r in rows]


# --- cleaning steps -------------------------------------------------------------------------

def replace_steps(client: Any, dataset_id: str, workspace_id: str, steps: list[CleaningStep]) -> None:
    _run(client.table("cleaning_steps").delete().eq("dataset_id", dataset_id), "save the cleaning steps")
    rows = [{"dataset_id": dataset_id, "workspace_id": workspace_id, "step_order": i + 1,
             "operation": s.operation, "params": s.params, "is_active": s.is_active} for i, s in enumerate(steps)]
    if rows:
        _run(client.table("cleaning_steps").insert(rows), "save the cleaning steps")


def get_steps(client: Any, dataset_id: str) -> list[CleaningStep]:
    rows = _run(client.table("cleaning_steps").select("*").eq("dataset_id", dataset_id).order("step_order"),
                "load the cleaning steps")
    return [CleaningStep(r["operation"], dict(r.get("params") or {}), bool(r.get("is_active", True))) for r in rows]


# --- saved analyses -------------------------------------------------------------------------

def list_analyses(client: Any, dataset_id: str) -> list[dict[str, Any]]:
    query = client.table("saved_analyses").select("*").eq("dataset_id", dataset_id).order("created_at", desc=True)
    return _run(query, "load your saved analyses")


def save_analysis(client: Any, *, dataset_id: str, workspace_id: str, name: str, source: str,
                  query_spec: dict[str, Any], chart_spec: dict[str, Any] | None = None,
                  question_text: str | None = None) -> dict[str, Any]:
    name = name.strip()
    if not 1 <= len(name) <= 200:
        raise RepositoryError("Give the analysis a name of 1 to 200 characters.")
    record = {"dataset_id": dataset_id, "workspace_id": workspace_id, "name": name, "source": source,
              "query_spec": query_spec, "chart_spec": chart_spec or {}, "question_text": question_text}
    rows = _run(client.table("saved_analyses").insert(record), "save the analysis")
    return rows[0] if rows else record


def delete_analysis(client: Any, analysis_id: str) -> None:
    _run(client.table("saved_analyses").delete().eq("id", analysis_id), "delete the analysis")
