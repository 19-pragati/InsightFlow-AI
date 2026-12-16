"""InsightFlow AI design system for Streamlit.

Native theme settings live in ``.streamlit/config.toml``. This module adds a small, scoped
CSS layer and HTML helpers for components Streamlit does not provide (page header, KPI
cards, pills, empty states). Every piece of user or data text is HTML-escaped before it is
placed in markup.

Cards are Streamlit containers created with a key starting with ``card`` (Streamlit adds
the class ``st-key-<key>``), so styling never depends on Streamlit's internal markup.
"""

from __future__ import annotations

from html import escape

import streamlit as st

INK = "#172033"
SLATE = "#5A6478"
CANVAS = "#F5F7FB"
SURFACE = "#FFFFFF"
LINE = "#E2E6EE"
BRAND = "#1E5AD6"
BRAND_TINT = "#EAF1FE"
SUCCESS, WARNING, DANGER = "#0E7A46", "#A15C07", "#B42318"

_CSS = f"""
<style>
:root {{ --if-ink:{INK}; --if-slate:{SLATE}; --if-line:{LINE}; --if-brand:{BRAND}; --if-tint:{BRAND_TINT}; }}
body {{ font-feature-settings: "tnum" 1; }}
[data-testid="stMainBlockContainer"] {{ max-width: 1280px; padding-top: 2.25rem; padding-bottom: 4rem; }}
[data-testid="stSidebarNavSeparator"] {{ border-color: #2C3852; }}
[data-testid="stSidebarNavLink"] span {{ font-weight: 500; }}
[class*="st-key-card"] {{ background: {SURFACE}; border-radius: 12px; }}
[class*="st-key-card"] h3 {{ margin-top: 0; }}
.if-header {{ display:flex; flex-direction:column; gap:.35rem; margin-bottom: 1.25rem; }}
.if-header h1 {{ font-size: 1.75rem; font-weight: 650; letter-spacing: -0.015em; margin: 0; padding: 0; color: {INK}; }}
.if-header p {{ color: {SLATE}; margin: 0; max-width: 72ch; font-size: 1rem; line-height: 1.5; }}
.if-kpi {{ background:{SURFACE}; border:1px solid {LINE}; border-radius:12px; padding:16px 18px 14px; height:100%; }}
.if-kpi .label {{ color:{SLATE}; font-size:.86rem; font-weight:500; line-height:1.3; }}
.if-kpi .value {{ color:{INK}; font-size:1.7rem; font-weight:650; letter-spacing:-0.01em; margin-top:6px; line-height:1.15;
                 white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.if-kpi .delta {{ font-size:.82rem; color:{SLATE}; margin-top:8px; }}
.if-kpi .delta b {{ font-weight:600; }}
.if-kpi .delta.up b {{ color:{SUCCESS}; }}
.if-kpi .delta.down b {{ color:{DANGER}; }}
.if-kpi .foot {{ font-size:.78rem; color:{SLATE}; margin-top:8px; }}
.if-pill {{ display:inline-block; padding:2px 10px; border-radius:999px; font-size:.78rem; font-weight:500;
           background:{BRAND_TINT}; color:{BRAND}; line-height:1.6; }}
.if-pill.neutral {{ background:#EEF1F7; color:{SLATE}; }}
.if-pill.warn {{ background:#FDF1DE; color:{WARNING}; }}
.if-pill.ok {{ background:#E3F4EA; color:{SUCCESS}; }}
.if-empty {{ border:1px dashed #C9D1E0; border-radius:12px; padding:28px 28px 24px; background:{SURFACE}; }}
.if-empty h3 {{ margin:0 0 .35rem 0; font-size:1.1rem; }}
.if-empty p {{ margin:0; color:{SLATE}; max-width:64ch; }}
.if-hero h1 {{ font-size: 2.35rem; line-height:1.12; font-weight:650; letter-spacing:-0.02em; margin:0 0 .75rem 0; color:{INK}; }}
.if-hero p.lede {{ font-size:1.08rem; color:{SLATE}; line-height:1.55; max-width:52ch; margin:0 0 1.25rem 0; }}
.if-steps {{ display:grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap: 24px; margin-top: .5rem; }}
.if-step .n {{ display:inline-flex; width:28px; height:28px; border-radius:8px; align-items:center; justify-content:center;
              background:{BRAND_TINT}; color:{BRAND}; font-weight:600; font-size:.9rem; }}
.if-step h4 {{ margin:.6rem 0 .25rem; font-size:1rem; font-weight:600; color:{INK}; }}
.if-step p {{ margin:0; color:{SLATE}; font-size:.93rem; line-height:1.5; }}
.if-method {{ font-size:.86rem; color:{SLATE}; line-height:1.5; border-left:3px solid {LINE}; padding:2px 0 2px 12px; margin:.25rem 0 .5rem; }}
.if-method b {{ color:{INK}; font-weight:600; }}
.if-sidebar-ds {{ border:1px solid #2C3852; background:#1C2740; border-radius:10px; padding:10px 12px; margin: 4px 0 8px; }}
.if-sidebar-ds .t {{ font-size:.75rem; color:#9FB0CF; }}
.if-sidebar-ds .n {{ font-size:.92rem; font-weight:600; color:#F1F4FA; margin-top:2px; word-break:break-word; }}
.if-sidebar-ds .m {{ font-size:.78rem; color:#B7C3DA; margin-top:2px; }}
@media (max-width: 900px) {{
  .if-steps {{ grid-template-columns: 1fr; }}
  .if-hero h1 {{ font-size: 1.85rem; }}
}}
</style>
"""


