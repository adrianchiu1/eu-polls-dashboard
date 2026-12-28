"""Every page renders from configuration, and the register shows every entry."""
import datetime as dt
from html import escape
from pathlib import Path

import pandas as pd
import pytest

from app import blocks, components
from app.views import appendix, country, method, overview
from pipeline import config

CODES = [c["code"] for c in config.countries()]


def test_eighteen_tabs_in_order():
    assert len(CODES) == 18
    assert CODES[0] == "DE" and CODES[-1] == "UK"


def test_register_shows_every_entry_once_per_group():
    html = method.page_html()
    for j in config.judgements():
        assert html.count(f'id="{j["id"]}"') == 1, j["id"]
    watch = [j for j in config.judgements() if j["status"] == "on_watch"]
    assert html.count('id="watch-') == len(watch)


def test_calendar_shows_every_contest():
    html = method.page_html()
    for k in config.contests():
        assert k["contest_id"] in html


@pytest.mark.parametrize("code", CODES)
def test_country_page_renders_own_entries_only(code, tmp_path):
    html = blocks.to_html(country.build(code, dt.date(2026, 11, 23), data_dir=tmp_path))
    for j in config.judgements():
        assert (f'id="{j["id"]}"' in html) == (j["country"] == code)
    for k in config.contests(code):
        if k["tier"] == "national":
            assert escape(k["body"]) in html


def test_presidential_first_listing_order():
    """On a presidential-first tab the national contests come before any sub-national one."""
    tiers = [k["tier"] for k in config.contests("FR")]
    assert tiers == sorted(tiers, key=lambda t: t != "national")


def test_overview_window_comes_from_settings():
    today = dt.date(2026, 11, 23)
    html = overview.page_html(today)
    assert "Data freshness" not in appendix.page_html(today, Path("/nonexistent"))
    assert "Data freshness" in appendix.page_html(today)
    assert "es-parl-2026" in html          # 29 Nov 2026, inside the window
    assert "de-parl-2029" not in html      # spring 2029, outside it
    months = config.settings()["contests"]["subnational_window_months"]
    assert f"next {months} months" in html


def test_contest_when_variants():
    assert components.contest_when({"date": dt.date(2027, 4, 18)}) == "18 Apr 2027"
    both = components.contest_when({"date": dt.date(2027, 4, 18), "round_dates": [dt.date(2027, 4, 18), dt.date(2027, 5, 2)]})
    assert both == "18 Apr 2027 and 2 May 2027"
    assert components.contest_when({"date": None, "deadline": dt.date(2027, 7, 25)}) == "By 25 Jul 2027"
    assert components.contest_when({"date": None}) == "No date known"


def test_html_is_escaped():
    j = dict(config.judgements()[0], question="<script>x</script>")
    assert "<script>" not in components.judgement_html(j)


def test_stylesheets_hold_no_markup():
    """Streamlit's HTML sanitiser drops a whole stylesheet that contains an angle bracket."""
    assert "<" not in components.css(dark=True)


def test_spectrum_order_puts_unscored_parties_last():
    from app import logic
    rows = [dict(party_id="a", lr_score=7.0, average=30), dict(party_id="b", lr_score=None, average=20),
            dict(party_id="c", lr_score=2.0, average=10), dict(party_id="others", lr_score=None, average=5)]
    assert [r["party_id"] for r in logic.spectrum_order(rows)] == ["c", "a", "b", "others"]


def test_joint_list_lookup_ignores_coalitions(monkeypatch):
    from pipeline import parties
    rows = [dict(party_id="xx-a", type="party", short="A", name="A"), dict(party_id="xx-b", type="party", short="B", name="B"),
            dict(party_id="xx-bloc", type="alliance", short="Bloc", name="Bloc", members=["xx-a", "xx-b"], coalition=True),
            dict(party_id="xx-a-b", type="alliance", short="A+B", name="A+B", members=["xx-a", "xx-b"])]
    monkeypatch.setattr(parties, "load", lambda cc: rows)
    assert parties.Resolver("XX").alliance({"xx-a", "xx-b"}) == "xx-a-b"
    assert [c["party_id"] for c in parties.coalitions("XX")] == ["xx-bloc"]


