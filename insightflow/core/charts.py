"""Chart recommendation rules (BR-14 to BR-16) and Plotly figures for QueryResults.

Charts are drawn only from ``run_query`` results, so a chart can never show a number that
the result table does not. Styling follows one shared Plotly template: the validated
categorical palette in fixed order, thin rounded bars, 2px lines, a recessive grid, a
hover tooltip on every mark, a legend whenever there is more than one series, and never a
second y-axis.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio

from insightflow.config import AppConfig, load_config
from insightflow.core.formatting import CURRENCY_SYMBOLS, format_date, format_value
from insightflow.models import ChartSpec, ColumnMeta, QueryResult

# Validated categorical order (light surface). Never cycled: series past 8 fold into "Other".
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
SEQUENTIAL = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
TEXT, TEXT_MUTED, GRID, AXIS = "#1F2937", "#6B7280", "#EEF0F4", "#D9DDE5"
FONT = "'IBM Plex Sans', ui-sans-serif, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
MAX_SERIES = 8
CHANGE_ROWS = ("Change", "Change (%)")

pio.templates["insightflow"] = go.layout.Template(
    layout=go.Layout(
        font=dict(family=FONT, size=13, color=TEXT),
        colorway=PALETTE,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=8, r=16, t=40, b=8),
        title=dict(font=dict(size=15, color=TEXT), x=0, xanchor="left", y=0.98),
        xaxis=dict(showgrid=False, linecolor=AXIS, ticks="", tickfont=dict(color=TEXT_MUTED), title=None,
                   automargin=True),
        yaxis=dict(gridcolor=GRID, zeroline=False, linecolor=AXIS, tickfont=dict(color=TEXT_MUTED), title=None,
                   automargin=True),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title=None,
                    font=dict(color=TEXT_MUTED)),
        hoverlabel=dict(bgcolor="white", bordercolor=AXIS, font=dict(family=FONT, size=13, color=TEXT)),
        bargap=0.35, bargroupgap=0.08, barcornerradius=4,
        hovermode="closest",
    )
)


def _categorical_dims(result: QueryResult) -> list[str]:
    return [d for d in result.dimensions if d not in ("period", "segment")]


def _plot_rows(result: QueryResult) -> pd.DataFrame:
    data = result.data
    if "segment" in result.dimensions:
        data = data[~data["segment"].isin(CHANGE_ROWS)]
    return data


def compatible_kinds(result: QueryResult) -> list[str]:
    """Chart types that are valid for this result, best first. 'table' is always valid."""
    dims = result.dimensions
    data = _plot_rows(result)
    if not dims or data.empty:
        return ["kpi", "table"] if not dims else ["table"]
    if dims == ["segment"]:
        return ["bar", "table"]
    if dims[0] == "period":
        if len(dims) == 1:
            return ["line", "bar", "area", "table"]
        return ["line", "bar", "table"]
    if len(dims) == 1:
        kinds = ["bar", "column", "table"]
        if any(result.measure_kinds.get(m) == "percentage" for m in result.measures[:1]) or len(data) <= 6:
            if len(data) <= load_config().max_pie_slices and all(data[result.measures[0]].fillna(0) >= 0):
                kinds.insert(2, "donut")
        return kinds
    if len(dims) == 2 and len(result.measures) == 1:
        return ["heatmap", "grouped_bar", "table"]
    return ["table"]


def recommend_chart(result: QueryResult, columns: list[ColumnMeta] | None = None,
                    config: AppConfig | None = None) -> ChartSpec:
    """Pick the chart for a result (BR-14 to BR-16)."""
    config = config or load_config()
    labels = {m.name: m.label for m in (columns or [])}
    kinds = compatible_kinds(result)
    kind = kinds[0]
    measure = result.measures[0] if result.measures else None
    dims = result.dimensions
    if kind == "bar" and len(dims) == 1 and dims[0] not in ("period", "segment"):
        share = result.measure_kinds.get(measure) == "percentage" and result.spec.metrics[0].agg == "share"
        if share and "donut" in kinds:
            kind = "donut"  # BR-16: part-to-whole with at most 6 slices
    x = dims[0] if dims else None
    color = dims[1] if len(dims) > 1 else None
    if measure and dims == ["segment"]:
        segments = [str(v) for v in _plot_rows(result)["segment"]]
        title = f"{measure}: {' vs '.join(segments)}" if len(segments) <= 3 else f"{measure} by segment"
    elif measure and dims:
        by = " by " + " and ".join(labels.get(d, "month" if d == "period" else d) for d in dims)
        if dims[0] == "period":
            by = f" per {result.spec.time_grain}" + (f" by {labels.get(color, color)}" if color else "")
        title = f"{measure}{by}"
    else:
        title = measure or ""
    return ChartSpec(kind=kind, x=x, y=measure, color=color, title=title)


def _hover_values(series: pd.Series, kind: str, currency: str) -> list[str]:
    return [format_value(v, kind, currency) for v in series]


def nice_ticks(low: float, high: float, count: int = 5) -> list[float]:
    """Evenly spaced round tick values covering [low, high]."""
    import math

    if not math.isfinite(low) or not math.isfinite(high):
        return []
    if high == low:
        high = low + (abs(low) or 1)
    raw = (high - low) / count
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw)
    start = math.floor(low / step) * step
    ticks, value = [], start
    while value <= high + step * 0.5 and len(ticks) < 50:
        ticks.append(round(value, 10))
        value += step
    return ticks


def _axis_values(fig: go.Figure, axis: str) -> list[float]:
    letter = "y" if axis.startswith("y") else "x"
    values: list[float] = []
    for trace in fig.data:
        data = getattr(trace, letter, None)
        if data is not None:
            values.extend(float(v) for v in data if v is not None and not pd.isna(v))
    return values


def _axis_format(fig: go.Figure, kind: str, currency: str, axis: str = "yaxis") -> None:
    if kind == "currency" and currency == "INR":
        values = _axis_values(fig, axis)
        if values:
            lines = any(trace.type == "scatter" for trace in fig.data)
            low = min(values) if lines else min(0.0, min(values))
            ticks = nice_ticks(low, max(values))
            fig.update_layout({axis: dict(tickvals=ticks, ticktext=[format_value(t, "currency", "INR", compact=True)
                                                                     for t in ticks])})
        return
    if kind == "currency":
        fig.update_layout({axis: dict(tickprefix=CURRENCY_SYMBOLS.get(currency, ""), tickformat="~s")})
    elif kind == "percentage":
        fig.update_layout({axis: dict(ticksuffix="%", tickformat="~r")})
    elif kind in ("count", "integer", "decimal"):
        fig.update_layout({axis: dict(tickformat="~s")})


def _fold_categories(data: pd.DataFrame, dim: str, measure: str, agg: str, config: AppConfig,
                     notes: list[str]) -> pd.DataFrame:
    """More than ``max_bar_categories`` bars: keep the top 15, fold the rest into 'Other' when additive."""
    if len(data) <= config.max_bar_categories:
        return data
    ordered = data.sort_values(measure, ascending=False, kind="stable")
    top = ordered.head(config.bar_top_n_when_many)
    rest = ordered.iloc[config.bar_top_n_when_many:]
    if agg in ("sum", "count", "share"):
        other = pd.DataFrame({dim: [f"Other ({len(rest)})"], measure: [rest[measure].sum()]})
        notes.append(f"{len(rest)} smaller groups are combined into 'Other'.")
        return pd.concat([top, other], ignore_index=True)
    notes.append(f"Showing the top {config.bar_top_n_when_many} of {len(data)} groups.")
    return top


def build_figure(result: QueryResult, chart: ChartSpec, columns: list[ColumnMeta] | None = None,
                 currency: str = "INR", date_format: str = "DD/MM/YYYY", height: int = 360,
                 config: AppConfig | None = None) -> tuple[go.Figure | None, list[str]]:
    """Return (figure, notes). ``None`` for 'kpi' and 'table', which the UI renders natively."""
    config = config or load_config()
    notes: list[str] = []
    if chart.kind in ("kpi", "table"):
        return None, notes
    labels = {m.name: m.label for m in (columns or [])}
    data = _plot_rows(result).copy()
    measure = chart.y
    kind = result.measure_kinds.get(measure, "decimal")
    agg = result.spec.metrics[result.measures.index(measure)].agg if measure in result.measures else "sum"
    fig = go.Figure()
    fig.update_layout(template="insightflow", height=height, title=chart.title)

    if chart.x == "period":
        data = data.sort_values("period", kind="stable")
        x_text = [format_date(v, date_format) for v in data["period"]]
        groups = [(None, data)]
        if chart.color:
            totals = data.groupby(chart.color)[measure].sum().sort_values(ascending=False)
            keep = list(totals.index[:MAX_SERIES])
            if len(totals) > MAX_SERIES:
                notes.append(f"Showing the {MAX_SERIES} largest of {len(totals)} series.")
            groups = [(g, data[data[chart.color] == g]) for g in keep]
        for i, (name, part) in enumerate(groups):
            hover = _hover_values(part[measure], kind, currency)
            dates = [format_date(v, date_format) for v in part["period"]]
            common = dict(x=part["period"], y=part[measure], name=str(name) if name is not None else measure,
                          customdata=list(zip(dates, hover)),
                          hovertemplate="%{customdata[0]}<br><b>%{customdata[1]}</b><extra>%{fullData.name}</extra>")
            color = PALETTE[i % MAX_SERIES]
            if chart.kind == "bar":
                fig.add_bar(marker_color=color, **common)
            else:
                fig.add_scatter(mode="lines+markers" if len(part) <= 40 else "lines",
                                line=dict(width=2, color=color), marker=dict(size=8, color=color),
                                fill="tozeroy" if chart.kind == "area" else None,
                                fillcolor="rgba(37,125,224,0.12)" if chart.kind == "area" else None, **common)
        fig.update_layout(showlegend=chart.color is not None, hovermode="x unified" if chart.kind != "bar" else "closest")
        periods = sorted(data["period"].dropna().unique())
        if 0 < len(periods) <= 14:  # one tick per period: no repeated or half-period labels
            grain = result.spec.time_grain
            label = (lambda v: f"Q{(pd.Timestamp(v).month - 1) // 3 + 1} {pd.Timestamp(v).year}") if grain == "quarter" else \
                (lambda v: pd.Timestamp(v).strftime("%b %Y")) if grain == "month" else \
                (lambda v: str(pd.Timestamp(v).year)) if grain == "year" else (lambda v: format_date(v, date_format))
            fig.update_xaxes(tickvals=periods, ticktext=[label(v) for v in periods])
        elif result.spec.time_grain in ("month", "quarter"):
            fig.update_xaxes(tickformat="%b %Y")
        if len(x_text) == 0:
            notes.append("No data in this range.")
        _axis_format(fig, kind, currency)
        return fig, notes

    if chart.kind == "heatmap":
        pivot = data.pivot_table(index=chart.color, columns=chart.x, values=measure, aggfunc="sum")
        text = pivot.map(lambda v: format_value(v, kind, currency, compact=True))
        fig.add_heatmap(z=pivot.values, x=[str(c) for c in pivot.columns], y=[str(i) for i in pivot.index],
                        colorscale=[[i / (len(SEQUENTIAL) - 1), c] for i, c in enumerate(SEQUENTIAL)],
                        text=text.values, texttemplate="%{text}", hovertemplate="%{y} · %{x}<br><b>%{text}</b><extra></extra>",
                        xgap=2, ygap=2, colorbar=dict(thickness=10, outlinewidth=0))
        fig.update_yaxes(gridcolor="rgba(0,0,0,0)")
        return fig, notes

    if chart.kind == "grouped_bar":
        for i, (name, part) in enumerate(data.groupby(chart.color, sort=False)):
            if i >= MAX_SERIES:
                notes.append(f"Showing the first {MAX_SERIES} series.")
                break
            fig.add_bar(x=part[chart.x].astype(str), y=part[measure], name=str(name), marker_color=PALETTE[i],
                        customdata=_hover_values(part[measure], kind, currency),
                        hovertemplate="%{x}<br><b>%{customdata}</b><extra>%{fullData.name}</extra>")
        fig.update_layout(barmode="group", showlegend=True)
        _axis_format(fig, kind, currency)
        return fig, notes

    # One categorical dimension (or compared segments).
    dim = chart.x
    data = _fold_categories(data, dim, measure, agg, config, notes) if dim != "segment" else data
    categories = data[dim].astype(str)
    hover = _hover_values(data[measure], kind, currency)

    if chart.kind == "donut":
        fig.add_pie(labels=categories, values=data[measure], hole=0.6, sort=False,
                    marker=dict(colors=PALETTE[: len(data)], line=dict(color="white", width=2)),
                    customdata=hover, textinfo="percent", textfont=dict(color="white"),
                    hovertemplate="%{label}<br><b>%{customdata}</b><extra></extra>")
        fig.update_layout(showlegend=True, legend=dict(orientation="v", y=0.5, yanchor="middle", x=1.02))
        return fig, notes

    horizontal = chart.kind == "bar" and dim != "segment"
    if horizontal:
        order = data.sort_values(measure, ascending=True, kind="stable")
        fig.add_bar(y=order[dim].astype(str), x=order[measure], orientation="h", marker_color=PALETTE[0],
                    customdata=_hover_values(order[measure], kind, currency), name=measure,
                    hovertemplate="%{y}<br><b>%{customdata}</b><extra></extra>",
                    text=[format_value(v, kind, currency, compact=True) for v in order[measure]],
                    textposition="outside", cliponaxis=False, textfont=dict(color=TEXT_MUTED, size=12))
        fig.update_layout(height=max(height, 28 * len(order) + 80))
        peak = float(order[measure].max()) if len(order) else 0.0
        if peak > 0 and float(order[measure].min()) >= 0:
            fig.update_xaxes(range=[0, peak * 1.22])  # headroom for the value labels
        fig.update_xaxes(showgrid=True, gridcolor=GRID, showticklabels=False)
        fig.update_yaxes(gridcolor="rgba(0,0,0,0)", title=None, automargin=True, ticklabelstandoff=8)
    else:
        fig.add_bar(x=categories, y=data[measure], marker_color=PALETTE[0], customdata=hover, name=measure,
                    hovertemplate="%{x}<br><b>%{customdata}</b><extra></extra>")
        _axis_format(fig, kind, currency)
    fig.update_layout(showlegend=False)
    return fig, notes


def distribution_figure(series: pd.Series, detected_type: str, title: str, currency: str = "INR",
                        height: int = 300) -> go.Figure | None:
    """Column drill-down: histogram for numbers, top values for categories, monthly counts for dates."""
    values = series.dropna()
    if values.empty:
        return None
    fig = go.Figure()
    fig.update_layout(template="insightflow", height=height, title=title, showlegend=False)
    if detected_type in ("integer", "decimal", "currency", "percentage"):
        fig.add_histogram(x=values.astype("float64"), marker_color=PALETTE[0], nbinsx=min(40, max(10, values.nunique())),
                          hovertemplate="%{x}<br><b>%{y:,} rows</b><extra></extra>")
        fig.update_layout(bargap=0.08)
        if detected_type == "currency":
            fig.update_xaxes(tickprefix=CURRENCY_SYMBOLS.get(currency, ""), tickformat="~s")
    elif detected_type == "datetime":
        counts = values.dt.to_period("M").dt.start_time.value_counts().sort_index()
        fig.add_bar(x=counts.index, y=counts.values, marker_color=PALETTE[0],
                    hovertemplate="%{x|%b %Y}<br><b>%{y:,} rows</b><extra></extra>")
        fig.update_xaxes(tickformat="%b %Y")
    else:
        counts = values.astype(str).value_counts().head(15).sort_values()
        fig.add_bar(y=counts.index, x=counts.values, orientation="h", marker_color=PALETTE[0],
                    hovertemplate="%{y}<br><b>%{x:,} rows</b><extra></extra>")
        fig.update_layout(height=max(height, 26 * len(counts) + 80))
        fig.update_yaxes(gridcolor="rgba(0,0,0,0)")
        fig.update_xaxes(showgrid=True, gridcolor=GRID)
    return fig
