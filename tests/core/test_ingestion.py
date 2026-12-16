import io

import pandas as pd
import pytest

from insightflow.config import load_config
from insightflow.core.ingestion import IngestionError, clean_headers, file_type_of, list_sheets, read_file


def xlsx_bytes(sheets: dict[str, pd.DataFrame]) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name, index=False)
    return buffer.getvalue()


@pytest.mark.parametrize("name, expected", [("a.csv", "csv"), ("A.XLSX", "xlsx"), (" data.CSV ", "csv")])
def test_file_type(name, expected):
    assert file_type_of(name) == expected


@pytest.mark.parametrize("name", ["old.xls", "notes.txt", "data.json", "noext"])
def test_unsupported_file_types(name):
    with pytest.raises(IngestionError):
        file_type_of(name)


def test_clean_headers_makes_unique_snake_case_names():
    names, labels = clean_headers(["Order Date", "order date", " Amount (₹) ", None, "Unnamed: 4", "2026 Sales", "a_2", "a", "a"])
    assert names == ["order_date", "order_date_2", "amount", "column_4", "column_5", "c_2026_sales", "a_2", "a", "a_3"]
    assert labels["amount"] == "Amount (₹)"
    assert labels["column_4"] == "Column 4"
    assert len(set(names)) == len(names)


@pytest.mark.parametrize("sep", [",", ";", "\t", "|"])
def test_csv_delimiters_are_detected(sep):
    content = sep.join(["city", "sales"]).encode() + b"\n" + f"Pune{sep}100\nDelhi{sep}250\n".encode()
    loaded = read_file(content, "x.csv")
    assert loaded.delimiter == sep
    assert list(loaded.data.columns) == ["city", "sales"]
    assert loaded.data["sales"].tolist() == ["100", "250"]  # raw text: detection converts later


def test_csv_encodings_and_missing_markers():
    utf8_bom = b"\xef\xbb\xbf" + "name,fee\nR\u0101hul,\"\u20b91,00,000\"\nAsha,N/A\n".encode("utf-8")
    loaded = read_file(utf8_bom, "x.csv")
    assert list(loaded.data.columns) == ["name", "fee"]
    assert loaded.data["fee"].isna().sum() == 1 and loaded.data["name"].tolist() == ["R\u0101hul", "Asha"]
    assert loaded.data["fee"].iat[0] == "₹1,00,000"
    latin = "name,city\nJosé,Málaga\n".encode("cp1252")
    assert read_file(latin, "x.csv").data.iloc[0, 0] == "José"


def test_empty_rows_and_columns_are_ignored_with_a_note():
    content = b"a,b,c\n1,,x\n,,\n2,,y\n"
    loaded = read_file(content, "x.csv")
    assert loaded.data.shape == (2, 2)
    assert any("empty rows" in n for n in loaded.notes) and any("empty columns" in n for n in loaded.notes)


@pytest.mark.parametrize("content", [b"", b"   \n", b"a,b\n", b"a,b\n,\n"])
def test_files_without_data_are_rejected(content):
    with pytest.raises(IngestionError):
        read_file(content, "x.csv")


def test_limits_are_enforced_with_clear_messages():
    config = load_config({"max_rows": 3, "max_columns": 2, "max_upload_mb": 1})
    with pytest.raises(IngestionError, match="4 rows; the limit is 3"):
        read_file(b"a\n1\n2\n3\n4\n", "x.csv", config=config)
    with pytest.raises(IngestionError, match="3 columns; the limit is 2"):
        read_file(b"a,b,c\n1,2,3\n", "x.csv", config=config)
    with pytest.raises(IngestionError, match="limit is 1 MB"):
        read_file(b"a\n" + b"1\n" * 600_000, "x.csv", config=config)


def test_xlsx_sheet_listing_and_selection():
    content = xlsx_bytes({"First": pd.DataFrame({"x": [1, 2]}), "Second": pd.DataFrame({"y": ["a", "b", "c"]})})
    assert list_sheets(content) == ["First", "Second"]
    assert read_file(content, "w.xlsx").sheet_name == "First"
    second = read_file(content, "w.xlsx", sheet="Second")
    assert second.sheet_name == "Second" and second.data.shape == (3, 1)
    with pytest.raises(IngestionError, match="was not found"):
        read_file(content, "w.xlsx", sheet="Missing")


def test_invalid_xlsx_is_rejected():
    with pytest.raises(IngestionError, match="not a valid Excel"):
        read_file(b"definitely not a zip file", "w.xlsx")
