from pathlib import Path

import pandas as pd
import pytest

from insightflow import workspace
from insightflow.core.cleaning import CleaningError
from insightflow.core.ingestion import IngestionError
from insightflow.models import CleaningStep

SAMPLES = Path(__file__).resolve().parents[1] / "data/samples"


def test_load_demo_suggests_but_does_not_confirm_meanings():
    ds = workspace.load_demo("retail")
    assert ds.source == "demo" and ds.rows == 4848 and ds.name == "Retail orders"
    roles = {m.name: m.role for m in ds.columns}
    assert roles["order_amount"] == "monetary_amount"
    assert not any(m.role_confirmed for m in ds.columns)


def test_load_xlsx_sheet_names_the_dataset():
    ds = workspace.load_bytes((SAMPLES / "hr_attendance.xlsx").read_bytes(), "hr_attendance.xlsx", "Employees")
    assert ds.sheet == "Employees" and ds.name == "Hr attendance (Employees)" and ds.rows == 150


def test_bad_upload_raises_ingestion_error():
    with pytest.raises(IngestionError):
        workspace.load_bytes(b"", "empty.csv")


def test_session_store_add_activate_remove_and_limit():
    state: dict = {}
    first = workspace.load_demo("survey")
    workspace.add_dataset(state, first)
    assert workspace.active(state) is first
    dropped = []
    for _ in range(workspace.MAX_SESSION_DATASETS):
        dropped += workspace.add_dataset(state, workspace.load_demo("survey"))
    assert len(workspace.datasets(state)) == workspace.MAX_SESSION_DATASETS
    assert dropped == [first.name] and first.id not in workspace.datasets(state)
    newest = workspace.active(state)
    workspace.remove_dataset(state, newest.id)
    assert workspace.active(state) is not None and workspace.active(state).id != newest.id
    with pytest.raises(KeyError):
        workspace.set_active(state, "missing")


def test_working_data_is_cached_and_raw_is_never_changed():
    ds = workspace.load_demo("retail")
    raw_before = ds.raw.copy()
    frame1, _ = workspace.working(ds)
    frame2, _ = workspace.working(ds)
    assert frame1 is frame2  # cached
    workspace.add_step(ds, CleaningStep("drop_duplicates"))
    frame3, _ = workspace.working(ds)
    assert len(frame3) == 4800 and frame3 is not frame1
    pd.testing.assert_frame_equal(ds.raw, raw_before)


def test_invalid_step_is_not_added():
    ds = workspace.load_demo("retail")
    with pytest.raises(CleaningError):
        workspace.add_step(ds, CleaningStep("fill_missing", {"column": "customer_city", "method": "mean"}))
    assert ds.steps == []


def test_toggle_and_remove_steps_and_dependent_steps_switch_off():
    ds = workspace.load_demo("retail")
    workspace.add_step(ds, CleaningStep("rename_column", {"column": "customer_city", "new_name": "city"}))
    workspace.add_step(ds, CleaningStep("trim_text", {"columns": ["city"]}))
    assert "city" in workspace.working(ds)[0].columns
    workspace.toggle_step(ds, 0)  # the rename is off, so the trim on 'city' cannot run
    assert ds.steps[1].is_active is False
    assert "customer_city" in workspace.working(ds)[0].columns
    workspace.remove_step(ds, 1)
    assert len(ds.steps) == 1


def test_change_column_type_reports_lost_values_and_resets_confirmation():
    ds = workspace.load_demo("retail")
    workspace.set_role(ds, "discount", "percentage", confirmed=True)
    lost = workspace.set_column_type(ds, "customer_city", "integer")
    assert lost == ds.raw["customer_city"].notna().sum()  # city names are not numbers
    assert workspace.working(ds)[0]["customer_city"].isna().all()
    lost_back = workspace.set_column_type(ds, "customer_city", "categorical")
    assert lost_back == 0
    lost_discount = workspace.set_column_type(ds, "discount", "text")
    assert lost_discount == 0
    meta = next(m for m in ds.columns if m.name == "discount")
    assert meta.role_confirmed is False


def test_date_order_confirmation_changes_parsing():
    content = b"day,amount\n01/02/2026,10\n03/04/2026,20\n"
    ds = workspace.load_bytes(content, "dates.csv")
    meta = next(m for m in ds.columns if m.name == "day")
    assert meta.profile["detection"]["ambiguous"] is True
    assert workspace.working(ds)[0]["day"].iloc[0] == pd.Timestamp("2026-02-01")  # day first by default
    workspace.set_date_order(ds, "day", "month_first")
    assert workspace.working(ds)[0]["day"].iloc[0] == pd.Timestamp("2026-01-02")
    assert not any(i.rule == "ambiguous_date_order" for i in workspace.issues(ds))


def test_profile_and_issues_follow_the_recipe():
    ds = workspace.load_demo("retail")
    assert workspace.profile(ds)["duplicates"]["duplicate_rows"] == 48
    assert any(i.rule == "duplicate_rows" for i in workspace.issues(ds))
    workspace.add_step(ds, CleaningStep("drop_duplicates"))
    assert workspace.profile(ds)["duplicates"]["duplicate_rows"] == 0
    assert not any(i.rule == "duplicate_rows" for i in workspace.issues(ds))