def test_expected_windows_place_a_contest_in_time():
    assert config.window_end("about 2027-09-26 (likely, not fixed)") == dt.date(2027, 9, 26)
    assert config.window_end("September 2027, date to confirm") == dt.date(2027, 9, 30)
    assert config.window_end("autumn 2028") == dt.date(2028, 12, 31)
    assert config.window_end("spring 2029") == dt.date(2029, 6, 30)
    assert config.window_end("2029") == dt.date(2029, 12, 31)
    assert config.window_end("not known") is None


def test_calendar_marks_group_contests_sharing_a_day_and_split_rounds():
    today = dt.date(2026, 11, 25)
    ahead = [k for k in config.contests() if today <= config.contest_sort_date(k) <= dt.date(2028, 5, 25)]
    marks = overview.calendar_marks(ahead, today)
    spain = marks[(marks["country"] == "Spain") & (marks["kind"] == "regional")]
    assert len(spain) == 1 and spain["title"].iloc[0].startswith("10 contests: ")      # ten communities, one mark
    france = marks[(marks["country"] == "France") & (marks["kind"] == "presidential")]
    assert sorted(france["date"].dt.date) == [dt.date(2027, 4, 11), dt.date(2027, 4, 25)]   # both rounds
    greece = marks[marks["country"] == "Greece"]
    assert not greece["firm"].iloc[0] and "at the latest" in greece["detail"].iloc[0]   # a deadline is hollow
    fig = overview.charts.election_calendar(marks, today, dt.date(2028, 5, 25))
    assert sum(len(t.x) for t in fig.data) == len(marks)


def test_matchups_put_the_candidate_further_left_on_the_left(monkeypatch):
    from app import logic
    from pipeline import parties
    look = {"xx-right": dict(short="Right", name="Right", colour="#000000", lr_score=8.0),
            "xx-left": dict(short="Left", name="Left", colour="#ffffff", lr_score=2.0)}
    monkeypatch.setattr(parties, "display", lambda cc, pid: dict(look[pid]))
    avg = pd.DataFrame([dict(contest_id="xx-pres-1", lineup_id="r2", round=2, date=pd.Timestamp("2026-12-01"),
                             party_id=p, average=v, n_polls=3) for p, v in (("xx-right", 55.0), ("xx-left", 45.0))])
    rows = logic.matchup_rows({"contest_id": "xx-pres-1", "country": "XX"}, avg, dt.date(2026, 12, 1))
    assert (rows["a_short"].iloc[0], rows["b_short"].iloc[0]) == ("Left", "Right")


def test_spectrum_order_keeps_others_last_even_when_it_is_the_largest_unscored():
    from app import logic
    rows = [dict(party_id="others", lr_score=None), dict(party_id="b", lr_score=None), dict(party_id="a", lr_score=5.0)]
    assert [r["party_id"] for r in logic.spectrum_order(rows)] == ["a", "b", "others"]


def test_a_party_placed_beside_a_neighbour_sits_there_and_gets_no_score():
    from app import logic

    rows = [dict(party_id="a", lr_score=8.8, lr_place=8.8), dict(party_id="b", lr_score=None, lr_place=7.731),
            dict(party_id="c", lr_score=7.73, lr_place=7.73), dict(party_id="d", lr_score=None, lr_place=None)]
    assert [r["party_id"] for r in logic.spectrum_order(rows)] == ["c", "b", "a", "d"]
    assert rows[1]["lr_score"] is None


# --- Overview: the river of opinion and the calendar under it --------------------------------------

FORBIDDEN = ("left bloc", "right bloc", "centre bloc", "left total", "right total")
TODAY = dt.date(2026, 12, 11)


