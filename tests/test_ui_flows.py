"""End-to-end UI flows with Streamlit's AppTest: real buttons, selections and reruns (no browser)."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

from insightflow import workspace

ROOT = Path(__file__).resolve().parents[1]


def app(page: str | None = None, demo: str | None = None) -> AppTest:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.run()
    if demo:
        ds = workspace.load_demo(demo)
        at.session_state["datasets"] = {ds.id: ds}
        at.session_state["active_dataset"] = ds.id
    if page:
        at.switch_page(page)
        at.run()
    assert not at.exception, at.exception
    return at


def button(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


def all_text(at: AppTest) -> str:
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption] + [s.value for s in at.success]
    return "\n".join(parts)


def test_analysis_pages_without_a_dataset_point_to_datasets():
    for page in ("pages/prepare.py", "pages/explore.py", "pages/dashboard.py", "pages/analysis_builder.py"):
        at = app(page)
        assert "Open a dataset first" in all_text(at), page


def test_opening_a_sample_dataset_from_the_datasets_page():
    at = app("pages/datasets.py")
    assert "No datasets yet" in all_text(at)
    at.button(key="demo-retail").click().run()
    assert not at.exception
    assert "Retail orders is ready" in all_text(at)
    assert workspace.active(at.session_state).name == "Retail orders"


def test_try_sample_data_from_home_opens_the_dashboard():
    at = app()
    button(at, "Try the sample data").click().run()
    assert not at.exception
    assert workspace.active(at.session_state) is not None
    assert "How these numbers are calculated" in [e.label for e in at.expander]


def test_dashboard_kpis_and_relative_period_with_both_reference_modes():
    at = app("pages/dashboard.py", demo="retail")
    ds = workspace.active(at.session_state)
    period = next(s for s in at.selectbox if s.label.startswith("Period"))
    period.set_value("Last month").run()
    assert not at.exception
    text = all_text(at)
    # Latest date in the data is 30/11/2026, so "last month" is October.
    assert "Period: 01/10/2026 to 31/10/2026, measured from 30/11/2026 (latest date in the data)" in text
    assert "vs previous period" in text
    reference = next(sc for sc in at.get("segmented_control") if sc.label == "Measure from")
    reference.set_value("Today").run()
    assert not at.exception
    assert "(today)" in all_text(at)
    assert ds.id == workspace.active(at.session_state).id


def test_prepare_preview_and_apply_a_suggested_fix():
    at = app("pages/prepare.py", demo="retail")
    at.button(key="sug-0").click().run()  # Preview: remove duplicate rows
    assert not at.exception
    assert "Rows: 4,848 to 4,800." in all_text(at)
    button(at, "Apply step").click().run()
    assert not at.exception
    ds = workspace.active(at.session_state)
    assert [s.operation for s in ds.steps] == ["drop_duplicates"]
    assert len(workspace.working(ds)[0]) == 4800 and ds.rows == 4848  # original untouched
    assert "Applied: Remove duplicate rows (keep the first copy)." in all_text(at)


def test_prepare_column_types_can_be_saved():
    at = app("pages/prepare.py", demo="survey")
    assert any("Save column settings" == b.label for b in at.button)


def test_analysis_builder_split_top_n_and_compare():
    at = app("pages/analysis_builder.py", demo="retail")
    assert "Sum of order amount" in all_text(at)
    def multiselect(label):
        return next(m for m in at.multiselect if m.label == label)

    multiselect("Split by").set_value(["category"]).run()
    next(n for n in at.number_input if n.label.startswith("Show top")).set_value(3).run()
    assert not at.exception
    text = all_text(at)
    assert "Sum of order amount by Category, sorted high to low, top 3 of 11" in text
    multiselect("Split by").set_value([]).run()
    next(r for r in at.radio if r.label == "Compare").set_value("Two or more values of a column").run()
    next(s for s in at.selectbox if s.label == "Column").set_value("customer_city").run()
    multiselect("Values").set_value(["Mumbai", "Pune"]).run()
    assert not at.exception
    assert "compared across Customer city" in all_text(at)


def test_explore_search_and_column_details():
    at = app("pages/explore.py", demo="retail")
    at.text_input(key="explore-search").set_value("Pune").run()
    assert not at.exception
    shown = next(c.value for c in at.caption if c.value.startswith("Showing"))
    assert shown.startswith("Showing ") and "of 4,848 rows" in shown and not shown.startswith("Showing 4,848")


def test_closing_a_dataset():
    at = app("pages/datasets.py", demo="retail")
    ds = workspace.active(at.session_state)
    at.button(key=f"rm-{ds.id}").click().run()
    assert not at.exception
    assert workspace.active(at.session_state) is None
