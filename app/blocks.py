"""A page is a list of blocks. Views build the list once; two renderers draw it.

`to_streamlit` draws blocks with Streamlit widgets and `to_html` writes them as static HTML for
scripts/snapshot.py. Because both walk the same list, the snapshot cannot drift from the app.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from html import escape

import pandas as pd

PLOTLY_CONFIG = {"displayModeBar": False, "responsive": True}
SNAPSHOT_TABLE_ROWS = 25


@dataclass
class Html:
    html: str


@dataclass
class Figure:
    fig: object
    key: str


@dataclass
class Columns:
    """Side by side. `cls` names a CSS grid for the static page; without it the cells wrap by width."""
    columns: list[list]
    widths: list[int] = field(default_factory=lambda: [1, 1])
    cls: str = ""


@dataclass
class Math:
    """A displayed equation in LaTeX: st.latex in the app, MathJax on a static page."""
    latex: str


@dataclass
class Table:
    """The rows behind a chart, with a CSV download in the app."""
    frame: pd.DataFrame
    key: str
    file_name: str


@dataclass
class Tabs:
    """Named panels, one shown at a time in the app; the static page shows them one after another.
    `key` names the app's container, so a stylesheet can address the panels (`.st-key-<key>`)."""
    labels: list[str]
    panels: list[list]
    key: str = "tabs"


@dataclass
class Slot:
    """A place for a control the app draws itself (the snapshot has none, so it draws nothing)."""
    name: str


@dataclass
class Expander:
    title: str
    blocks: list
    open: bool = False


def to_streamlit(blocks: list, slots: dict | None = None) -> None:
    """`slots` maps a Slot's name to a function that draws its control; each is drawn once."""
    import streamlit as st

    slots = slots if slots is not None else {}

    for b in blocks:
        if isinstance(b, Html):
            st.html(b.html)
        elif isinstance(b, Figure):
            st.plotly_chart(b.fig, key=b.key, config=PLOTLY_CONFIG)
        elif isinstance(b, Columns):
            for col, inner in zip(st.columns(b.widths), b.columns):
                with col:
                    to_streamlit(inner, slots)
        elif isinstance(b, Math):
            st.latex(b.latex)
        elif isinstance(b, Table):
            st.dataframe(b.frame, hide_index=True, key=b.key)
            st.download_button("Download CSV", b.frame.to_csv(index=False), file_name=b.file_name,
                               mime="text/csv", key=b.key + "-csv")
        elif isinstance(b, Expander):
            with st.expander(b.title, expanded=b.open):
                to_streamlit(b.blocks, slots)
        elif isinstance(b, Tabs):
            with st.container(key=b.key):
                for tab, inner in zip(st.tabs(b.labels), b.panels):
                    with tab:
                        to_streamlit(inner, slots)
        elif isinstance(b, Slot) and b.name in slots:
            slots.pop(b.name)()


def to_html(blocks: list) -> str:
    out = []
    for b in blocks:
        if isinstance(b, Html):
            out.append(b.html)
        elif isinstance(b, Figure):
            out.append('<div class="rg-fig">' + b.fig.to_html(
                full_html=False, include_plotlyjs=False, config=PLOTLY_CONFIG, div_id=b.key) + "</div>")
        elif isinstance(b, Math):
            out.append(f'<div class="rg-eq">\\[{escape(b.latex)}\\]</div>')
        elif isinstance(b, Columns) and b.cls:
            cells = "".join(f'<div class="{b.cls}-cell">{to_html(inner)}</div>' for inner in b.columns)
            out.append(f'<div class="{b.cls}">{cells}</div>')
        elif isinstance(b, Columns):
            cells = "".join(f'<div style="flex:{w} 1 {18 * w}rem;min-width:0">{to_html(inner)}</div>'
                            for w, inner in zip(b.widths, b.columns))
            out.append(f'<div class="rg-cols">{cells}</div>')
        elif isinstance(b, Table):
            head = "".join(f"<th>{escape(str(c))}</th>" for c in b.frame.columns)
            body = "".join("<tr>" + "".join(f"<td>{'' if pd.isna(v) else escape(str(v))}</td>" for v in row) + "</tr>"
                           for row in b.frame.head(SNAPSHOT_TABLE_ROWS).itertuples(index=False))
            note = (f'<p class="rg-muted">First {SNAPSHOT_TABLE_ROWS} of {len(b.frame):,} rows. '
                    "The app shows them all and offers a CSV download.</p>") if len(b.frame) > SNAPSHOT_TABLE_ROWS else ""
            out.append(f'<div class="rg"><div class="rg-scroll"><table class="rg-table rg-small"><thead><tr>{head}'
                       f"</tr></thead><tbody>{body}</tbody></table></div>{note}</div>")
        elif isinstance(b, Tabs):
            for label, inner in zip(b.labels, b.panels):
                out.append(f'<section class="rg-panel"><p class="rg-panel-name">{escape(label)}</p>{to_html(inner)}</section>')
        elif isinstance(b, Expander):
            out.append(f'<details class="rg-fold"{" open" if b.open else ""}><summary>{escape(b.title)}</summary>'
                       f'<div class="rg-fold-body">{to_html(b.blocks)}</div></details>')
    return "".join(out)


def _inner(b) -> list:
    """The blocks a container block holds."""
    if isinstance(b, Expander):
        return b.blocks
    if isinstance(b, Columns):
        return [x for col in b.columns for x in col]
    if isinstance(b, Tabs):
        return [x for panel in b.panels for x in panel]
    return []


def has_figure(blocks: list) -> bool:
    for b in blocks:
        if isinstance(b, Figure):
            return True
        inner = _inner(b)
        if inner and has_figure(inner):
            return True
    return False


def has_math(blocks: list) -> bool:
    for b in blocks:
        if isinstance(b, Math):
            return True
        inner = _inner(b)
        if inner and has_math(inner):
            return True
    return False