def test_weighted_quantile_puts_each_country_at_the_midpoint_of_its_weight():
    from app import logic
    items = [(0.0, 1.0), (1.0, 1.0), (2.0, 2.0)]            # midpoints at 0.125, 0.375 and 0.75 of the weight
    assert logic.weighted_quantile(items, 0.375) == pytest.approx(1.0)
    assert logic.weighted_quantile(items, 0.25) == pytest.approx(0.5)        # halfway between the first two
    assert logic.weighted_quantile(items, 0.5625) == pytest.approx(1.5)
    assert logic.weighted_quantile(items, 0.05) == 0.0 and logic.weighted_quantile(items, 0.99) == 2.0   # flat beyond the ends
    assert logic.weighted_quantile([(5.0, 1.0), (1.0, 100.0)], 0.5) == pytest.approx(1.0, abs=0.05)      # weight decides


def test_country_line_falls_back_to_survey_waves_before_its_weekly_values():
    from app import logic
    weekly = pd.DataFrame({"country": ["AA", "AA", "AA"], "date": ["2020-01-01", "2020-07-01", "2023-01-01"],
                           "overall": [1.0, 2.0, 3.0]})
    waves = pd.DataFrame({"dimension": ["overall"] * 4, "country": ["AA", "AA", "AA", "BB"],
                          "year": [2010, 2014, 2021, 2014], "centre": [-1.0, 0.0, 9.0, 0.5]})
    lines = logic.country_lines(weekly, waves, "overall", dt.date(2024, 1, 1))
    assert [p[2] for p in lines["AA"]] == [False, False, True, True, True]   # the 2021 wave gives way to weekly values
    assert logic.line_value(lines["AA"], 2012.5, 1.5) == pytest.approx(-0.5)  # straight between two waves
    assert logic.line_value(lines["AA"], 2020.25, 1.5) == pytest.approx(1.5, abs=0.01)
    assert logic.line_value(lines["AA"], 2022.0, 1.5) is None                # a weekly gap longer than the limit
    assert logic.line_value(lines["AA"], 2005.0, 1.5) is None                # before the line starts
    assert logic.positions_today(lines) == {"AA": 3.0}                        # waves alone give no position today
    assert logic.line_value(lines["BB"], 2014.5, 1.5) == 0.5


def test_river_needs_the_minimum_number_of_countries():
    from app import logic
    lines = {f"C{i}": [(1999.5, float(i), False), (2010.5, float(i), False)] for i in range(8)}
    weights = {c: 1.0 for c in lines}
    band = logic.river(lines, weights, dt.date(2005, 1, 1), min_countries=8)
    assert len(band) == 23 and band["t"].iloc[0] == 1999.5 and band["t"].iloc[-1] == pytest.approx(2005.0)
    assert (band["q50"] == 3.5).all() and (band["q10"] < band["q25"]).all() and (band["q75"] < band["q90"]).all()
    del lines["C7"]
    assert logic.river(lines, weights, dt.date(2005, 1, 1), min_countries=8).empty
    assert logic.river_settings()["min_countries"] >= 1 and logic.river_settings()["max_gap_years"] > 0


def test_river_is_smoothed_one_two_one_in_time():
    from app import logic
    lines = {"A": [(1999.5, 0.0, False), (1999.75, 4.0, False), (2000.0, 0.0, False)]}
    band = logic.river(lines, {"A": 1.0}, dt.date(2000, 1, 1), min_countries=1)
    assert list(band["q50"]) == pytest.approx([1.0, 2.0, 1.0])


def _event(cid, cc, day, tier="subnational", lead=None):
    rows = [dict(short=lead, name=lead, colour="#000000", value=30.0, delta=None, others=False),
            dict(short="Others", name="Others", colour="#999999", value=40.0, delta=None, others=True)] if lead else []
    return dict(id=cid, cc=cc, country={"ES": "Spain", "DE": "Germany"}[cc], body="Parliament", territory=cid, kind="regional",
                tier=tier, date=day, days=10, firm=True, when="", status="Fixed", unit="pct", rows=rows,
                meta=dict(date=day, n_polls=1, n_pollsters=1, window_days=90) if lead else None)


