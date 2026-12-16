"""Read CSV and XLSX files, list worksheets, clean headers and enforce upload limits.

Values are read as text (CSV) or as stored (XLSX) so that type detection sees the raw data;
nothing is converted here. Errors are raised as :class:`IngestionError` with a message that
can be shown to the user as is.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field

import pandas as pd

from insightflow.config import AppConfig, load_config

MISSING_MARKERS = ["", "NA", "N/A", "n/a", "na", "null", "NULL", "None", "none", "nan", "NaN", "#N/A"]
_ENCODINGS = ("utf-8-sig", "cp1252", "latin-1")
_DELIMITERS = ",;\t|"


class IngestionError(ValueError):
    """A file could not be loaded; the message is written for the end user."""


@dataclass
class LoadedFile:
    data: pd.DataFrame
    labels: dict[str, str]          # clean column name -> original header text
    file_type: str
    size_bytes: int
    sheet_name: str | None = None
    encoding: str | None = None
    delimiter: str | None = None
    notes: list[str] = field(default_factory=list)


def file_type_of(filename: str) -> str:
    name = filename.lower().strip()
    if name.endswith(".csv"):
        return "csv"
    if name.endswith(".xlsx"):
        return "xlsx"
    if name.endswith(".xls"):
        raise IngestionError("Old Excel files (.xls) are not supported. Save the file as .xlsx or .csv and upload it again.")
    raise IngestionError("Only CSV (.csv) and Excel (.xlsx) files are supported.")


def list_sheets(content: bytes) -> list[str]:
    """Worksheet names of an XLSX file, in workbook order."""
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True)
    except (zipfile.BadZipFile, KeyError, OSError, ValueError) as exc:
        raise IngestionError("This file is not a valid Excel (.xlsx) workbook.") from exc
    try:
        return list(workbook.sheetnames)
    finally:
        workbook.close()


def _snake(text: str) -> str:
    text = re.sub(r"[^0-9a-zA-Z]+", "_", text.strip().lower()).strip("_")
    return text or "column"


def clean_headers(columns: list[object]) -> tuple[list[str], dict[str, str]]:
    """Return unique snake_case names and a map of name -> original label.

    Blank or pandas-generated ("Unnamed: 3") headers become ``column_<n>``.
    """
    names: list[str] = []
    labels: dict[str, str] = {}
    seen: dict[str, int] = {}
    for position, raw in enumerate(columns, start=1):
        label = "" if raw is None else re.sub(r"\s+", " ", str(raw)).strip()
        if not label or re.fullmatch(r"Unnamed: \d+(_level_\d+)?", label):
            label = f"Column {position}"
        base = _snake(label)
        if base[0].isdigit():
            base = f"c_{base}"
        count = seen.get(base, 0) + 1
        seen[base] = count
        name = base if count == 1 else f"{base}_{count}"
        while name in labels:  # e.g. "a_2" already used by a real header
            count += 1
            name = f"{base}_{count}"
        names.append(name)
        labels[name] = label
    return names, labels


def _decode(content: bytes) -> tuple[str, str]:
    for encoding in _ENCODINGS:
        try:
            return content.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise IngestionError("The file's text encoding could not be read. Save it as UTF-8 CSV and try again.")


def _sniff_delimiter(text: str) -> str:
    sample = text[:65536]
    try:
        return csv.Sniffer().sniff(sample, delimiters=_DELIMITERS).delimiter
    except csv.Error:
        first_line = sample.splitlines()[0] if sample else ""
        counts = {d: first_line.count(d) for d in _DELIMITERS}
        best = max(counts, key=counts.get)
        return best if counts[best] else ","


def _read_csv(content: bytes) -> tuple[pd.DataFrame, str, str]:
    text, encoding = _decode(content)
    if not text.strip():
        raise IngestionError("The file is empty.")
    delimiter = _sniff_delimiter(text)
    try:
        frame = pd.read_csv(
            io.StringIO(text), sep=delimiter, dtype=str, keep_default_na=False,
            na_values=MISSING_MARKERS, skipinitialspace=True,
        )
    except (pd.errors.ParserError, ValueError) as exc:
        raise IngestionError(f"The CSV file could not be parsed: {exc}") from exc
    return frame, encoding, delimiter


def _read_xlsx(content: bytes, sheet: str | None) -> tuple[pd.DataFrame, str]:
    sheets = list_sheets(content)
    if not sheets:
        raise IngestionError("The workbook has no worksheets.")
    chosen = sheet if sheet is not None else sheets[0]
    if chosen not in sheets:
        raise IngestionError(f"Worksheet '{chosen}' was not found. Available: {', '.join(sheets)}.")
    frame = pd.read_excel(io.BytesIO(content), sheet_name=chosen, dtype=object, engine="openpyxl",
                          na_values=MISSING_MARKERS, keep_default_na=False)
    return frame, chosen


def check_limits(rows: int, columns: int, size_bytes: int, config: AppConfig) -> None:
    if size_bytes > config.max_upload_bytes:
        raise IngestionError(
            f"This file is {size_bytes / 1_048_576:.1f} MB; the limit is {config.max_upload_mb} MB."
        )
    if columns > config.max_columns:
        raise IngestionError(f"This file has {columns:,} columns; the limit is {config.max_columns:,}.")
    if rows > config.max_rows:
        raise IngestionError(f"This file has {rows:,} rows; the limit is {config.max_rows:,}.")


def read_file(content: bytes, filename: str, sheet: str | None = None,
              config: AppConfig | None = None) -> LoadedFile:
    """Load an uploaded file into a DataFrame with clean, unique column names."""
    config = config or load_config()
    file_type = file_type_of(filename)
    size = len(content)
    check_limits(0, 0, size, config)
    if size == 0:
        raise IngestionError("The file is empty.")

    encoding = delimiter = sheet_name = None
    if file_type == "csv":
        frame, encoding, delimiter = _read_csv(content)
    else:
        frame, sheet_name = _read_xlsx(content, sheet)

    notes: list[str] = []
    before_rows, before_cols = frame.shape
    frame = frame.dropna(how="all").dropna(axis=1, how="all")
    if (dropped := before_rows - len(frame)):
        notes.append(f"Ignored {dropped:,} completely empty rows.")
    if (dropped := before_cols - frame.shape[1]):
        notes.append(f"Ignored {dropped:,} completely empty columns.")
    if frame.empty or frame.shape[1] == 0:
        raise IngestionError("No data was found: the file has a header row but no values.")

    check_limits(len(frame), frame.shape[1], size, config)
    names, labels = clean_headers(list(frame.columns))
    frame.columns = names
    frame = frame.reset_index(drop=True)
    return LoadedFile(frame, labels, file_type, size, sheet_name, encoding, delimiter, notes)
