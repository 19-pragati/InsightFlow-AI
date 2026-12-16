"""Upload, download and delete original dataset files in the private ``datasets`` bucket.

Paths are always ``{workspace_id}/{dataset_id}/original.{csv|xlsx}``; storage policies only
allow a user to touch paths whose first folder is their own workspace.
"""

from __future__ import annotations

from typing import Any

BUCKET = "datasets"
CONTENT_TYPES = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


class StorageError(RuntimeError):
    """A storage call failed; the message is safe to show to the user."""


def dataset_path(workspace_id: str, dataset_id: str, file_type: str) -> str:
    if file_type not in CONTENT_TYPES:
        raise StorageError("Only CSV and XLSX files can be stored.")
    return f"{workspace_id}/{dataset_id}/original.{file_type}"


def upload(client: Any, path: str, content: bytes, file_type: str) -> None:
    try:
        client.storage.from_(BUCKET).upload(
            path, content, {"content-type": CONTENT_TYPES[file_type], "upsert": "false"})
    except Exception as exc:  # noqa: BLE001
        raise StorageError("Could not save the file to your workspace. Try again.") from exc


def download(client: Any, path: str) -> bytes:
    try:
        return client.storage.from_(BUCKET).download(path)
    except Exception as exc:  # noqa: BLE001
        raise StorageError("Could not open the stored file. It may have been deleted.") from exc


def remove(client: Any, paths: list[str]) -> None:
    try:
        client.storage.from_(BUCKET).remove(paths)
    except Exception as exc:  # noqa: BLE001
        raise StorageError("Could not delete the stored file. Nothing was deleted; try again.") from exc