def test_calendar_rows_group_subnational_contests_of_one_country_on_one_day():
    from app import glance
    day = dt.date(2027, 5, 23)
    evts = [_event("es-a", "ES", day, lead="PP"), _event("de-a", "DE", day, lead="CDU"), _event("es-b", "ES", day, lead="PP"),
            _event("es-c", "ES", day, lead="PSOE"), _event("es-d", "ES", day), _event("es-parl", "ES", day, tier="national", lead="PP"),
            _event("es-e", "ES", dt.date(2027, 6, 1))]
    rows = glance.calendar_rows(evts)
    assert [len(r["items"]) for r in rows] == [4, 1, 1, 1]              # a national contest and another day stand alone
    assert rows[0]["key"] == "group:ES:2027-05-23" and rows[0]["label"] == "Spain · 4 regional elections"
    assert rows[0]["note"] == "PP leads 2, PSOE leads 1"               # Others never leads; the unpolled one is not counted
    assert rows[3]["note"] == "not yet polled"
    assert glance.find(rows, "es-c")[1]["id"] == "es-c" and glance.find(rows, rows[0]["key"]) == (rows[0], None)


def test_real_calendar_rows_and_next_up():
    from app import glance
    evts = glance.events(TODAY)
    assert glance.events(TODAY) is evts                                 # a rerun reuses the table
    rows = glance.calendar_rows(evts)
    assert sum(len(r["items"]) for r in rows) == len(evts) == len(glance.upcoming(TODAY)[0])
    spain = [r for r in rows if r["cc"] == "ES" and len(r["items"]) > 1]
    assert len(spain) == 1 and len(spain[0]["items"]) == 10
    nxt = glance.next_up(evts)
    assert len(nxt) == glance.NEXT_UP and all(e["tier"] == "national" and e["meta"] for e in nxt)


def test_timeline_figure_has_the_calendar_rows_and_the_today_rule():
    from app import glance
    rows = glance.calendar_rows(glance.events(TODAY))
    fig = overview.timeline(TODAY, overview.data.DATA, "overall", "fr-pres-2027")
    by_name = {t.name: t for t in fig.data}
    assert {c[0] for c in by_name["calendar rows"].customdata} == {r["key"] for r in rows}
    now = glance.views(TODAY)["overall"]["now"]
    assert len(by_name["elections"].x) == sum(r["cc"] in now for r in rows)      # no mark without a position
    assert by_name["selected country"].line.color == overview.charts.ACCENT
    assert any(s.name == "today" for s in fig.layout.shapes)
    texts = [a.text for a in fig.layout.annotations]
    assert any(t.startswith("<b>Today, 11 Dec 2026") for t in texts) and any(t.startswith("Next: ") for t in texts)
    assert sum("no position" in t for t in texts) == sum(r["cc"] not in now for r in rows)
    assert any("LEFT" in t for t in texts) and any("RIGHT" in t for t in texts)
    eu = overview.timeline(TODAY, overview.data.DATA, "eu")
    assert any("FOR INTEGRATION" in a.text for a in eu.layout.annotations)


def test_overview_page_has_the_river_calendar_and_no_sides_summed():
    html = overview.page_html(TODAY)
    for needle in ("Europe at a glance", "Next up", "gl-layout", 'id="glance"', "regional elections",
                   "Show the calendar as a table", "Chapel Hill Expert Survey"):
        assert needle in html, needle
    assert 'id="calendar"' not in html                                  # the old chart is the fallback only
    for upkeep in ("Data freshness", "Review queue", "Monthly review list"):   # those are on the Appendix tab
        assert upkeep not in html, upkeep
    # the register on the Method page quotes the rule itself (G-013), so only the river section is checked there
    for page in (html, blocks.to_html(method.river_blocks()), overview.detail_html(overview.glance.events(TODAY)[3], 0.4)):
        assert not any(p in page.lower() for p in FORBIDDEN)


