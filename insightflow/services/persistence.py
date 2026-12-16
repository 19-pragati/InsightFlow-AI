"""Save, reopen, sync and securely delete datasets in the signed-in user's workspace.

Order of operations keeps storage and database consistent:

* Save: upload the original file, then insert the dataset row, then its columns and steps.
  If a later step fails, earlier ones are undone (row deleted, file removed).
* Delete: remove the stored file first, then the row (columns, steps and analyses cascade).
  If the file cannot be removed, nothing is deleted, so a row never points at a missing file
  that the user believes is gone, and no orphaned file is left behind silently.
"""

from __future__ import annotations

import copy
from typing import Any

from insightflow import workspace
from insightflow.services import repository, storage


class PersistenceError(RuntimeError):
    """Saving or loading failed; the message is safe to show to the user."""


def save_dataset(client: Any, workspace_id: str, dataset: workspace.SessionDataset) -> None:
    """Store a session dataset (original file, metadata, column settings, cleaning steps)."""
    if dataset.saved:
        return
    if not dataset.content:
        raise PersistenceError("The original file is not available in this session, so it cannot be saved.")
    path = storage.dataset_path(workspace_id, dataset.id, dataset.file_type)
    try:
        storage.upload(client, path, dataset.content, dataset.file_type)
    except storage.StorageError as exc:
        raise PersistenceError(str(exc)) from exc
    record = {
        "id": dataset.id, "workspace_id": workspace_id, "name": dataset.name[:200],
        "original_filename": dataset.filename[:255], "file_type": dataset.file_type, "sheet_name": dataset.sheet,
        "storage_path": path, "file_size_bytes": dataset.size_bytes, "row_count": dataset.rows,
        "column_count": len(dataset.columns), "status": "ready",
    }
    try:
        repository.insert_dataset(client, record)
    except repository.RepositoryError as exc:
        _quiet_remove(client, path)
        raise PersistenceError(str(exc)) from exc
    try:
        repository.replace_columns(client, dataset.id, workspace_id, dataset.columns)
        repository.replace_steps(client, dataset.id, workspace_id, dataset.steps)
    except repository.RepositoryError as exc:
        _quiet(lambda: repository.delete_dataset(client, dataset.id))
        _quiet_remove(client, path)
        raise PersistenceError(str(exc)) from exc
    dataset.saved = True


def open_dataset(client: Any, record: dict[str, Any]) -> workspace.SessionDataset:
    """Download a saved dataset and restore its column settings and cleaning steps."""
    try:
        content = storage.download(client, record["storage_path"])
        columns = repository.get_columns(client, record["id"])
        steps = repository.get_steps(client, record["id"])
    except (storage.StorageError, repository.RepositoryError) as exc:
        raise PersistenceError(str(exc)) from exc
    dataset = workspace.load_bytes(content, record["original_filename"], record.get("sheet_name"),
                                   name=record["name"])
    dataset.id = record["id"]
    dataset.saved = True
    detected = {m.name: m for m in dataset.columns}
    if columns and {m.name for m in columns} == set(detected):
        dataset.columns = columns  # the user's confirmed types and meanings win over re-detection
    dataset.steps = steps
    workspace.repair_recipe(dataset)
    return dataset


def sync_columns(client: Any, workspace_id: str, dataset: workspace.SessionDataset) -> None:
    if dataset.saved:
        try:
            repository.replace_columns(client, dataset.id, workspace_id, dataset.columns)
            repository.update_dataset(client, dataset.id, {"name": dataset.name[:200]})
        except repository.RepositoryError as exc:
            raise PersistenceError(str(exc)) from exc


def sync_steps(client: Any, workspace_id: str, dataset: workspace.SessionDataset) -> None:
    if dataset.saved:
        try:
            repository.replace_steps(client, dataset.id, workspace_id, copy.deepcopy(dataset.steps))
        except repository.RepositoryError as exc:
            raise PersistenceError(str(exc)) from exc


def delete_dataset(client: Any, record: dict[str, Any]) -> None:
    """Secure deletion: stored file first, then the row and everything that cascades from it."""
    try:
        storage.remove(client, [record["storage_path"]])
    except storage.StorageError as exc:
        raise PersistenceError(str(exc)) from exc
    try:
        repository.delete_dataset(client, record["id"])
    except repository.RepositoryError as exc:
        raise PersistenceError("The file was deleted but its record could not be removed. "
                               "Try deleting again to finish.") from exc


def _quiet(action) -> None:
    try:
        action()
    except Exception:  # noqa: BLE001 - best-effort clean-up after a failure already reported
        pass


def _quiet_remove(client: Any, path: str) -> None:
    _quiet(lambda: storage.remove(client, [path]))
