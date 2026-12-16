"""Landing page: what InsightFlow AI does, a live preview on sample data, and how to start."""

import streamlit as st

from insightflow import __version__, workspace
from insightflow.core.charts import build_figure, recommend_chart
from insightflow.core.formatting import format_compact, format_number
from insightflow.core.query import run_query
from insightflow.models import Metric, QuerySpec
from insightflow.ui import account, state
from insightflow.ui.theme import kpi_card, pill


@st.cache_data(show_spinner=False)
def sample_preview():
    """Real numbers from the synthetic retail sample (demo data only, safe to cache for everyone)."""
    demo = workspace.load_demo("retail")
    frame, cols = workspace.working(demo)
    totals = run_query(frame, QuerySpec([Metric("sum", "order_amount"), Metric("count"),
                                         Metric("count_distinct", "customer_id")]), cols)
    trend = run_query(frame, QuerySpec([Metric("sum", "order_amount")], date_column="order_date",
                                       time_grain="month"), cols)
    return totals.data.iloc[0].to_dict(), trend, cols


def open_sample() -> None:
    existing = next((d for d in workspace.datasets(st.session_state).values() if d.source == "demo"
                     and d.filename == "retail_orders.csv"), None)
    if existing:
        workspace.set_active(st.session_state, existing.id)
    else:
        workspace.add_dataset(st.session_state, workspace.load_demo("retail", st.session_state[state.APP_CONFIG]))


left, right = st.columns([5, 6], gap="large", vertical_alignment="center")
with left:
    st.markdown(
        '<div class="if-hero"><h1>Turn any spreadsheet into answers you can explain</h1>'
        '<p class="lede">Upload a CSV or Excel file. InsightFlow profiles it, helps you clean it and '
        'builds a dashboard from the columns you actually have. No code, SQL or formulas.</p></div>',
        unsafe_allow_html=True,
    )
    b1, b2 = st.columns(2)
    if account.enabled() and not account.signed_in():
        with b1:
            if st.button("Sign in or create an account", type="primary", icon=":material/login:", width="stretch"):
                st.switch_page("pages/sign_in.py")
        with b2:
            st.caption("Your datasets are stored in a private workspace that only you can open.")
    else:
        with b1:
            if st.button("Try the sample data", type="primary", icon=":material/play_arrow:", width="stretch"):
                open_sample()
                st.switch_page("pages/dashboard.py")
        with b2:
            if st.button("Upload your own file", icon=":material/upload_file:", width="stretch"):
                st.switch_page("pages/datasets.py")
    st.caption("Every number shows how it was calculated, which rows it used and the date range it covers.")

with right:
    with st.container(border=True, key="card-hero-preview"):
        totals, trend, cols = sample_preview()
        st.markdown(f"{pill('Live preview')} &nbsp;<span style='color:#5A6478;font-size:.86rem'>"
                    "Synthetic retail sample, Dec 2025 to Nov 2026</span>", unsafe_allow_html=True)
        k1, k2, k3 = st.columns(3)
        with k1:
            kpi_card("Revenue", format_compact(totals["Total order amount"], "INR"))
        with k2:
            kpi_card("Orders", format_number(totals["Rows"], 0))
        with k3:
            kpi_card("Customers", format_number(totals["Unique customer ID"], 0))
        fig, _ = build_figure(trend, recommend_chart(trend, cols), cols, height=230)
        fig.update_layout(title=None, margin=dict(t=10, b=0, l=0, r=8))
        st.plotly_chart(fig, width="stretch", theme=None, config={"displayModeBar": False}, key="hero-trend")

st.write("")
st.subheader("How it works")
st.markdown(
    """
<div class="if-steps">
  <div class="if-step"><span class="n">1</span><h4>Upload</h4>
    <p>Bring a CSV or Excel file up to 10 MB. Pick the worksheet, or start with a sample dataset.</p></div>
  <div class="if-step"><span class="n">2</span><h4>Review and clean</h4>
    <p>See each column's type and meaning, find missing values and duplicates, and preview every fix
    before you apply it. Your original file is never changed.</p></div>
  <div class="if-step"><span class="n">3</span><h4>Explore</h4>
    <p>Get a dashboard built from your columns, then build your own analysis with filters, groups,
    date ranges and comparisons.</p></div>
</div>
""",
    unsafe_allow_html=True,
)

st.write("")
c1, c2 = st.columns(2, gap="large")
with c1:
    st.subheader("Available now")
    st.markdown(
        "- CSV and Excel upload with worksheet selection\n"
        "- Automatic column types and suggested meanings you confirm\n"
        "- Data quality checks with cleaning previews\n"
        "- A dashboard that adapts to any dataset\n"
        "- Analysis Builder with filters, groups, trends and comparisons\n"
        "- Relative dates from the latest date in your data or from today\n"
        "- Accounts with a private workspace, saved datasets and saved analyses"
    )
with c2:
    st.subheader("Coming next")
    st.markdown(
        "- Ask Your Data: questions in plain English\n"
        "- Automatic insights\n"
        "- Retail and HR templates with industry KPIs\n"
        "- Excel and HTML reports"
    )
    if not account.enabled():
        st.caption("This copy runs in local mode: datasets stay in this browser session.")

with st.expander("Build status and configuration"):
    config = st.session_state[state.APP_CONFIG]
    settings = st.session_state.get("supabase_settings")
    supabase_error = st.session_state.get("supabase_error")
    st.markdown(f"Version {__version__}. Milestones 0 to 5 are complete; 6 to 9 are not started.")
    st.markdown(
        f"Upload limits: {config.max_upload_mb} MB, {config.max_rows:,} rows, {config.max_columns} columns. "
        f"Default currency {config.default_currency}, date format {config.default_date_format}, relative dates "
        f"measured from {'the latest date in the dataset' if config.default_reference_mode == 'latest_in_data' else 'today'}."
    )
    if supabase_error:
        st.error(supabase_error)
    elif settings is None:
        st.warning("Supabase is not configured: running in local mode. Add [supabase] secrets to enable accounts.")
    else:
        st.success(f"Accounts enabled with Supabase project `{settings.project_ref}`.")