def test_overview_falls_back_when_the_river_file_is_missing(tmp_path):
    import shutil
    for f in overview.data.DATA.glob("averages_F*.csv"):
        shutil.copy(f, tmp_path / f.name)
    html = overview.page_html(TODAY, tmp_path)
    assert "river of opinion is unavailable" in html and 'id="calendar"' in html and "gl-layout" not in html
    assert "Show the calendar as a table" in html
    (tmp_path / "river_weekly.csv").write_text("country,date,overall\n", encoding="utf-8")    # present but empty
    assert "river of opinion is unavailable" in overview.page_html(TODAY, tmp_path)


def test_polling_panel_says_what_the_average_rests_on():
    evts = overview.glance.events(TODAY)
    polled = next(e for e in evts if e["meta"] and e["meta"]["n_polls"] < 3)
    html = overview.detail_html(polled, None)
    assert "Thin: fewer than 3 polls" in html and "left-to-right order" in html and "has no position" in html
    unpolled = next(e for e in evts if not e["meta"])
    assert "Not yet polled" in overview.detail_html(unpolled, 0.5)


def test_appendix_explains_the_river_with_equations_in_its_own_panel():
    html = appendix.page_html(TODAY)
    assert 'id="river"' in html and html.count('class="rg-eq"') == 4 and "Cited from memory" in html
    assert "Chapel Hill Expert Survey trend file 1999–2024" in html and "CC BY-SA 4.0" in html
    names = [f'<p class="rg-panel-name">{n}</p>' for n in appendix.PANELS]
    assert html.index(names[0]) < html.index("Monthly review list") < html.index(names[1]) < html.index('id="river"')
    assert blocks.has_math(appendix.build(TODAY)) and not blocks.has_math(overview.build(TODAY))
    page = method.page_html()                                   # the Method page points there and carries no equations
    assert not blocks.has_math(method.build()) and 'class="rg-eq"' not in page and "River of opinion: method" in page


def test_country_names_link_to_their_tabs_and_the_snapshot_drops_the_links():
    import importlib.util
    spec = importlib.util.spec_from_file_location("snapshot", Path(__file__).resolve().parents[1] / "scripts" / "snapshot.py")
    snapshot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(snapshot)
    assert components.tab_link("Czechia") == '<a class="rg-tab" href="?tab=Czechia" target="_self">Czechia</a>'
    assert 'href="?tab=United%20Kingdom"' in components.tab_link("United Kingdom")
    html = overview.page_html(TODAY)
    assert 'class="rg-tab" href="?tab=' in html
    page = snapshot.build(["overview"], "t", TODAY)
    assert 'class="rg-tab"' not in page and "?tab=" not in page


def test_trend_names_the_leaders_and_greys_the_rest():
    from app import charts
    days = pd.date_range("2025-01-01", "2026-12-01", freq="D")
    parties = [dict(party_id=p, short=p.upper(), name=p, colour=c) for p, c in (("a", "#aa0000"), ("b", "#0000aa"), ("c", "#00aa00"))]
    lines = pd.concat([pd.DataFrame({"date": days, "party_id": p, "average": v}) for p, v in (("a", 30.0), ("b", 29.5), ("c", 4.0))])
    points = pd.DataFrame({"date": [days[-5]], "party_id": ["a"], "value": [31.0], "pollster": ["X"]})
    fig = charts.trend(points, lines, parties, "pct", leaders=["a", "b"], start="2026-01-01")
    named = [a.text for a in fig.layout.annotations]
    assert len(named) == 2 and "<b>A</b> 30%" in named[0] and not any("C" in t for t in named)   # c is a grey line
    grey = [t for t in fig.data if t.mode == "lines" and t.line.color == charts.QUIET_LINE]
    assert [t.name for t in grey] == ["C"]
    assert min(min(t.x) for t in fig.data if t.mode == "lines") >= pd.Timestamp("2026-01-01")    # the window starts it
    ys = sorted(a.y for a in fig.layout.annotations)
    assert ys[1] - ys[0] >= charts.TREND["label_px"] / charts.TREND["plot_px"] * fig.layout.yaxis.range[1] - 1e-9  # no overlap
    assert len(charts.trend(points, lines, parties).layout.annotations) == 3                     # no leaders given: all named


