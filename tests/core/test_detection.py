from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from insightflow.core.detection import (
    coerce,
    coerce_column,
    detect_columns,
    detect_date_order,
    detect_type,
    parse_numbers,
    suggest_roles,
)
from insightflow.core.ingestion import read_file
from insightflow.models import ColumnMeta, Role

SAMPLES = Path(__file__).resolve().parents[2] / "data/samples"


def s(values):
    return pd.Series(values, dtype=object)


def test_parse_numbers_handles_currency_grouping_percent_and_negatives():
    numbers, pct, currency = parse_numbers(s(["₹1,00,000", "$1,250.50", "Rs. 99", "12%", "(1,250)", "€ 3", "abc"]))
    assert numbers.tolist()[:6] == [100000, 1250.5, 99, 12, -1250, 3]
    assert pd.isna(numbers.iat[6])
    assert pct.tolist() == [False, False, False, True, False, False, False]
    assert currency.tolist()[:3] == ["INR", "USD", "INR"] and currency.iat[5] == "EUR"


@pytest.mark.parametrize(
    "values, name, expected",
    [
        (["1", "2", "3", "40"], "qty", "integer"),
        (["1.5", "2.25", "3"], "hours", "decimal"),
        (["₹100", "₹2,500", "₹49"], "fee", "currency"),
        (["10%", "5%", "0%"], "discount", "percentage"),
        (["Yes", "No", "yes", None], "would_return", "boolean"),
        (["TRUE", "FALSE"], "flag", "boolean"),
        (["2026-01-31", "2026-02-01"], "d", "datetime"),
        (["31/01/2026", "01/02/2026"], "d", "datetime"),
        ([None, None, ""], "blank", "empty"),
        (["A", "B", "A", "C"] * 10, "segment", "categorical"),
        ([f"ORD-{i}" for i in range(100, 160)], "order_id", "identifier"),
        ([f"CUST-{i % 7:04d}" for i in range(60)], "customer_id", "identifier"),  # repeated entity IDs
        ([str(100000 + i) for i in range(50)], "invoice_no", "identifier"),  # numeric IDs are not summed
        ([f"free text number {i} with words" for i in range(80)], "comment", "text"),
        (["18-24", "25-34", "55+"] * 5, "age_band", "categorical"),
    ],
)
def test_detect_type(values, name, expected):
    assert detect_type(s(values), name).detected_type == expected


def test_native_excel_values():
    assert detect_type(s([datetime(2026, 1, 1), datetime(2026, 2, 1)]), "d").detected_type == "datetime"
    assert detect_type(s([True, False, True]), "b").detected_type == "boolean"
    assert detect_type(s([10, 20, 35]), "n").detected_type == "integer"


def test_date_order_day_first_when_days_exceed_12():
    info = detect_date_order(s(["13/01/2026", "05/02/2026"]))
    assert info["format"] == "%d/%m/%Y" and not info["ambiguous"]


def test_date_order_month_first_when_months_exceed_12():
    info = detect_date_order(s(["01/13/2026", "02/05/2026"]))
    assert info["format"] == "%m/%d/%Y" and not info["ambiguous"]


@pytest.mark.parametrize("preferred, fmt", [("DD/MM/YYYY", "%d/%m/%Y"), ("MM/DD/YYYY", "%m/%d/%Y")])
def test_ambiguous_dates_follow_preference_and_are_flagged(preferred, fmt):
    info = detect_date_order(s(["01/02/2026", "03/04/2026", "11/12/2026"]), preferred)
    assert info["ambiguous"] is True and info["format"] == fmt


def test_non_dates_are_not_dates():
    assert detect_date_order(s(["hello", "world"])) is None
    assert detect_date_order(s(["14:30", "09:15"])) is None


def test_coerce_column_types_and_missing_values():
    assert coerce_column(s(["₹1,000", None, "₹50"]), "currency").tolist()[0] == 1000.0
    ints = coerce_column(s(["1", "", "3"]), "integer")
    assert str(ints.dtype) == "Int64" and ints.isna().tolist() == [False, True, False]
    dates = coerce_column(s(["31/01/2026", "bad", None]), "datetime", {"format": "%d/%m/%Y"})
    assert dates.iat[0] == pd.Timestamp("2026-01-31") and dates.isna().tolist() == [False, True, True]
    flags = coerce_column(s(["Yes", "no", None]), "boolean")
    assert flags.tolist()[:2] == [True, False] and pd.isna(flags.iat[2])
    text = coerce_column(pd.Series(["Pune", None, float("nan")], dtype=object), "categorical")
    assert text.isna().sum() == 2 and "nan" not in text.dropna().tolist()


