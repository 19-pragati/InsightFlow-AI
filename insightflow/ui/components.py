"""Reusable Streamlit display helpers shared by the pages."""

from __future__ import annotations

import streamlit as st


def page_header(title: str, subtitle: str | None = None) -> None:
    st.title(title)
    if subtitle:
        st.caption(subtitle)


def not_built_notice(milestone: str, summary: str) -> None:
    """State plainly that a page is not functional yet, and when it will be."""
    with st.container(border=True):
        st.markdown(f"**Not built yet** · planned for milestone {milestone}")
        st.write(summary)
        st.caption("Nothing on this page works yet. It exists so the navigation matches the approved design.")