def apply_theme() -> None:
    st.markdown(_CSS, unsafe_allow_html=True)


def page_header(title: str, description: str | None = None) -> None:
    body = f"<h1>{escape(title)}</h1>" + (f"<p>{escape(description)}</p>" if description else "")
    st.markdown(f'<div class="if-header">{body}</div>', unsafe_allow_html=True)


def kpi_card(label: str, value: str, delta: str | None = None, direction: str | None = None,
             foot: str | None = None) -> None:
    """direction: 'up', 'down' or None (neutral). Arrows always come with text, never colour alone."""
    arrow = {"up": "▲ ", "down": "▼ "}.get(direction or "", "")
    delta_html = (f'<div class="delta {escape(direction or "")}"><b>{arrow}{escape(delta)}</b></div>'
                  if delta else "")
    foot_html = f'<div class="foot">{escape(foot)}</div>' if foot else ""
    st.markdown(
        f'<div class="if-kpi" role="group" aria-label="{escape(label)}">'
        f'<div class="label">{escape(label)}</div><div class="value" title="{escape(value)}">{escape(value)}</div>'
        f"{delta_html}{foot_html}</div>",
        unsafe_allow_html=True,
    )


def pill(text: str, tone: str = "brand") -> str:
    tone_class = "" if tone == "brand" else f" {tone}"
    return f'<span class="if-pill{tone_class}">{escape(text)}</span>'


def empty_state(title: str, message: str) -> None:
    st.markdown(f'<div class="if-empty"><h3>{escape(title)}</h3><p>{escape(message)}</p></div>',
                unsafe_allow_html=True)


def method_note(method: str, extra: str | None = None) -> None:
    """The 'How this was calculated' line shown under every result."""
    text = f"<b>How this was calculated:</b> {escape(method)}"
    if extra:
        text += f"<br>{escape(extra)}"
    st.markdown(f'<div class="if-method">{text}</div>', unsafe_allow_html=True)


def sidebar_dataset(name: str | None, meta: str | None) -> None:
    with st.sidebar:
        if name:
            st.markdown(
                f'<div class="if-sidebar-ds"><div class="t">Active dataset</div>'
                f'<div class="n">{escape(name)}</div><div class="m">{escape(meta or "")}</div></div>',
                unsafe_allow_html=True,
            )
        else:
            st.markdown('<div class="if-sidebar-ds"><div class="t">Active dataset</div>'
                        '<div class="n">None selected</div><div class="m">Open a dataset to start</div></div>',
                        unsafe_allow_html=True)
