"""Overview tab, the landing page: Europe at a glance (the river of opinion running into the election
calendar, with a polling panel beside it), then data freshness, the review queue and the monthly review list."""
from __future__ import annotations

import datetime as dt
from html import escape
from pathlib import Path

import pandas as pd

from app import charts, components, data, glance, logic
from app.blocks import PLOTLY_CONFIG, Columns, Expander, Figure, Html, to_html, to_streamlit
from pipeline import config


def _add_months(day: dt.date, months: int) -> dt.date:
    y, m = divmod(day.month - 1 + months, 12)
    return dt.date(day.year + y, m + 1, min(day.day, 28))


def freshness_html(data_dir: Path, today: dt.date) -> str:
    """Latest poll, polls in 90 days and fetch status for every contest that has been fetched."""
    q = data.quality(data_dir)
    if not q["contests"]:
        return ""
    by_id = {k["contest_id"]: k for k in config.contests()}
    label = {"ok": "OK", "stale": "Stale: last fetch failed", "failed": "Failed: never fetched"}
    rows = []
    for cid, e in q["contests"].items():
        k = by_id.get(cid)
        if k is None:
            continue
        status = label.get(e.get("parser_status"), "Unknown")
        if e.get("parser_status") == "ok" and logic.is_stale(e, today):
            status = "Stale: no fetch on schedule"
        if e.get("parser_status") != "ok" or logic.is_stale(e, today):
            status = f'<span class="rg-flag">{status}</span>'
        latest = components.fmt_date(e["latest_poll_date"]) if e.get("latest_poll_date") else "–"
        rows.append(f'<tr><td class="rg-nowrap">{escape(config.country(k["country"])["name"])}</td>'
                    f'<td>{escape(k["body"])}' + (f' <span class="rg-muted">· {escape(k["territory"])}</span>' if k["tier"] == "subnational" else "")
                    + f'</td><td class="rg-nowrap">{latest}</td><td class="rg-num">{e.get("polls_90d", 0)}</td>'
                    f'<td class="rg-num">{e.get("pollsters_90d", 0)}</td><td>{status}</td>'
                    f'<td class="rg-num">{len(e.get("validation_warnings", []))}</td></tr>')
    as_of = q.get("data_as_of") or ""
    return ('<div class="rg"><h2>Data freshness</h2>'
            f'<p class="rg-muted">Data as of {escape(as_of[:16].replace("T", " "))} UTC.</p>'
            '<div class="rg-scroll"><table class="rg-table rg-small"><thead><tr><th>Country</th><th>Contest</th>'
            '<th>Latest poll</th><th class="rg-num">Polls, 90 days</th><th class="rg-num">Pollsters, 90 days</th>'
            '<th>Fetch</th><th class="rg-num">Warnings</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div></div>")


TRIGGER_LABEL = {
    "new_party": "New party", "pollster_new": "New pollster", "pollster_silent": "Pollster gone quiet",
    "subnational_in_window": "Section opened", "layout_change": "Source could not be read",
    "validation_failed": "Validation failing", "source_disagreement": "Sources disagree", "review_due": "Review due",
}


def queue_html(data_dir: Path) -> str:
    """What the daily scan has queued for the weekly check."""
    queue = data.review_queue(data_dir)
    names = {c["code"]: c["name"] for c in config.countries()}
    if not queue:
        body = '<p class="rg-muted">Nothing is queued. The daily scan found no trigger firing.</p>'
    else:
        rows = "".join(
            f'<tr><td class="rg-nowrap">{escape(TRIGGER_LABEL.get(e["trigger"], e["trigger"]))}</td>'
            f'<td class="rg-nowrap">{escape(names.get(e["country"], "Every tab"))}</td>'
            f'<td>{escape(e["evidence"])}</td>'
            f'<td class="rg-nowrap">{escape(", ".join(e.get("judgement_ids") or []) or "–")}</td>'
            f'<td class="rg-nowrap">{components.fmt_date(e["first_seen"])}</td></tr>' for e in queue)
        body = ('<div class="rg-scroll"><table class="rg-table rg-small"><thead><tr><th>Trigger</th><th>Where</th>'
                "<th>What fired it</th><th>May reopen</th><th>First seen</th></tr></thead>"
                f"<tbody>{rows}</tbody></table></div>")
    return (f'<div class="rg"><h2>Review queue ({len(queue)})</h2>'
            '<p class="rg-muted">Mechanical triggers from the daily scan. The weekly check reads these and '
            "opens a proposal where one is warranted; nothing here changes the dashboard by itself.</p>"
            + body + "</div>")


def calendar_marks(ahead: list[dict], today: dt.date) -> pd.DataFrame:
    """One mark per country, day and kind of contest; contests sharing all three share a mark."""
    names = {c["code"]: c["name"] for c in config.countries()}
    groups: dict[tuple, list[tuple[dict, dt.date, str]]] = {}
    for k in ahead:
        days = k.get("round_dates") or [config.contest_sort_date(k)]
        for i, day in enumerate(days):
            if day < today:
                continue
            note = f"Round {i + 1}" if len(days) > 1 else ""
            groups.setdefault((k["country"], day, k["kind"], bool(k.get("date"))), []).append((k, day, note))
    rows = []
    for (cc, day, kind, firm), items in groups.items():
        first = items[0][0]
        if len(items) == 1:
            title = first["body"] + ("" if first["territory"] == names[cc] else f", {first['territory']}")
        else:
            title = f"{len(items)} contests: " + ", ".join(k["territory"] for k, _, _ in items)
        lines = [names[cc], components.contest_when(first) + (f" · {items[0][2]}" if items[0][2] else ""),
                 f"{(day - today).days} days from today" + ("" if firm else " at the latest"),
                 components.DATE_STATUS_LABEL[first["date_status"]]
                 + (" · election called" if first["status"] == "called" else "")]
        rows.append({"country": names[cc], "date": pd.Timestamp(day), "kind": kind, "firm": firm,
                     "title": title, "detail": "<br>".join(escape(x) for x in lines)})
    return pd.DataFrame(rows, columns=["country", "date", "kind", "firm", "title", "detail"])


DIM_SHORT = {"overall": "Overall"}


def dim_label(dim: str) -> str:
    return DIM_SHORT.get(dim) or config.river()["dimensions"][dim]["label"]


def scale_of(dim: str) -> dict:
    """The chart header for a view: the names of the two ends and the caption between them."""
    d = config.river()["dimensions"][dim]
    label = d["label"][0].lower() + d["label"][1:] if not d["label"].startswith("EU") else d["label"]
    return {"low": d["low"], "high": d["high"],
            "caption": "Political leaning of party support" if dim == "overall" else f"Leaning on {label}"}


def rail_html(months: int, dim: str | None = None) -> str:
    """The left rail: title and one line. With `dim`, also the issue tiles as a fixed list (the
    snapshot cannot switch view; the app draws the tiles as a control instead)."""
    out = ('<div class="rg gl-rail"><h2 class="gl-title">Europe at a glance</h2>'
           f'<p class="rg-muted gl-small">Where party support leans since 1999, and the elections of the next {months} '
           "months. Time runs down the page.</p>")
    if dim:
        tiles = "".join(
            f'<li class="gl-tile{" gl-on" if k == dim else ""}">{escape(dim_label(k))}'
            f'<span>{escape(d["low"])} ↔ {escape(d["high"])}</span></li>' for k, d in config.river()["dimensions"].items())
        out += (f'<div class="gl-lbl">Lean on</div><ul class="gl-tiles">{tiles}</ul>'
                '<p class="rg-muted gl-small">This snapshot shows the overall view. The app switches between the five.</p>')
    return out + "</div>"


def _lean(v: float) -> str:
    return ("+" if v > 0 else "−" if v < 0 else "") + f"{abs(v):.1f}"


def bars_html(event: dict, rows: list[dict]) -> str:
    """Party rows as short bars in the party's colour; names and figures stay in ink."""
    top = max(r["value"] for r in event["rows"])
    seats = event["unit"] == "seats"
    cells = "".join(
        f'<span title="{escape(r["name"], quote=True)}">{escape(r["short"])}</span>'
        f'<span class="gl-track"><span class="gl-fill" style="width:{100 * r["value"] / top:.1f}%;'
        f'background:{escape(r["colour"], quote=True)}"></span></span>' + (
        f'<span class="gl-v">{r["value"]:.0f}</span>' if seats else f'<span class="gl-v">{r["value"]:.1f}%</span>')
        + f'<span class="gl-d">{"" if r["delta"] is None else (f"{r['delta']:+.0f}" if seats else _lean(r["delta"]))}</span>'
        for r in rows)
    return f'<div class="gl-bars">{cells}</div>'


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def next_card_html(event: dict) -> str:
    top = sorted((r for r in event["rows"] if not r["others"]), key=lambda r: -r["value"])[:glance.TOP_PARTIES]
    when = ("" if event["firm"] else "by ") + components.fmt_date(event["date"])
    return (f'<div class="rg gl-card"><div><b>{escape(glance.title(event))}</b>'
            f'<div class="rg-muted gl-small">{when} · {event["days"]} days</div></div>{bars_html(event, top)}</div>')


def next_head_html() -> str:
    return ('<div class="rg"><h3 class="gl-h">Next up</h3><p class="rg-muted gl-small">The next '
            f"{glance.NEXT_UP} national elections with polling. Choose any election under the river for its "
            "latest polling.</p></div>")


def group_head_html(row: dict) -> str:
    return (f'<div class="rg"><h3 class="gl-h">{escape(row["country"])}: {len(row["items"])} regional elections</h3>'
            f'<p class="rg-muted gl-small">{components.fmt_date(row["date"])} · {row["days"]} days away. '
            "The leading party in each; open one for its full polling.</p></div>")


def group_list_html(row: dict) -> str:
    """A shared row's contests with each one's leading party (the snapshot's form of the app's buttons)."""
    items = "".join(f'<li><span>{escape(e["territory"])}</span><span class="rg-muted">{escape(glance.lead_note(e))}</span></li>'
                    for e in row["items"])
    return f'<ul class="rg gl-mem">{items}</ul>'


def detail_html(event: dict, position: float | None, has_scale: bool = True) -> str:
    """One election's latest polling: parties left to right, change since the last election, what the
    average rests on, and where the country sits today on the chosen scale."""
    kind = ("President" if event["kind"] == "presidential" else event["body"] if event["tier"] == "national"
            else f'{event["territory"]} · {event["body"]}')
    out = [f'<div class="rg gl-detail"><h3 class="gl-h">{escape(event["country"])}: {escape(kind)}</h3>'
           f'<p class="rg-muted gl-small">{escape(event["when"])} · {event["days"]} days away'
           f'{"" if event["firm"] else " at the latest"}</p>'
           f'<p><span class="rg-pill{"" if event["firm"] else " rg-watch"}">{escape(event["status"])}</span></p>']
    meta = event["meta"]
    if meta:
        thin = meta["n_polls"] < logic.river_settings()["thin_below_polls"]
        out.append(bars_html(event, event["rows"]))
        out.append(
            '<p class="rg-muted gl-small">Parties in left-to-right order'
            + (", in seats" if event["unit"] == "seats" else "") + ". Last column: change since the last election. "
            f'Average of {_plural(meta["n_polls"], "poll")} from {_plural(meta["n_pollsters"], "pollster")} over '
            f'{meta["window_days"]} days, as of {components.fmt_date(meta["date"])}.</p>')
        if thin:
            out.append(f'<p class="rg-banner gl-small">Thin: fewer than {logic.river_settings()["thin_below_polls"]} polls.</p>')
    else:
        out.append('<p><b>Not yet polled.</b> <span class="rg-muted">No polls for this contest so far.</span></p>')
    if position is not None:
        out.append(f'<p class="gl-small">{escape(event["country"])} sits at <b>{_lean(position)}</b> on this scale today'
                   f'{"" if event["tier"] == "national" else " (national position)"}.</p>')
    elif has_scale:
        out.append(f'<p class="rg-muted gl-small">{escape(event["country"])} has no position on this scale.</p>')
    return "".join(out) + "</div>"


def chart_rows(rows: list[dict], now: dict[str, float]) -> list[dict]:
    """Calendar rows as the chart takes them: each with its country's position today on the view."""
    return [dict(key=r["key"], date=r["date"], days=r["days"], firm=r["firm"], national=r["national"], label=r["label"],
                 note=r["note"], count=len(r["items"]), x=now.get(r["cc"])) for r in rows]


def timeline(today: dt.date, data_dir: Path, dim: str, selected: str | None = None):
    """The timeline figure for one view, with the chosen election's row and country marked."""
    view = glance.views(today, data_dir)[dim]
    names = {c["code"]: c["name"] for c in config.countries()}
    rows = glance.calendar_rows(glance.events(today, data_dir))
    row, _ = glance.find(rows, selected)
    return charts.europe_timeline(
        view["river"], {names[cc]: pts for cc, pts in view["lines"].items() if cc in names}, chart_rows(rows, view["now"]),
        today, scale_of(dim), highlight=row["country"] if row else None, selected=row["key"] if row else None)


RIVER_CREDIT = ('<p class="rg-muted gl-small">Positions: Chapel Hill Expert Survey trend file 1999–2024. Polls: Wikipedia '
                "poll tables (CC BY-SA 4.0), DAWUM (ODbL), SwedishPolls. How the river is made is on the Method tab.</p>")


def lower_blocks(today: dt.date, data_dir: Path, *, river: bool) -> list:
    """Everything under the landing section: the calendar (as a chart when there is no river, and as a
    table), the monthly review list, then an appendix holding data freshness and the review queue."""
    ahead, horizon, months = glance.upcoming(today)
    countries = config.countries()
    due = [j for j in config.judgements() if j["review_by"] <= _add_months(today, 1)]
    due.sort(key=lambda j: (j["review_by"], j["id"]))
    watch = [j for j in config.judgements() if j["status"] == "on_watch" and j not in due]
    hollow = "A hollow mark is a deadline or an expected window, not a fixed date."
    blocks: list = [Html(
        f'<div class="rg"><h2>Election calendar: the next {months} months</h2>'
        f'<p class="rg-muted">{len(ahead)} contests with a date, a legal deadline or an expected window up to '
        f"{components.fmt_date(horizon)}. " + ("They are the rows under the river above. " + hollow if river else
                                                "Hover a mark for the contest. " + hollow) + "</p></div>")]
    if not river:
        marks = calendar_marks(ahead, today)
        if not marks.empty:
            blocks.append(Figure(charts.election_calendar(marks, today, horizon), "calendar"))
    blocks.append(Expander(f"Show the calendar as a table ({len(ahead)} contests)",
                           [Html(components.calendar_html(ahead, countries))]))
    blocks.append(Html(
        '<div class="rg"><h2>Monthly review list</h2>'
        f"<h3>Due for review within a month ({len(due)})</h3>" + components.judgement_list_html(due)
        + f"<h3>On watch ({len(watch)})</h3>"
        '<p class="rg-muted">On-watch entries are reviewed every month whether or not anything fired.</p>'
        + components.judgement_list_html(watch) + "</div>"))
    # housekeeping, kept out of the reader's way
    parts = [(name, html) for name, html in (("Data freshness", freshness_html(data_dir, today)),
                                             ("review queue", queue_html(data_dir))) if html]
    if parts:
        label = " and ".join(name for name, _ in parts)
        blocks.append(Html('<div class="rg"><h2>Appendix</h2></div>'))
        blocks.append(Expander(label[0].upper() + label[1:], [Html("".join(html for _, html in parts))]))
    return blocks


UNAVAILABLE = ('<div class="rg"><p class="rg-banner">The river of opinion is unavailable: its data file could not be '
               "read. The election calendar below is unaffected.</p></div>")


def build(today: dt.date | None = None, data_dir: Path = data.DATA) -> list:
    """The Overview tab as blocks, as the snapshot shows it: the overall view with the "Next up" panel,
    then the lists. Without river data the page says so and shows the calendar chart instead."""
    today = today or dt.datetime.now(dt.timezone.utc).date()
    if not glance.views(today, data_dir):
        return [Html(UNAVAILABLE)] + lower_blocks(today, data_dir, river=False)
    months = glance.upcoming(today)[2]
    panel = next_head_html() + "".join(next_card_html(e) for e in glance.next_up(glance.events(today, data_dir)))
    top = Columns([[Html(rail_html(months, "overall"))],
                   [Figure(timeline(today, data_dir, "overall"), "glance"), Html(f'<div class="rg">{RIVER_CREDIT}</div>')],
                   [Html(f'<div class="gl-panel">{panel}</div>')]], widths=LAYOUT, cls="gl-layout")
    return [top] + lower_blocks(today, data_dir, river=True)


def page_html(today: dt.date | None = None, data_dir: Path = data.DATA) -> str:
    """The Overview tab as static HTML (charts need Plotly on the page; scripts/snapshot.py adds it)."""
    return to_html(build(today, data_dir))


LAYOUT = [4, 15, 7]            # rail, chart, panel
SEL, DIM, TAB = "glance_sel", "lean", "tab"


def _choose(key: str | None) -> None:
    import streamlit as st

    st.session_state[SEL] = key


def _open_tab(country: str) -> None:
    """The tab strip is bound to the `tab` key (app/streamlit_app.py); setting it opens that country."""
    import streamlit as st

    st.session_state[TAB] = country


def _clicked(chart_key: str) -> None:
    """A click on a calendar row or mark: choose that election, or let go of it if it was chosen."""
    import streamlit as st

    state = st.session_state.get(chart_key) or {}
    for point in (state.get("selection") or {}).get("points", []):
        tag = point.get("customdata")
        key = tag[0] if isinstance(tag, (list, tuple)) and tag else tag
        if isinstance(key, str) and (key.startswith("group:") or "-" in key):
            st.session_state[SEL] = None if st.session_state.get(SEL) == key else key
            return


def render() -> None:
    import streamlit as st

    today = dt.datetime.now(dt.timezone.utc).date()
    views = glance.views(today, data.DATA)
    if not views:
        to_streamlit(build(today))
        return
    events = glance.events(today, data.DATA)
    rows = glance.calendar_rows(events)
    months = glance.upcoming(today)[2]
    dims = config.river()["dimensions"]
    names: dict[str, str] = {}                               # every key the panel can show, in row order
    for r in rows:
        when = ("" if r["firm"] else "by ") + components.fmt_date(r["date"])
        if len(r["items"]) > 1:
            names[r["key"]] = f"{when} · {r['label']}"
        for e in r["items"]:
            names[e["id"]] = (f"{when} · {glance.title(e)}" if len(r["items"]) == 1
                              else f"      {e['territory']} ({e['country']})")
    if st.session_state.get(SEL) not in names:
        st.session_state[SEL] = None
    rail, middle, side = st.columns(LAYOUT, gap="medium")
    with rail:
        st.html(rail_html(months))
        dim = st.radio("Lean on", list(dims), format_func=dim_label, key=DIM, bind="query-params",
                       captions=[f"{d['low']} ↔ {d['high']}" for d in dims.values()]) or "overall"
    selected = st.session_state[SEL]
    row, event = glance.find(rows, selected)
    now = views[dim]["now"]
    with side:
        st.selectbox("Election", list(names), format_func=names.get, key=SEL, index=None,
                     placeholder="Choose an election, or click one under the river")
        if row is None:
            st.html(next_head_html())
            for e in glance.next_up(events):
                st.html(next_card_html(e))
                st.button(f"Full polling: {glance.title(e)}", key=f"glance-next-{e['id']}", on_click=_choose, args=(e["id"],))
        else:
            st.button("← Next up", key="glance-back", type="tertiary", on_click=_choose, args=(None,))
            if event is None:
                st.html(group_head_html(row))
                for e in row["items"]:
                    st.button(f"{e['territory']} · {glance.lead_note(e)}", key=f"glance-mem-{e['id']}", type="tertiary",
                              on_click=_choose, args=(e["id"],))
            else:
                if len(row["items"]) > 1:
                    st.button(f"← {row['label']}", key="glance-up", type="tertiary", on_click=_choose, args=(row["key"],))
                st.html(detail_html(event, now.get(event["cc"])))
                label = (f"Open the {event['country']} tab →" if event["meta"]
                         else f"See {event['country']}’s national polling →")
                st.button(label, key="glance-open", on_click=_open_tab, args=(event["country"],))
    with middle:
        chart_key = f"glance-{dim}-{selected}"               # a new chart per choice, so every click is a fresh one
        st.plotly_chart(timeline(today, data.DATA, dim, selected), key=chart_key, config=PLOTLY_CONFIG,
                        on_select=lambda: _clicked(chart_key), selection_mode="points")
        st.html(f'<div class="rg">{RIVER_CREDIT}</div>')
    to_streamlit(lower_blocks(today, data.DATA, river=True))
