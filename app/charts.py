"""Every chart in the app. Pure functions: data in, a Plotly figure out.

The Streamlit views and scripts/snapshot.py both call these, so a review snapshot shows exactly what
the app shows. Party colours and names come from configuration and are passed in; nothing here reads
files. Text is always drawn in ink colours, never in a party colour.
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

INK = "#1b2330"
QUIET_LINE = "#b6bdc9"
QUIET_TEXT = "#8a93a3"
MUTED = "#5a6577"
GRID = "#e4e8ee"
SURFACE = "#ffffff"
FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'


def _base(fig: go.Figure, height: int, **layout) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=8, r=8, t=8, b=8), paper_bgcolor=SURFACE, plot_bgcolor=SURFACE,
        font=dict(family=FONT, size=13, color=INK), hoverlabel=dict(font=dict(family=FONT, size=13)),
        showlegend=False, **layout)
    return fig


def _unit(value: float, unit: str) -> str:
    return f"{value:.0f}" if unit == "seats" else f"{value:.1f}%"


def _signed(value, unit: str) -> str:
    if value is None or pd.isna(value):
        return "–"
    return f"{value:+.0f}" if unit == "seats" else f"{value:+.1f}"


def _text_on(colour: str) -> str:
    """Black or white ink, whichever reads on the given fill."""
    r, g, b = (int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return "#000000" if 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2] > 0.3 else "#ffffff"


def ranked_bars(rows: pd.DataFrame, unit: str = "pct", compare_label: str | None = None,
                delta_label: str | None = None) -> go.Figure:
    """Current average per party as ranked horizontal bars.

    rows: short, name, colour, average, and optionally compare (a second value per party, drawn as a
    thin marker: the election result in the post-election view), delta_election, delta_window.
    `delta_label` heads a column on the right that prints delta_election for every row that has one.
    """
    rows = rows.iloc[::-1]                                  # Plotly draws the first row at the bottom
    has_delta = "delta_election" in rows or "delta_window" in rows
    label = [_unit(v, unit) for v in rows["average"]]
    hover = []
    for _, r in rows.iterrows():
        lines = [f"<b>{r['name']}</b>", f"Average: {_unit(r['average'], unit)}"]
        if "compare" in rows and pd.notna(r.get("compare")):
            lines.append(f"{compare_label or 'Compared'}: {_unit(r['compare'], unit)}")
        if "delta_election" in rows:
            lines.append(f"Since the last election: {_signed(r.get('delta_election'), unit)}")
        if "delta_window" in rows:
            lines.append(f"Over 30 days: {_signed(r.get('delta_window'), unit)}")
        hover.append("<br>".join(lines))
    fig = go.Figure(go.Bar(
        x=rows["average"], y=rows["short"], orientation="h", marker=dict(color=rows["colour"], cornerradius=4),
        width=0.62, text=label, textposition="outside", textfont=dict(color=INK, size=13), cliponaxis=False,
        hovertext=hover, hoverinfo="text"))
    if "compare" in rows and rows["compare"].notna().any():
        fig.add_trace(go.Scatter(
            x=rows["compare"], y=rows["short"], mode="markers", hoverinfo="skip",
            marker=dict(symbol="line-ns", size=20, line=dict(color=INK, width=2.5))))
    top = float(max(rows["average"].max(), rows["compare"].max() if "compare" in rows else 0))
    fig.update_xaxes(range=[0, top * 1.22], showgrid=True, gridcolor=GRID, zeroline=False,
                     tickfont=dict(color=MUTED), ticksuffix="" if unit == "seats" else "%", fixedrange=True)
    fig.update_yaxes(showgrid=False, tickfont=dict(color=INK, size=13), fixedrange=True, ticksuffix="  ")
    _base(fig, max(170, 34 * len(rows) + 46), bargap=0.3)
    if delta_label and "delta_election" in rows and rows["delta_election"].notna().any():
        for _, r in rows.iterrows():
            if pd.notna(r["delta_election"]):
                fig.add_annotation(x=1, xref="paper", y=r["short"], yref="y", text=_signed(r["delta_election"], unit),
                                   showarrow=False, xanchor="right", xshift=DELTA_COLUMN_PX, font=dict(color=MUTED, size=13))
        fig.add_annotation(x=1, xref="paper", y=1, yref="paper", text=delta_label, showarrow=False, xanchor="right",
                           yanchor="bottom", xshift=DELTA_COLUMN_PX, font=dict(color=MUTED, size=11))
        fig.update_layout(margin=dict(l=8, r=8 + DELTA_COLUMN_PX, t=22, b=8), height=fig.layout.height + 14)
    return fig


DELTA_COLUMN_PX = 58
TREND = {"height": 380, "label_px": 15, "right_px": 134, "plot_px": 340}


def trend(points: pd.DataFrame, lines: pd.DataFrame, parties: list[dict], unit: str = "pct",
          leaders: list[str] | None = None, start=None) -> go.Figure:
    """One dot per poll and one average line per party, each line named where it ends.

    points: date, party_id, value, pollster.   lines: date, party_id, average.
    parties: dicts with party_id, short, name, colour.
    `leaders` are the party ids drawn in colour with their polls and a name; the others are thin grey
    lines, named on hover only. None draws every party in colour. `start` drops everything before it.
    """
    fig = go.Figure()
    suffix = "" if unit == "seats" else "%"
    if start is not None:
        points = points[points["date"] >= pd.Timestamp(start)]
        lines = lines[lines["date"] >= pd.Timestamp(start)]
    lead = [p for p in parties if leaders is None or p["party_id"] in leaders]
    quiet = [p for p in parties if p not in lead]
    for p in quiet:
        line = lines[lines["party_id"] == p["party_id"]]
        if not line.empty:
            line = line.set_index("date")["average"].asfreq("D").rename("average").reset_index()
            fig.add_trace(go.Scatter(
                x=line["date"], y=line["average"], mode="lines", name=p["short"], line=dict(color=QUIET_LINE, width=1.1),
                connectgaps=False, hovertemplate=f"{p['short']} %{{y:.1f}}{suffix}<extra></extra>"))
    parties = lead
    ends = []
    for p in parties:
        dots = points[points["party_id"] == p["party_id"]]
        if not dots.empty:
            fig.add_trace(go.Scatter(
                x=dots["date"], y=dots["value"], mode="markers", legendgroup=p["party_id"], showlegend=False,
                marker=dict(color=p["colour"], size=5, opacity=0.3), customdata=dots[["pollster"]],
                hovertemplate=f"{p['short']} %{{y}}{suffix} · %{{customdata[0]}}<extra></extra>"))
    for p in parties:
        line = lines[lines["party_id"] == p["party_id"]]
        if not line.empty:
            # a day without a value breaks the line instead of being bridged
            last = line.iloc[-1]
            ends.append(dict(p=p, x=last["date"], y=float(last["average"])))
            line = line.set_index("date")["average"].asfreq("D").rename("average").reset_index()
            fig.add_trace(go.Scatter(
                x=line["date"], y=line["average"], mode="lines", name=p["short"], legendgroup=p["party_id"],
                line=dict(color=p["colour"], width=2), connectgaps=False,
                hovertemplate=f"{p['short']} %{{y:.1f}}{suffix}<extra></extra>"))
    tops = [float(v) for v in (points["value"].max(), lines["average"].max()) if pd.notna(v)]
    top = max(tops, default=1.0) * 1.06
    # Names sit at the line ends; where two ends are close the names are spread until none overlap.
    gap = TREND["label_px"] / TREND["plot_px"] * top
    ends.sort(key=lambda e: -e["y"])
    at = None
    for e in ends:
        e["label_y"] = e["y"] if at is None else min(e["y"], at - gap)
        at = e["label_y"]
    floor = gap / 2                                          # then back up from the bottom, so none leaves the plot
    for e in reversed(ends):
        e["label_y"] = max(e["label_y"], floor)
        floor = e["label_y"] + gap
    if ends:
        fig.add_trace(go.Scatter(
            x=[e["x"] for e in ends], y=[e["y"] for e in ends], mode="markers", hoverinfo="skip",
            marker=dict(color=[e["p"]["colour"] for e in ends], size=8, line=dict(color=SURFACE, width=2))))
    for e in ends:
        fig.add_annotation(x=e["x"], y=e["label_y"], text=f"<b>{e['p']['short']}</b> {_unit(e['y'], unit).replace('.0%', '%')}",
                           showarrow=False, xanchor="left", yanchor="middle", xshift=9, font=dict(color=INK, size=12))
    fig.update_xaxes(showgrid=False, tickfont=dict(color=MUTED), linecolor=GRID, hoverformat="%-d %b %Y")
    days = [d for d in (points["date"].min(), points["date"].max(), lines["date"].min(), lines["date"].max()) if pd.notna(d)]
    if days:                                                 # end the axis at the last value, where the names begin
        fig.update_xaxes(range=[min(days) - pd.Timedelta(days=3), max(days) + pd.Timedelta(days=3)])
    fig.update_yaxes(showgrid=True, gridcolor=GRID, zeroline=False, tickfont=dict(color=MUTED),
                     ticksuffix=suffix, range=[0, top])
    _base(fig, TREND["height"], hovermode="x unified")
    fig.update_layout(margin=dict(l=8, r=TREND["right_px"], t=10, b=8))
    return fig


def spectrum_strip(rows: pd.DataFrame, unit: str = "pct") -> go.Figure:
    """One horizontal bar, each segment as wide as its party's average, in the order given.

    The caller orders rows left to right by left-right score. No totals are drawn for any group of
    segments: the strip orders parties, it does not sum blocs.
    """
    fig = go.Figure()
    total = float(rows["average"].sum()) or 1.0
    for _, r in rows.iterrows():
        wide = r["average"] / total > 0.055
        score = r.get("lr_score")
        place = r.get("lr_place")
        placed = (f"Left-right score: {score:.1f}" if score is not None and pd.notna(score)
                  else "No survey score; placed by the source's table order" if place is not None and pd.notna(place)
                  else "Left-right score: pending")
        fig.add_trace(go.Bar(
            x=[r["average"]], y=[""], orientation="h", name=r["short"],
            marker=dict(color=r["colour"], line=dict(color=SURFACE, width=2)),
            text=f"{r['short']} {_unit(r['average'], unit)}" if wide else "", textposition="inside",
            insidetextanchor="middle", textfont=dict(color=_text_on(r["colour"]), size=12),
            hovertext=f"<b>{r['name']}</b><br>Average: {_unit(r['average'], unit)}<br>{placed}", hoverinfo="text"))
    fig.update_xaxes(visible=False, range=[0, total], fixedrange=True)
    fig.update_yaxes(visible=False, fixedrange=True)
    return _base(fig, 64, barmode="stack", bargap=0.05, uniformtext=dict(minsize=11, mode="hide"))


def matchups(rows: pd.DataFrame) -> go.Figure:
    """Second-round match-ups: one bar per pairing, split between its two candidates.

    rows: label (the pairing), then for each side a/b: short, name, colour, average; n_polls.
    """
    rows = rows.iloc[::-1]
    fig = go.Figure()
    for side in ("a", "b"):
        fig.add_trace(go.Bar(
            x=rows[f"{side}_average"], y=rows["label"], orientation="h",
            marker=dict(color=rows[f"{side}_colour"], line=dict(color=SURFACE, width=2)),
            text=[f"{s} {v:.1f}%" for s, v in zip(rows[f"{side}_short"], rows[f"{side}_average"])],
            textposition="inside", insidetextanchor="start" if side == "a" else "end",
            textfont=dict(color=[_text_on(c) for c in rows[f"{side}_colour"]], size=12),
            hovertext=[f"<b>{n}</b>: {v:.1f}%<br>{k} poll(s) in the average"
                       for n, v, k in zip(rows[f"{side}_name"], rows[f"{side}_average"], rows["n_polls"])],
            hoverinfo="text"))
    fig.add_vline(x=50, line=dict(color=INK, width=1, dash="dot"))
    fig.update_xaxes(visible=False, range=[0, 100], fixedrange=True)
    fig.update_yaxes(showgrid=False, tickfont=dict(color=INK, size=13), fixedrange=True, ticksuffix="  ")
    return _base(fig, 40 * len(rows) + 24, barmode="stack", bargap=0.28)


# The election calendar has no parties, so its three colours are the chart's own: they separate the
# kind of contest and were checked for colour-blind separation and contrast on the chart surface.
CALENDAR_KINDS = {
    "parliamentary": {"label": "Parliament", "colour": "#2a78d6", "symbol": "circle", "size": 15},
    "presidential": {"label": "President", "colour": "#c2410c", "symbol": "square", "size": 14},
    "regional": {"label": "Sub-national", "colour": "#0d9488", "symbol": "diamond", "size": 11},
}


def election_calendar(marks: pd.DataFrame, start, end) -> go.Figure:
    """A calendar of contests: one row per country, one mark per election day, months along the top.

    marks: country, date, kind (a key of CALENDAR_KINDS), firm (True when the date is fixed, False for
    a deadline or an expected window, drawn hollow), title (the mark's hover heading) and detail
    (hover lines, already joined with <br>). `start` and `end` bound the axis; a line marks `start`.
    """
    order = list(dict.fromkeys(marks.sort_values("date")["country"]))[::-1]
    fig = go.Figure()
    for kind, look in CALENDAR_KINDS.items():
        for firm in (True, False):
            rows = marks[(marks["kind"] == kind) & (marks["firm"] == firm)]
            if rows.empty:
                continue
            fig.add_trace(go.Scatter(
                x=rows["date"], y=rows["country"], mode="markers",
                name=look["label"] + ("" if firm else ", date not fixed"), legendgroup=kind,
                marker=dict(symbol=look["symbol"] + ("" if firm else "-open"), size=look["size"],
                            color=look["colour"], line=dict(color=look["colour"] if not firm else SURFACE, width=2)),
                customdata=rows[["title", "detail"]],
                hovertemplate="<b>%{customdata[0]}</b><br>%{customdata[1]}<extra></extra>"))
    fig.add_vline(x=pd.Timestamp(start), line=dict(color=MUTED, width=1, dash="dot"))
    fig.add_annotation(x=pd.Timestamp(start), y=0, yref="paper", text="today", showarrow=False, yanchor="top",
                       xanchor="center", font=dict(color=MUTED, size=11))
    fig.update_xaxes(range=[pd.Timestamp(start) - pd.Timedelta(days=12), pd.Timestamp(end) + pd.Timedelta(days=12)],
                     side="top", dtick="M1", tickformat="%b<br>%Y", ticklabelmode="period", showgrid=True,
                     gridcolor=GRID, tickfont=dict(color=MUTED, size=11), zeroline=False)
    fig.update_yaxes(categoryorder="array", categoryarray=order, showgrid=True, gridcolor=GRID,
                     tickfont=dict(color=INK, size=13), ticksuffix="  ", fixedrange=True)
    _base(fig, 34 * len(order) + 120, hovermode="closest")
    fig.update_layout(showlegend=True, margin=dict(l=8, r=8, t=56, b=40),
                      legend=dict(orientation="h", yanchor="top", y=-0.02, x=0, font=dict(color=INK, size=12)),
                      hoverlabel=dict(align="left", bgcolor=SURFACE, bordercolor=GRID,
                                      font=dict(family=FONT, size=13, color=INK)))
    return fig


# The Overview timeline is drawn in ink and greys: the band, the lines and the marks are one series
# each, and the single accent marks what the reader chose. Positions are read from the scale, so no
# colour stands for a side of it.
RIVER = "#8a97ab"
QUIET = "#b9c1cd"
ACCENT = "#2a78d6"
TINT = "#eef4fc"
TIMELINE = {"river_px": 400, "gap_px": 32, "row_px": 20, "top_px": 96, "bottom_px": 28, "left_px": 50, "right_px": 16}
TIMELINE_START = 1999


def _lean(v: float) -> str:
    return ("+" if v > 0 else "−" if v < 0 else "") + f"{abs(v):.1f}"


def _short_day(day, year: bool = True) -> str:
    return f"{day.day} {day:%b}" + (f" ’{day:%y}" if year else "")


def europe_timeline(river: pd.DataFrame, lines: dict[str, list[tuple]], rows: list[dict], today, scale: dict,
                    highlight: str | None = None, selected: str | None = None, plot_px: int = 640,
                    focus: str | None = None) -> go.Figure:
    """One timeline running down the page: the river of opinion from 1999 to today, a Today rule, then
    the election calendar on the same horizontal scale (-5 to +5).

    river: t (decimal year) and q10, q25, q50, q75, q90. lines: country name -> [(t, value, ...)], drawn
    faint behind the band, each naming itself on hover and carrying "country:<name>" as customdata, so
    a click names its country; `highlight` names the one drawn in the accent.
    `focus` is a country name: its calendar rows are tinted and the other rows recede.
    rows: calendar rows in date order, each with key, country, date, firm (False draws a hollow mark), national
    (a larger mark), label, note (who leads its polls; shown on hover), days (from today), count
    (contests sharing the row), lead (the leading party and its figure, or None) and x (the country's
    position today, or None for "no position"). The words beside a mark are the country and that
    position, then the lead in lighter ink where it fits.
    scale: caption, low, high (the names of the two ends). `selected` is the key of the chosen row.
    Marks and the row strip behind them carry the row key as customdata, so a click names its row.
    `plot_px` is the plot width the labels are laid out for; the figure itself stretches.
    """
    g = TIMELINE
    rh, row_h = g["river_px"], g["row_px"]
    now = pd.Timestamp(today)
    t_now = now.year + (now.day_of_year - 1) / (365 + now.is_leap_year)
    cal_top = rh + g["gap_px"]
    bottom = cal_top + len(rows) * row_h
    height = g["top_px"] + bottom + g["bottom_px"]

    def y(t):
        return (t - TIMELINE_START) / (t_now - TIMELINE_START) * rh

    def above(px):                                           # paper y of a point `px` above the plot
        return 1 + px / bottom

    fig = go.Figure()
    if not river.empty:
        ys = [y(t) for t in river["t"]]
        for lo, hi, opacity in (("q10", "q90", 0.18), ("q25", "q75", 0.32)):
            fig.add_trace(go.Scatter(
                x=list(river[lo]) + list(river[hi])[::-1], y=ys + ys[::-1], mode="lines", fill="toself",
                line=dict(width=0), fillcolor=f"rgba(138,151,171,{opacity})", hoverinfo="skip", name=f"band {lo}-{hi}"))
    for name, pts in lines.items():
        if name == highlight or len(pts) < 2:
            continue
        fig.add_trace(go.Scatter(                            # one trace per country, so each line can name itself
            x=[p[1] for p in pts], y=[y(p[0]) for p in pts], mode="lines", line=dict(color=QUIET, width=1), opacity=0.45,
            name=name, customdata=[[f"country:{name}", f"{int(p[0])}", _lean(p[1])] for p in pts],
            hovertemplate=f"{name}, %{{customdata[1]}}: %{{customdata[2]}}<extra></extra>"))
    if not river.empty:
        fig.add_trace(go.Scatter(
            x=river["q50"], y=ys, mode="lines", line=dict(color=INK, width=2), name="median",
            customdata=[[f"{int(t)}", _lean(v)] for t, v in zip(river["t"], river["q50"])],
            hovertemplate="Europe’s median, %{customdata[0]}: %{customdata[1]}<extra></extra>"))
    if highlight and len(lines.get(highlight, [])) > 1:
        pts = lines[highlight]
        fig.add_trace(go.Scatter(
            x=[p[1] for p in pts], y=[y(p[0]) for p in pts], mode="lines", line=dict(color=ACCENT, width=2.2),
            name="selected country", customdata=[[f"country:{highlight}", f"{int(p[0])}", _lean(p[1])] for p in pts],
            hovertemplate=f"{highlight}, %{{customdata[1]}}: %{{customdata[2]}}<extra></extra>"))

    def text(x, yv, label, *, xref="x", yref="y", anchor="left", shift=0, bold=False, ink=False, size=12, halo=False):
        fig.add_annotation(
            x=x, y=yv, xref=xref, yref=yref, text=f"<b>{label}</b>" if bold else label, showarrow=False,
            xanchor=anchor, yanchor="middle", xshift=shift, font=dict(color=INK if ink or bold else MUTED, size=size),
            bgcolor=SURFACE if halo else None, borderpad=1)

    # The accent line is the whole country, not a party: say so where the line reaches today.
    if highlight and len(lines.get(highlight, [])) > 1:
        end = lines[highlight][-1][1]
        right = end < 1.5
        text(end, rh - 11, f"<b>{highlight}</b>: all parties, weighted by support", anchor="left" if right else "right",
             shift=10 if right else -10, ink=True, halo=True)

    # The scale's header: its name, a two-headed arrow naming both ends, the numbers beneath, then the key.
    arrow = above(56)
    fig.add_shape(type="line", xref="x", yref="paper", x0=-4.9, x1=4.9, y0=arrow, y1=arrow, line=dict(color=INK, width=1.5))
    for tip, tail in ((-5, 28), (5, -28)):
        fig.add_annotation(x=tip, y=arrow, xref="x", yref="paper", ax=tail, ay=0, text="", showarrow=True,
                           arrowhead=2, arrowsize=1.3, arrowwidth=1.5, arrowcolor=INK)
    text(-5, arrow, f" {scale['low'].upper()} ", yref="paper", shift=20, bold=True, halo=True, size=12.5)
    text(5, arrow, f" {scale['high'].upper()} ", yref="paper", anchor="right", shift=-20, bold=True, halo=True, size=12.5)
    text(0, above(76), scale["caption"], yref="paper", anchor="center", bold=True)       # its own line: fits a phone
    for v in range(-5, 6):
        text(v, above(34), "0 · centre" if v == 0 else f"{'+' if v > 0 else '−'}{abs(v)}", yref="paper", anchor="center")
    key = (f'<span style="color:{RIVER}">■</span> <b>Europe</b>  <span style="color:{MUTED}">middle half, '
           "middle four fifths, median</span>")
    if highlight and len(lines.get(highlight, [])) > 1:
        key += f'   <span style="color:{ACCENT}">●</span> <b>{highlight}</b>, all parties combined'
    fig.add_annotation(x=0, y=above(12), xref="paper", yref="paper", text=key, showarrow=False, xanchor="left",
                       yanchor="middle", font=dict(color=INK, size=12))

    # Today: the rule, the next election, and the median carried on as a fading dashed line.
    left_edge = -g["left_px"] / plot_px + 0.01
    fig.add_shape(type="line", xref="paper", yref="y", x0=left_edge, x1=1, y0=rh, y1=rh, line=dict(color=INK, width=1.5),
                  name="today")
    text(0, rh + 17, f"Today, {now.day} {now:%b %Y}", xref="paper", shift=-g["left_px"] + 6, bold=True, halo=True)
    if rows:
        first = rows[0]
        text(0, rh + 17, f"Next: {first['label']}, {_short_day(first['date'], year=False)}, in {first['days']} days ↓",
             xref="paper", shift=84, halo=True)
    if not river.empty:
        med, reach = float(river["q50"].iloc[-1]), min(bottom - rh, 300)
        for k in range(int(reach // 10)):
            fig.add_shape(type="line", xref="x", yref="y", x0=med, x1=med, y0=rh + 10 * k, y1=rh + 10 * k + 6,
                          line=dict(color=INK, width=2), opacity=round(0.9 * (1 - 10 * k / reach), 3), layer="below")

    # The calendar. Names take whichever side of the scale the marks leave free; the note takes the other.
    width = g["left_px"] + plot_px + g["right_px"]

    def px(v):                                               # horizontal pixel of a scale value
        return g["left_px"] + (v + 5) / 10 * plot_px

    placed = [px(r["x"]) for r in rows if r.get("x") is not None] or [px(0)]
    lo, hi = min(placed), max(placed)
    names_left = lo - 96 >= width - 8 - hi - 104
    start = 8 if names_left else hi + 16
    # On the left the names hang from the plot's edge. On the right they hang from the rightmost mark,
    # in scale units plus a pixel offset, so they stay clear of the marks however wide the chart is drawn.
    hi_v = max([r["x"] for r in rows if r.get("x") is not None] or [0.0])

    def name(cy, label, offset, **kw):
        if names_left:
            text(0, cy, label, xref="paper", shift=8 + offset - g["left_px"], **kw)
        else:
            text(hi_v, cy, label, shift=16 + offset, **kw)

    cap = max(14, min(36, int(((lo - 14 if names_left else width - 8) - (start + 88)) / 6.5)))
    mx, my, msym, msize, mfill, mline, mdata = [], [], [], [], [], [], []
    hx, hy, hdata = [], [], []
    for i, r in enumerate(rows):
        cy = cal_top + i * row_h + row_h / 2
        on = r["key"] == selected
        mine = focus is not None and r.get("country") == focus
        dim = focus is not None and not mine and not on
        if on or mine:
            fig.add_shape(type="rect", xref="paper", yref="y", x0=left_edge, x1=1, y0=cy - row_h / 2, y1=cy + row_h / 2,
                          fillcolor=TINT, line=dict(width=0), layer="below")
        when = ("" if r["firm"] else "by ") + _short_day(r["date"])
        room = cap if not r["national"] else int(cap * 0.9)   # bold runs wider
        label = r["label"] if len(r["label"]) <= room else r["label"][:room - 1] + "…"
        # The mark is the country's position, so the words beside it name the country and that position.
        # Who leads the polls is on hover and in the panel, away from the mark it does not describe.
        note, v, land = r["note"], r.get("x"), r.get("country") or ""
        place = f"{land} {_lean(v)}".strip() if v is not None else "no position"
        sits = (f"{land} as a whole sits at {_lean(v)} on this scale" if v is not None
                else f"{land} has no position on this scale")
        hover = f"<b>{r['label']}</b><br>{when}<br>Polls: {note}<br>{sits}<br>Click for its polling"
        name(cy, when, 0)
        name(cy, f"<b>{label}</b>" if r["national"] and not dim else label, 88, ink=not dim, size=12.5)
        if v is None:
            if names_left:
                text(0, cy, f"{land} · no position", shift=12, halo=True)
            else:
                text(hi_v, cy, f"{land} · no position", anchor="right", halo=True)
        else:
            x0 = (min(px(-0.9), lo - 8) - g["left_px"]) / plot_px * 10 - 5 if names_left else hi_v
            fig.add_shape(type="line", xref="x", yref="y", x0=x0, x1=v, y0=cy, y1=cy,
                          line=dict(color=GRID, width=1), layer="below")
            # Beside the mark: the country and its position, then who leads its polls in lighter ink,
            # where there is room for both.
            lead = r.get("lead")
            full = f"{place} · {lead}" if lead else place
            ink = INK if mine or on else MUTED

            def words(s):
                return (f'<span style="color:{ink}">{place}</span>'
                        + (f'<span style="color:{QUIET_TEXT if dim else MUTED}"> · {lead}</span>' if s is full and lead else ""))

            after = [s for s in (full, place) if names_left and px(v) + 12 + len(s) * 6.6 < width - 4]
            before = [s for s in (full, place) if px(v) - 12 - len(s) * 6.6 > g["left_px"] + 4]
            if after:
                text(v, cy, words(after[0]), shift=12, halo=True)
            else:
                text(v, cy, words((before or [place])[0]), anchor="right", shift=-12, halo=True)
            colour = ACCENT if on else QUIET if dim else INK
            mx.append(v), my.append(cy), msym.append("circle"), msize.append(12 if r["national"] else 9)
            mfill.append(colour if r["firm"] else SURFACE), mline.append(colour), mdata.append([r["key"], hover])
        for step in range(21):                               # the strip that makes the whole row a target
            hx.append(-5 + step / 2), hy.append(cy), hdata.append([r["key"], hover])
    still = dict(marker=dict(opacity=1))
    fig.add_trace(go.Scatter(
        x=hx, y=hy, mode="markers", marker=dict(size=row_h - 2, color=SURFACE, opacity=0), name="calendar rows",
        selected=dict(marker=dict(opacity=0)), unselected=dict(marker=dict(opacity=0)),
        customdata=hdata, hovertemplate="%{customdata[1]}<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=mx, y=my, mode="markers", name="elections", cliponaxis=False, selected=still, unselected=still,
        marker=dict(symbol=msym, size=msize, color=mfill, opacity=1, line=dict(color=mline, width=1.8)),
        customdata=mdata, hovertemplate="%{customdata[1]}<extra></extra>"))

    years = [yr for yr in range(2000, int(t_now) + 1, 5)]
    fig.update_xaxes(range=[-5, 5], tickvals=list(range(-5, 6)),
                     ticktext=["0" if v == 0 else f"{'+' if v > 0 else '−'}{abs(v)}" for v in range(-5, 6)],
                     showgrid=True, gridcolor=GRID, zeroline=True, zerolinecolor=GRID, zerolinewidth=1.5,
                     tickfont=dict(color=MUTED, size=12), fixedrange=True, showline=False)
    fig.update_yaxes(range=[bottom, 0], tickvals=[y(yr) for yr in years], ticktext=[str(yr) for yr in years],
                     showgrid=True, gridcolor=GRID, griddash="dot", zeroline=False, tickfont=dict(color=MUTED, size=12),
                     fixedrange=True, showline=False, ticksuffix=" ")
    _base(fig, height, hovermode="closest", dragmode=False)
    fig.update_layout(margin=dict(l=g["left_px"], r=g["right_px"], t=g["top_px"], b=g["bottom_px"]),
                      hoverdistance=row_h, hoverlabel=dict(align="left", bgcolor=SURFACE, bordercolor=GRID,
                                                           font=dict(family=FONT, size=13, color=INK)))
    return fig
