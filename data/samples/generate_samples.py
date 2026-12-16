"""Generate the synthetic demo datasets for InsightFlow AI.

Every value is invented from a fixed random seed: no real customers, employees or patients.
Each file includes a small number of deliberate data-quality problems (duplicates, missing
values, inconsistent text) so the profiling and cleaning features have something to find.

Usage:
    python data/samples/generate_samples.py            # writes next to this script
    python data/samples/generate_samples.py --out DIR

Running it twice produces identical data (CSV files are byte-identical).
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 20261216
HERE = Path(__file__).resolve().parent

CITIES = ["Mumbai", "Delhi", "Bengaluru", "Pune", "Kolkata"]
FIRST_NAMES = ["Aarav", "Diya", "Kabir", "Ananya", "Rohan", "Isha", "Vihaan", "Meera", "Arjun", "Sara",
               "Kunal", "Nisha", "Dev", "Tara", "Neel", "Riya", "Yash", "Pooja", "Aditya", "Zoya"]
LAST_NAMES = ["Sharma", "Iyer", "Khan", "Das", "Patel", "Reddy", "Singh", "Menon", "Gupta", "Bose",
              "Nair", "Joshi", "Kapoor", "Rao", "Mehta"]


def _dates(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _inject_duplicates(df: pd.DataFrame, rng: np.random.Generator, share: float) -> pd.DataFrame:
    picks = rng.choice(len(df), size=max(1, int(len(df) * share)), replace=False)
    out = pd.concat([df, df.iloc[np.sort(picks)]], ignore_index=True)
    order = rng.permutation(len(out))
    return out.iloc[order].reset_index(drop=True)


def _blank(df: pd.DataFrame, column: str, rng: np.random.Generator, share: float) -> None:
    rows = rng.choice(len(df), size=int(len(df) * share), replace=False)
    df[column] = df[column].astype(object)
    df.loc[rows, column] = None


def retail_orders(rng: np.random.Generator) -> pd.DataFrame:
    categories = {
        "Electronics": (["Wireless Earbuds", "Smart Watch", "Bluetooth Speaker", "Power Bank"], (900, 6500)),
        "Fashion": (["Cotton Kurta", "Denim Jacket", "Running Shoes", "Silk Scarf"], (400, 3500)),
        "Home & Kitchen": (["Steel Water Bottle", "Non-stick Pan", "Table Lamp", "Bedsheet Set"], (300, 2800)),
        "Beauty": (["Face Serum", "Hair Oil", "Sunscreen SPF 50", "Lip Balm"], (150, 1500)),
        "Grocery": (["Basmati Rice 5kg", "Green Tea", "Almonds 500g", "Cold-pressed Oil"], (120, 1100)),
        "Books": (["Data Science Primer", "Mystery Novel", "Cookbook", "Children's Atlas"], (199, 899)),
    }
    catalogue = []
    for category, (products, (low, high)) in categories.items():
        for product in products:
            catalogue.append((product, category, round(float(rng.uniform(low, high)), -1) - 1))

    n_orders, n_customers = 4800, 800
    customers = [f"CUST-{i:04d}" for i in range(1, n_customers + 1)]
    home_city = rng.choice(CITIES, size=n_customers, p=[0.3, 0.25, 0.2, 0.15, 0.1])
    # Skewed purchase frequency: a minority of customers place many repeat orders.
    weights = rng.lognormal(0.0, 0.8, n_customers)
    weights /= weights.sum()

    days = _dates(date(2025, 12, 1), date(2026, 11, 30))
    day_weight = np.array([1.0 + 0.6 * (d.month in (10, 11)) + 0.25 * (d.weekday() >= 5) for d in days])
    day_weight /= day_weight.sum()

    rows = []
    for i in range(n_orders):
        c = int(rng.choice(n_customers, p=weights))
        product, category, price = catalogue[int(rng.integers(len(catalogue)))]
        qty = int(rng.choice([1, 1, 1, 2, 2, 3, 4]))
        discount = int(rng.choice([0, 0, 0, 5, 10, 15, 20]))
        order_day = days[int(rng.choice(len(days), p=day_weight))]
        status = rng.choice(["Completed", "Returned", "Cancelled"], p=[0.88, 0.07, 0.05])
        gross = qty * price
        rows.append({
            "order_id": f"ORD-{100000 + i}",
            "order_date": order_day.strftime("%d/%m/%Y"),
            "customer_id": customers[c],
            "customer_city": home_city[c],
            "product_name": product,
            "category": category,
            "quantity": qty,
            "unit_price": price,
            "discount": f"{discount}%",
            "order_amount": round(gross * (1 - discount / 100), 2),
            "shipping_fee": "₹0" if gross >= 999 else "₹49",
            "payment_method": rng.choice(["UPI", "Card", "Cash on Delivery", "Net Banking"], p=[0.5, 0.25, 0.15, 0.1]),
            "order_status": status,
        })
    df = pd.DataFrame(rows)
    _blank(df, "customer_city", rng, 0.02)
    _blank(df, "quantity", rng, 0.005)
    # Inconsistent text a cleaning step should fix: trailing spaces and lower case.
    messy = rng.choice(len(df), size=40, replace=False)
    df.loc[messy[:20], "payment_method"] = df.loc[messy[:20], "payment_method"] + " "
    df.loc[messy[20:], "category"] = df.loc[messy[20:], "category"].str.lower()
    return _inject_duplicates(df, rng, 0.01)


def hr_workbook(rng: np.random.Generator) -> dict[str, pd.DataFrame]:
    departments = {
        "Engineering": (["Software Engineer", "Senior Engineer", "QA Analyst"], (65000, 180000)),
        "Sales": (["Sales Executive", "Account Manager"], (35000, 110000)),
        "Marketing": (["Marketing Analyst", "Content Strategist"], (40000, 105000)),
        "Finance": (["Accountant", "Financial Analyst"], (45000, 120000)),
        "Operations": (["Operations Associate", "Logistics Coordinator"], (30000, 85000)),
        "Human Resources": (["HR Generalist", "Recruiter"], (38000, 95000)),
    }
    dept_names = list(departments)
    employees = []
    for i in range(1, 151):
        dept = dept_names[int(rng.choice(len(dept_names), p=[0.3, 0.2, 0.12, 0.12, 0.16, 0.1]))]
        titles, (low, high) = departments[dept]
        hire = date(2018, 1, 1) + timedelta(days=int(rng.integers(0, 3200)))
        exit_day = None
        if rng.random() < 0.08:
            exit_day = date(2026, 10, 1) + timedelta(days=int(rng.integers(0, 60)))
        employees.append({
            "employee_id": f"EMP-{i:03d}",
            "employee_name": f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
            "department": dept,
            "designation": str(rng.choice(titles)),
            "location": str(rng.choice(CITIES[:4])),
            "employment_type": str(rng.choice(["Full-time", "Contract"], p=[0.88, 0.12])),
            "hire_date": hire,
            "exit_date": exit_day,
            "monthly_salary": int(round(rng.uniform(low, high), -2)),
        })
    emp = pd.DataFrame(employees)

    workdays = [d for d in _dates(date(2026, 10, 1), date(2026, 11, 30)) if d.weekday() < 5]
    attendance = []
    for e in employees:
        absence_rate = float(rng.uniform(0.01, 0.09))
        for d in workdays:
            if e["exit_date"] and d > e["exit_date"]:
                continue
            r = rng.random()
            if r < absence_rate:
                status, hours, check_in = "Absent", 0.0, None
            elif r < absence_rate + 0.04:
                status, hours, check_in = "Leave", 0.0, None
            else:
                status = "Work From Home" if rng.random() < 0.18 else "Present"
                start = datetime.combine(d, time(9, 0)) + timedelta(minutes=int(rng.normal(10, 20)))
                hours = round(float(np.clip(rng.normal(8.6, 0.9), 4, 12.5)), 1)
                check_in = start.strftime("%H:%M")
            attendance.append({
                "employee_id": e["employee_id"],
                "date": d,
                "status": status,
                "check_in": check_in,
                "hours_worked": hours,
                "overtime_hours": round(max(0.0, hours - 9.0), 1),
            })
    att = pd.DataFrame(attendance)
    _blank(att, "hours_worked", rng, 0.004)
    return {"Employees": emp, "Attendance": _inject_duplicates(att, rng, 0.003)}


def healthcare_visits(rng: np.random.Generator) -> pd.DataFrame:
    departments = ["General Medicine", "Pediatrics", "Orthopedics", "Cardiology", "Dermatology", "ENT"]
    doctors = [(f"DOC-{i:02d}", f"Dr. {rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}", departments[i % 6])
               for i in range(1, 21)]
    fees = {"General Medicine": 500, "Pediatrics": 600, "Orthopedics": 800,
            "Cardiology": 1000, "Dermatology": 700, "ENT": 600}
    days = [d for d in _dates(date(2026, 6, 1), date(2026, 11, 30)) if d.weekday() < 6]
    rows = []
    for i in range(4000):
        doc_id, doc_name, dept = doctors[int(rng.integers(len(doctors)))]
        visit_type = rng.choice(["New", "Follow-up", "Emergency"], p=[0.45, 0.45, 0.10])
        status = rng.choice(["Completed", "No-show", "Cancelled"], p=[0.82, 0.11, 0.07])
        slot = time(9, 0) if visit_type == "Emergency" else time(int(rng.integers(9, 18)), int(rng.choice([0, 15, 30, 45])))
        wait = None if status != "Completed" else int(np.clip(rng.gamma(2.2, 9), 0, 150))
        rows.append({
            "appointment_id": f"APT-{50000 + i}",
            "patient_id": f"PAT-{int(rng.integers(1, 1201)):04d}",
            "appointment_date": days[int(rng.integers(len(days)))].isoformat(),
            "appointment_time": slot.strftime("%H:%M"),
            "doctor_id": doc_id,
            "doctor_name": doc_name,
            "department": dept,
            "visit_type": visit_type,
            "status": status,
            "wait_time_minutes": wait,
            "consultation_fee": fees[dept] * (2 if visit_type == "Emergency" else 1) if status == "Completed" else 0,
        })
    df = pd.DataFrame(rows)
    _blank(df, "visit_type", rng, 0.01)
    return _inject_duplicates(df, rng, 0.005)


def generic_survey(rng: np.random.Generator) -> pd.DataFrame:
    comments = ["Quick and helpful service", "Delivery took longer than expected", "Great value for money",
                "App was easy to use", "Support team resolved my issue", "Prices could be lower",
                "Would like more payment options", "Packaging was damaged", "Very satisfied overall"]
    start = datetime(2026, 9, 1, 8, 0)
    rows = []
    for i in range(1000):
        region = rng.choice(["North", "South", "East", "West", "Central"], p=[0.24, 0.26, 0.15, 0.25, 0.10])
        satisfaction = int(np.clip(round(rng.normal(3.8 if region != "East" else 3.2, 0.9)), 1, 5))
        recommend = int(np.clip(round(satisfaction * 2 + rng.normal(0, 1.4)), 0, 10))
        rows.append({
            "response_id": f"R{i + 1:05d}",
            "submitted_at": (start + timedelta(minutes=int(rng.integers(0, 60 * 24 * 90)))).strftime("%Y-%m-%d %H:%M"),
            "region": region,
            "age_band": rng.choice(["18-24", "25-34", "35-44", "45-54", "55+"], p=[0.15, 0.32, 0.25, 0.16, 0.12]),
            "channel": rng.choice(["Mobile app", "Website", "Store", "Phone"], p=[0.45, 0.3, 0.15, 0.1]),
            "satisfaction_score": satisfaction,
            "recommend_score": recommend,
            "would_return": "Yes" if recommend >= 6 else "No",
            "comment": str(rng.choice(comments)) if rng.random() < 0.6 else None,
        })
    df = pd.DataFrame(rows).sort_values("submitted_at", kind="stable").reset_index(drop=True)
    _blank(df, "age_band", rng, 0.03)
    return df


def _write_xlsx(sheets: dict[str, pd.DataFrame], path: Path) -> None:
    fixed = datetime(2026, 12, 1)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name, index=False)
            sheet = writer.sheets[name]
            for col_idx, column in enumerate(frame.columns, start=1):
                width = max(len(str(column)), *(len(str(v)) for v in frame[column].head(200))) + 2
                sheet.column_dimensions[sheet.cell(1, col_idx).column_letter].width = min(width, 40)
            sheet.freeze_panes = "A2"
        writer.book.properties.creator = "InsightFlow AI synthetic data generator"
        writer.book.properties.created = fixed
        writer.book.properties.modified = fixed


def generate(out_dir: Path = HERE) -> dict[str, Path]:
    """Write all demo files to ``out_dir`` and return their paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    paths = {
        "retail_orders": out_dir / "retail_orders.csv",
        "hr_attendance": out_dir / "hr_attendance.xlsx",
        "healthcare_visits": out_dir / "healthcare_visits.csv",
        "generic_survey": out_dir / "generic_survey.csv",
    }
    retail_orders(rng).to_csv(paths["retail_orders"], index=False, lineterminator="\n")
    _write_xlsx(hr_workbook(rng), paths["hr_attendance"])
    healthcare_visits(rng).to_csv(paths["healthcare_visits"], index=False, lineterminator="\n")
    generic_survey(rng).to_csv(paths["generic_survey"], index=False, lineterminator="\n")
    return paths


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=HERE, help="output folder")
    for name, path in generate(parser.parse_args().out).items():
        print(f"{name}: {path}")