# Expected types for every column of the four demo datasets (AC-06: at least 95% correct).
EXPECTED = {
    ("retail_orders.csv", None): {
        "order_id": "identifier", "order_date": "datetime", "customer_id": "identifier",
        "customer_city": "categorical", "product_name": "categorical", "category": "categorical",
        "quantity": "integer", "unit_price": "integer", "discount": "percentage", "order_amount": "decimal",
        "shipping_fee": "currency", "payment_method": "categorical", "order_status": "categorical"},
    ("hr_attendance.xlsx", "Employees"): {
        "employee_id": "identifier", "employee_name": "text", "department": "categorical",
        "designation": "categorical", "location": "categorical", "employment_type": "categorical",
        "hire_date": "datetime", "exit_date": "datetime", "monthly_salary": "integer"},
    ("hr_attendance.xlsx", "Attendance"): {
        "employee_id": "identifier", "date": "datetime", "status": "categorical", "check_in": "categorical",
        "hours_worked": "decimal", "overtime_hours": "decimal"},
    ("healthcare_visits.csv", None): {
        "appointment_id": "identifier", "patient_id": "identifier", "appointment_date": "datetime",
        "appointment_time": "categorical", "doctor_id": "identifier", "doctor_name": "categorical",
        "department": "categorical", "visit_type": "categorical", "status": "categorical",
        "wait_time_minutes": "integer", "consultation_fee": "integer"},
    ("generic_survey.csv", None): {
        "response_id": "identifier", "submitted_at": "datetime", "region": "categorical",
        "age_band": "categorical", "channel": "categorical", "satisfaction_score": "integer",
        "recommend_score": "integer", "would_return": "boolean", "comment": "categorical"},
}


def load_demo(name, sheet):
    loaded = read_file((SAMPLES / name).read_bytes(), name, sheet)
    return loaded, detect_columns(loaded.data, loaded.labels)


@pytest.fixture(scope="module")
def demo_detections():
    return {key: load_demo(*key) for key in EXPECTED}


def test_demo_dataset_type_accuracy(demo_detections):
    total = correct = 0
    wrong = []
    for key, expected in EXPECTED.items():
        for meta in demo_detections[key][1]:
            total += 1
            if expected[meta.name] == meta.detected_type:
                correct += 1
            else:
                wrong.append((key, meta.name, meta.detected_type))
    assert correct / total >= 0.95, wrong
    assert not wrong, wrong  # currently 100%: keep it that way unless a change is deliberate


def test_demo_datasets_coerce_without_losing_values(demo_detections):
    for loaded, metas in demo_detections.values():
        typed = coerce(loaded.data, metas)
        raw_missing = loaded.data.isna().sum()
        typed_missing = typed.isna().sum()
        assert (typed_missing == raw_missing).all(), (typed_missing - raw_missing)[lambda x: x != 0]


def test_role_suggestions_on_retail(demo_detections):
    _, metas = demo_detections[("retail_orders.csv", None)]
    roles = {sug.column: sug.role for sug in suggest_roles(metas)}
    assert roles["order_date"] == "event_date"
    assert roles["order_amount"] == "monetary_amount"
    assert roles["quantity"] == "quantity"
    assert roles["discount"] == "percentage"
    assert roles["customer_city"] == "location"
    assert roles["order_status"] == "status"
    assert roles["customer_id"] == "record_id"


def test_single_use_roles_go_to_the_best_column_only():
    catalogue = (Role("amount", "Amount", ("amount",), ("currency", "decimal")),)
    metas = [ColumnMeta("gross_amount", "Gross amount", "decimal", 0.95),
             ColumnMeta("net_amount", "Net amount", "currency", 1.0)]
    suggestions = suggest_roles(metas, catalogue)
    assert [(x.column, x.role) for x in suggestions] == [("net_amount", "amount")]
    assert "amount" in suggestions[0].reason


def test_roles_require_a_compatible_type():
    metas = [ColumnMeta("amount_note", "Amount note", "text", 0.7)]
    assert suggest_roles(metas) == []
