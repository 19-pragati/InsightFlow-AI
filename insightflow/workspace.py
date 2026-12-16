"""Per-session dataset management: load, confirm column meanings, clean, and get working data.

Pure Python (no Streamlit import): the UI passes ``st.session_state`` as ``state``. Until
milestone 5 adds accounts and storage, datasets live only in the browser session.

The original rows (``raw``) are never modified. The working data is always
``apply_recipe(coerce(raw, columns), steps)`` and is cached per dataset by a signature
of the column settings and the recipe.
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from collections.abc import MutableMapping
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from insightflow.config import AppConfig, load_config
from insightflow.core.cleaning import apply_recipe, apply_step, recipe_hash
from insightflow.core.detection import coerce, detect_columns, detect_date_order, detect_type, suggest_roles
from insightflow.core.ingestion import read_file
from insightflow.core.profiling import profile_dataset
from insightflow.core.validation import Issue, validate
from insightflow.models import DETECTED_TYPES, CleaningStep, ColumnMeta

SAMPLES = Path(__file__).resolve().parents[1] / "data" / "samples"
DATASETS_KEY = "datasets"
ACTIVE_KEY = "active_dataset"
MAX_SESSION_DATASETS = 5

DEMOS: dict[str, dict[str, Any]] = {
    "retail": {"file": "retail_orders.csv", "sheet": None, "title": "Retail orders",
               "description": "12 months of online orders: customers, products, categories, cities and payments."},
    "hr": {"file": "hr_attendance.xlsx", "sheet": "Attendance", "title": "HR attendance",
           "description": "Daily attendance for 150 employees: status, hours worked and overtime (Excel, 2 sheets)."},
    "healthcare": {"file": "healthcare_visits.csv", "sheet": None, "title": "Clinic appointments",
                   "description": "Six months of appointments: departments, doctors, no-shows and wait times."},
    "survey": {"file": "generic_survey.csv", "sheet": None, "title": "Customer survey",
               "description": "1,000 survey responses with no industry columns: ratings, regions and comments."},
}


@dataclass
class SessionDataset:
    id: str
    name: str
    source: str            # "demo" or "upload"
    filename: str
    file_type: str
    sheet: str | None
    size_bytes: int
    raw: pd.DataFrame
    columns: list[ColumnMeta]
    steps: list[CleaningStep] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    loaded_at: datetime = field(default_factory=datetime.now)
    content: bytes = field(default=b"", repr=False)   # original file bytes, needed to save it later
    saved: bool = False                                  # True once stored in the user's workspace
    _cache: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def rows(self) -> int:
        return len(self.raw)


# --- loading ------------------------------------------------------------------------------

def _apply_suggestions(columns: list[ColumnMeta]) -> None:
    """Pre-fill suggested meanings. They stay unconfirmed until the user confirms them."""
    for suggestion in suggest_roles(columns):
        meta = next(m for m in columns if m.name == suggestion.column)
        meta.role = suggestion.role
        meta.role_confidence = suggestion.confidence
        meta.profile = {**meta.profile, "role_reason": suggestion.reason}


def load_bytes(content: bytes, filename: str, sheet: str | None = None, *, source: str = "upload",
               name: str | None = None, config: AppConfig | None = None, date_format: str | None = None) -> SessionDataset:
    config = config or load_config()
    loaded = read_file(content, filename, sheet, config)
    columns = detect_columns(loaded.data, loaded.labels, config, date_format)
    _apply_suggestions(columns)
    base = name or Path(filename).stem.replace("_", " ").strip().capitalize()
    if loaded.sheet_name and loaded.file_type == "xlsx":
        base = f"{base} ({loaded.sheet_name})"
    return SessionDataset(
        id=str(uuid.uuid4()), name=base, source=source, filename=filename, file_type=loaded.file_type,
        sheet=loaded.sheet_name, size_bytes=loaded.size_bytes, raw=loaded.data, columns=columns, notes=loaded.notes,
        content=content,
    )


def load_demo(key: str, config: AppConfig | None = None) -> SessionDataset:
    demo = DEMOS[key]
    content = (SAMPLES / demo["file"]).read_bytes()
    return load_bytes(content, demo["file"], demo["sheet"], source="demo", name=demo["title"], config=config)


# --- session store ------------------------------------------------------------------------

def datasets(state: MutableMapping[str, Any]) -> dict[str, SessionDataset]:
    if DATASETS_KEY not in state:
        state[DATASETS_KEY] = {}
    return state[DATASETS_KEY]


def add_dataset(state: MutableMapping[str, Any], dataset: SessionDataset) -> list[str]:
    """Add and activate a dataset. Returns the names of datasets dropped to stay within the limit."""
    store = datasets(state)
    store[dataset.id] = dataset
    dropped = []
    while len(store) > MAX_SESSION_DATASETS:
        oldest = min(store.values(), key=lambda d: d.loaded_at)
        dropped.append(oldest.name)
        del store[oldest.id]
    state[ACTIVE_KEY] = dataset.id
    return dropped


def active(state: MutableMapping[str, Any]) -> SessionDataset | None:
    dataset_id = state.get(ACTIVE_KEY)
    return datasets(state).get(dataset_id) if dataset_id else None


def set_active(state: MutableMapping[str, Any], dataset_id: str) -> None:
    if dataset_id not in datasets(state):
        raise KeyError(dataset_id)
    state[ACTIVE_KEY] = dataset_id


def remove_dataset(state: MutableMapping[str, Any], dataset_id: str) -> None:
    store = datasets(state)
    store.pop(dataset_id, None)
    if state.get(ACTIVE_KEY) == dataset_id:
        state[ACTIVE_KEY] = max(store.values(), key=lambda d: d.loaded_at).id if store else None


def rename_dataset(dataset: SessionDataset, name: str) -> None:
    name = name.strip()
    if not name:
        raise ValueError("Enter a name for the dataset.")
    dataset.name = name[:200]


# --- typed and working data ---------------------------------------------------------------

def _signature(columns: list[ColumnMeta]) -> str:
    payload = [(m.name, m.detected_type, m.profile.get("detection", {})) for m in columns]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:16]


def typed_original(dataset: SessionDataset) -> pd.DataFrame:
    key = f"typed:{_signature(dataset.columns)}"
    if key not in dataset._cache:
        dataset._cache = {k: v for k, v in dataset._cache.items() if not k.startswith("typed:")}
        dataset._cache[key] = coerce(dataset.raw, dataset.columns)
    return dataset._cache[key]


def working(dataset: SessionDataset) -> tuple[pd.DataFrame, list[ColumnMeta]]:
    """The cleaned, typed data and its column metadata (after renames and type changes)."""
    key = f"work:{_signature(dataset.columns)}:{recipe_hash(dataset.steps)}"
    if key not in dataset._cache:
        dataset._cache = {k: v for k, v in dataset._cache.items() if not k.startswith("work:")}
        frame, cols, _ = apply_recipe(typed_original(dataset), copy.deepcopy(dataset.columns), dataset.steps)
        dataset._cache[key] = (frame, cols)
    return dataset._cache[key]


def profile(dataset: SessionDataset) -> dict[str, Any]:
    key = f"profile:{_signature(dataset.columns)}:{recipe_hash(dataset.steps)}"
    if key not in dataset._cache:
        dataset._cache = {k: v for k, v in dataset._cache.items() if not k.startswith("profile:")}
        frame, cols = working(dataset)
        dataset._cache[key] = profile_dataset(frame, copy.deepcopy(cols))
    return dataset._cache[key]


def issues(dataset: SessionDataset, today: date | None = None) -> list[Issue]:
    frame, cols = working(dataset)
    return validate(frame, cols, today)


# --- column settings (types, meanings, date order) ----------------------------------------

def _column(dataset: SessionDataset, name: str) -> ColumnMeta:
    for meta in dataset.columns:
        if meta.name == name:
            return meta
    raise KeyError(f"Column '{name}' is not in this dataset.")


def set_column_type(dataset: SessionDataset, name: str, detected_type: str, date_format: str = "DD/MM/YYYY") -> int:
    """Change a column's type. Returns how many values could not be converted (now missing)."""
    if detected_type not in DETECTED_TYPES:
        raise ValueError(f"Unknown type '{detected_type}'.")
    meta = _column(dataset, name)
    raw = dataset.raw[name]
    details: dict[str, Any] = {"user_set": True}
    if detected_type == "datetime":
        text = raw.dropna().astype(str)
        info = detect_date_order(text, date_format, threshold=0.0) if not text.empty else None
        native = detect_type(raw, name).details.get("native")
        details.update({"format": None, "native": True} if native else (info or {"format": None}))
    elif detected_type in ("currency",):
        details["currency"] = meta.profile.get("detection", {}).get("currency")
    meta.detected_type = detected_type
    meta.type_confidence = 1.0
    meta.profile = {**meta.profile, "detection": details}
    if meta.role_confirmed:
        meta.role_confirmed = False  # a new type may not fit the confirmed meaning any more
    converted = typed_original(dataset)[name]
    present_before = raw.map(lambda v: not (v is None or (isinstance(v, str) and not v.strip())) and not
                             (not isinstance(v, str) and pd.isna(v)))
    return int((present_before & converted.isna()).sum())


