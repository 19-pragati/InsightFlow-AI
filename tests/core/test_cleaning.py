import copy
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from insightflow.core.cleaning import (
    CleaningError,
    apply_recipe,
    apply_step,
    preview_step,
    recipe_hash,
    suggest_steps,
)
from insightflow.core.detection import coerce, detect_columns
from insightflow.core.ingestion import read_file
from insightflow.core.validation import validate
from insightflow.models import CleaningStep, ColumnMeta

SAMPLES = Path(__file__).resolve().parents[2] / "data/samples"


@pytest.fixture
def frame():
    return pd.DataFrame({
        "day": pd.to_datetime(["2026-01-03", "2026-01-01", "2026-01-02", "2026-01-01"]),
        "city": pd.Series([" Pune", "pune", None, "pune"], dtype="string"),
        "amount": pd.Series([10.0, None, 30.0, None]),
        "qty": pd.Series([1, None, 3, None], dtype="Int64"),
    })


@pytest.fixture
def columns():
    return [ColumnMeta("day", "Day", "datetime", 1.0), ColumnMeta("city", "City", "categorical", 1.0),
            ColumnMeta("amount", "Amount", "decimal", 1.0), ColumnMeta("qty", "Qty", "integer", 1.0)]


def run(df, cols, op, **params):
    return apply_step(df, cols, CleaningStep(op, params))


def test_inputs_are_never_modified(frame, columns):
    before_frame, before_cols = frame.copy(), copy.deepcopy(columns)
    for op, params in [("drop_duplicates", {}), ("trim_text", {"columns": ["city"]}),
                       ("fill_missing", {"column": "amount", "method": "mean"}),
                       ("rename_column", {"column": "qty", "new_name": "units"}),
                       ("cast_type", {"column": "qty", "to": "categorical"}), ("drop_column", {"columns": ["city"]})]:
        run(frame, columns, op, **params)
    pd.testing.assert_frame_equal(frame, before_frame)
    assert columns == before_cols


def test_drop_duplicates_and_drop_missing(frame, columns):
    result = run(frame, columns, "drop_duplicates")
    assert (result.summary.rows_before, result.summary.rows_after) == (4, 3)
    assert run(frame, columns, "drop_missing", columns=["amount"]).summary.rows_after == 2


@pytest.mark.parametrize("method, expected", [("mean", 20.0), ("median", 20.0), ("constant", 0.0)])
def test_fill_missing_numeric(frame, columns, method, expected):
    params = {"column": "amount", "method": method, "value": 0.0}
    result = run(frame, columns, "fill_missing", **params)
    assert result.frame["amount"].tolist() == [10.0, expected, 30.0, expected]
    assert result.summary.cells_changed == 2


def test_fill_integer_mean_stays_integer(frame, columns):
    result = run(frame, columns, "fill_missing", column="qty", method="mean")
    assert str(result.frame["qty"].dtype) == "Int64" and result.frame["qty"].tolist() == [1, 2, 3, 2]


def test_mean_fill_refused_on_text_and_ffill_needs_a_date(frame, columns):
    with pytest.raises(CleaningError, match="numeric"):
        run(frame, columns, "fill_missing", column="city", method="mean")
    with pytest.raises(CleaningError, match="date column"):
        run(frame, columns, "fill_missing", column="amount", method="ffill")


def test_forward_fill_follows_date_order(frame, columns):
    result = run(frame, columns, "fill_missing", column="amount", method="ffill", order_by="day")
    # date order: rows 1, 3 (Jan 1, both missing), 2 (Jan 2, 30), 0 (Jan 3, 10)
    assert result.frame["amount"].isna().tolist() == [False, True, False, True]


def test_trim_and_most_common_case(frame, columns):
    trimmed = run(frame, columns, "trim_text", columns=["city"]).frame
    result = run(trimmed, columns, "normalize_case", columns=["city"])
    assert result.frame["city"].tolist()[:2] == ["pune", "pune"]  # 'pune' is the most common spelling
    assert pd.isna(result.frame["city"].iat[2])


def test_remove_outliers():
    df = pd.DataFrame({"v": [10.0, 11.0, 12.0, 10.5, 11.5, 500.0, None]})
    cols = [ColumnMeta("v", "V", "decimal", 1.0)]
    result = run(df, cols, "remove_outliers", column="v")
    assert 500.0 not in result.frame["v"].tolist() and result.frame["v"].isna().sum() == 1


def test_rename_cast_and_drop_update_metadata(frame, columns):
    renamed = run(frame, columns, "rename_column", column="qty", new_name="units")
    assert "units" in renamed.frame.columns and renamed.columns[3].name == "units"
    cast = run(frame, columns, "cast_type", column="qty", to="categorical")
    assert cast.columns[3].detected_type == "categorical" and cast.frame["qty"].tolist()[0] == "1"
    dropped = run(frame, columns, "drop_column", columns=["city"])
    assert "city" not in dropped.frame.columns and len(dropped.columns) == 3


def test_invalid_steps_explain_themselves(frame, columns):
    with pytest.raises(CleaningError, match="does not exist"):
        run(frame, columns, "drop_column", columns=["nope"])
    with pytest.raises(CleaningError, match="already exists"):
        run(frame, columns, "rename_column", column="qty", new_name="amount")
    with pytest.raises(CleaningError, match="not a text column"):
        run(frame, columns, "trim_text", columns=["amount"])


def test_preview_shows_before_and_after(frame, columns):
    preview = preview_step(frame, columns, CleaningStep("trim_text", {"columns": ["city"]}))
    assert preview["before"]["city"].tolist() == [" Pune"]
    assert preview["after"]["city"].tolist() == ["Pune"]
    removal = preview_step(frame, columns, CleaningStep("drop_duplicates"))
    assert removal["removed_rows"] == 1


def test_recipe_replay_skips_inactive_steps_and_hash_changes(frame, columns):
    steps = [CleaningStep("drop_duplicates"), CleaningStep("trim_text", {"columns": ["city"]}, is_active=False)]
    out, _, summaries = apply_recipe(frame, columns, steps)
    assert len(out) == 3 and len(summaries) == 1
    assert recipe_hash(steps) != recipe_hash(steps[:1]) and recipe_hash(steps) == recipe_hash(list(steps))


def test_retail_demo_end_to_end_cleaning():
    loaded = read_file((SAMPLES / "retail_orders.csv").read_bytes(), "retail_orders.csv")
    metas = detect_columns(loaded.data, loaded.labels)
    typed = coerce(loaded.data, metas)
    steps = suggest_steps(validate(typed, metas, today=date(2026, 12, 16)))
    assert [s.operation for s in steps] == ["drop_duplicates", "normalize_case", "trim_text"]
    out, cols, summaries = apply_recipe(typed, metas, steps)
    assert len(out) == 4800 and summaries[0].rows_after == 4800
    assert sorted(out["category"].dropna().unique()) == ["Beauty", "Books", "Electronics", "Fashion", "Grocery", "Home & Kitchen"]
    assert validate(out, cols, today=date(2026, 12, 16)) == []
    # Applying the same recipe twice gives the same result (replay is deterministic).
    again, _, _ = apply_recipe(typed, metas, steps)
    pd.testing.assert_frame_equal(out, again)