def test_bars_print_the_change_since_the_election_and_the_caption_follows_the_charts():
    from app import charts
    rows = pd.DataFrame({"short": ["A", "B"], "name": ["A", "B"], "colour": ["#aa0000", "#0000aa"], "average": [30.0, 20.0],
                         "delta_election": [2.5, None], "delta_window": [0.1, 0.2]})
    texts = [a.text for a in charts.ranked_bars(rows, "pct", None, "Since election").layout.annotations]
    assert texts == ["+2.5", "Since election"]
    assert not charts.ranked_bars(rows, "pct").layout.annotations
    html = blocks.to_html(country.build("DE", TODAY))
    assert html.index('id="bars-') < html.index("Hover a bar for the change over 30 days")
    assert "Hover a bar for the change since the last election" not in html


def test_every_country_line_names_itself_and_a_chosen_country_stands_out():
    from app import charts
    plain = overview.timeline(TODAY, overview.data.DATA, "overall")
    lines = [t for t in plain.data if t.customdata is not None and str(t.customdata[0][0]).startswith("country:")]
    assert len(lines) >= 10 and all(t.hovertemplate.startswith(t.name + ",") for t in lines)   # grey lines answer a hover
    spain = overview.timeline(TODAY, overview.data.DATA, "overall", focus="Spain")
    accent = [t for t in spain.data if t.mode == "lines" and t.line.color == charts.ACCENT]
    assert len(accent) == 1 and accent[0].customdata[0][0] == "country:Spain"
    marks = next(t for t in spain.data if t.name == "elections")
    assert charts.QUIET in marks.marker.line.color and charts.INK in marks.marker.line.color    # others recede, Spain's stay
    assert charts.QUIET not in next(t for t in plain.data if t.name == "elections").marker.line.color
    tinted = [s for s in spain.layout.shapes if s.fillcolor == charts.TINT]
    rows = overview.glance.calendar_rows(overview.glance.events(TODAY))
    assert len(tinted) == sum(r["country"] == "Spain" for r in rows) > 0


def test_calendar_names_on_the_right_hang_from_the_rightmost_mark():
    """The EU view puts the marks on the left and the names on the right. The names are placed in scale
    units from the rightmost mark, so a wider chart cannot slide the marks under them."""
    fig = overview.timeline(TODAY, overview.data.DATA, "eu")
    marks = next(t for t in fig.data if t.name == "elections")
    names = [a for a in fig.layout.annotations if a.xref == "x" and a.yref == "y" and a.xanchor == "left" and (a.xshift or 0) >= 16
             and a.x == max(marks.x)]
    rows = overview.glance.calendar_rows(overview.glance.events(TODAY))
    assert len(names) == 2 * len(rows)                      # a date and a name per row, all right of every mark


def test_calendar_marks_are_labelled_with_the_country_then_the_poll_leader():
    """A mark is its country's position, so the words beside it are the country and the position; the
    chosen country's line says it is all parties combined."""
    fig = overview.timeline(TODAY, overview.data.DATA, "overall", focus="France")
    texts = [a.text for a in fig.layout.annotations]
    france = next(t for t in texts if ">France +" in t or ">France −" in t)
    assert france.index("France") < france.index(" · ") < france.index(" @ ") and france.rstrip("</span>").endswith("%")
    polled = [t for t in texts if " @ " in t or " leads " in t]                   # the country always comes first
    assert polled and all(t.startswith("<span") and t.index("</span>") < t.index(" · ") for t in polled)
    assert any("all parties, weighted by support" in t for t in texts) and any("all parties combined" in t for t in texts)
    marks = next(t for t in fig.data if t.name == "elections")
    assert all("Polls: " in d[1] and "as a whole sits at" in d[1] for d in marks.customdata)
    event = next(e for e in overview.glance.events(TODAY) if e["country"] == "France")
    assert "not any one party" in overview.detail_html(event, 0.4) and "not any one party" in overview.country_head_html("France", [], 18)