def set_date_order(dataset: SessionDataset, name: str, order: str) -> None:
    """Confirm day-first or month-first order for an ambiguous date column."""
    meta = _column(dataset, name)
    if meta.detected_type != "datetime":
        raise ValueError(f"{meta.label} is not a date column.")
    preferred = "DD/MM/YYYY" if order == "day_first" else "MM/DD/YYYY"
    info = detect_date_order(dataset.raw[name].dropna().astype(str), preferred, threshold=0.0)
    if info is None:
        raise ValueError(f"{meta.label} has no text dates to reorder.")
    info = {**info, "ambiguous": False, "confirmed_order": order}
    meta.profile = {**meta.profile, "detection": info}


def set_role(dataset: SessionDataset, name: str, role: str | None, confirmed: bool) -> None:
    meta = _column(dataset, name)
    meta.role = role or None
    meta.role_confirmed = bool(confirmed and role)
    if role is None:
        meta.role_confidence = None


# --- cleaning recipe ----------------------------------------------------------------------

def add_step(dataset: SessionDataset, step: CleaningStep) -> Any:
    """Validate a step against the current working data, then append it. Returns its summary."""
    frame, cols = working(dataset)
    result = apply_step(frame, cols, step)  # raises CleaningError with a user-facing message
    dataset.steps.append(step)
    return result.summary


def remove_step(dataset: SessionDataset, index: int) -> None:
    del dataset.steps[index]
    repair_recipe(dataset)


def toggle_step(dataset: SessionDataset, index: int) -> None:
    dataset.steps[index].is_active = not dataset.steps[index].is_active
    repair_recipe(dataset)


def repair_recipe(dataset: SessionDataset) -> None:
    """Later steps may depend on an earlier one (e.g. a rename). Deactivate any that no longer apply."""
    frame, cols = typed_original(dataset), copy.deepcopy(dataset.columns)
    for step in dataset.steps:
        if not step.is_active:
            continue
        try:
            result = apply_step(frame, cols, step)
        except Exception:  # noqa: BLE001 - any failure means the step cannot run any more
            step.is_active = False
            continue
        frame, cols = result.frame, result.columns
