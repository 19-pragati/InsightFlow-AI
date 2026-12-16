"""The synthetic demo datasets are reproducible, match the committed files and contain the
deliberate quality issues that the profiling and cleaning features are demonstrated with."""

import importlib.util
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "data/samples"


def load_generator():
    spec = importlib.util.spec_from_file_location("generate_samples", SAMPLES / "generate_samples.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    return load_generator().generate(tmp_path_factory.mktemp("samples"))


@pytest.mark.parametrize("name", ["retail_orders.csv", "healthcare_visits.csv", "generic_survey.csv"])
def test_csv_files_are_byte_identical_to_committed(generated, name):
    assert (SAMPLES / name).read_bytes() == generated[name.removesuffix(".csv")].read_bytes()


def test_xlsx_matches_committed_data(generated):
    fresh = pd.read_excel(generated["hr_attendance"], sheet_name=None)
    committed = pd.read_excel(SAMPLES / "hr_attendance.xlsx", sheet_name=None)
    assert list(fresh) == list(committed) == ["Employees", "Attendance"]
    for sheet in fresh:
        pd.testing.assert_frame_equal(fresh[sheet], committed[sheet])


def test_regeneration_is_deterministic(generated, tmp_path):
    again = load_generator().generate(tmp_path)
    assert again["retail_orders"].read_bytes() == generated["retail_orders"].read_bytes()


def test_retail_shape_and_issues():
    df = pd.read_csv(SAMPLES / "retail_orders.csv")
    assert df.shape == (4848, 13)
    assert df.duplicated().sum() == 48
    assert df["customer_city"].isna().sum() > 0 and df["quantity"].isna().sum() > 0
    assert df["category"].str.islower().any()                       # inconsistent case
    assert df["payment_method"].str.endswith(" ").any()             # trailing spaces
    assert df["discount"].str.endswith("%").all()
    assert df["shipping_fee"].str.startswith("₹").all()
    dates = pd.to_datetime(df["order_date"], format="%d/%m/%Y")
    assert dates.min() == pd.Timestamp("2025-12-01") and dates.max() <= pd.Timestamp("2026-11-30")
    assert (dates.dt.day > 12).any()                                # day-first order is detectable
    orders_per_customer = df.drop_duplicates()["customer_id"].value_counts()
    assert (orders_per_customer > 1).sum() > 100                     # repeat customers exist


def test_hr_workbook_shape_and_issues():
    sheets = pd.read_excel(SAMPLES / "hr_attendance.xlsx", sheet_name=None)
    emp, att = sheets["Employees"], sheets["Attendance"]
    assert len(emp) == 150 and emp["employee_id"].is_unique
    assert len(att) == 6158 and att.duplicated().sum() == 18
    assert emp["department"].nunique() == 6
    assert emp["exit_date"].notna().sum() > 0
    assert set(att["employee_id"]) <= set(emp["employee_id"])
    assert set(att["status"]) == {"Present", "Absent", "Leave", "Work From Home"}
    assert att.duplicated().sum() > 0 and att["hours_worked"].isna().sum() > 0
    assert pd.api.types.is_datetime64_any_dtype(att["date"])


def test_healthcare_shape_and_issues():
    df = pd.read_csv(SAMPLES / "healthcare_visits.csv")
    assert len(df) == 4020 and df.duplicated().sum() == 20
    assert {"Completed", "No-show", "Cancelled"} == set(df["status"])
    assert df.loc[df["status"] != "Completed", "wait_time_minutes"].isna().all()
    assert df["visit_type"].isna().sum() > 0
    assert df["patient_id"].nunique() <= 1200


def test_generic_survey_has_no_industry_columns():
    df = pd.read_csv(SAMPLES / "generic_survey.csv")
    assert len(df) == 1000 and df["response_id"].is_unique
    industry_words = ("revenue", "customer", "order", "employee", "patient", "salary", "amount")
    assert not [c for c in df.columns if any(w in c for w in industry_words)]
    assert df["satisfaction_score"].between(1, 5).all()
    assert df["comment"].isna().sum() > 0
