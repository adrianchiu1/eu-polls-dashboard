"""The river of opinion without Stan: the centre of gravity, the build's fail-closed merge, the
configuration and the past-cycle parser. Nothing here needs config/ches_trend.csv, which is not in
the repository: scores are synthetic."""
import datetime as dt
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from jsonschema import Draft202012Validator

from pipeline import config
from pipeline.adapters import base
from pipeline.river import build, centre, conf, fit, history, waves
from pipeline.river.dimensions import DIMENSIONS

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).parent / "fixtures" / "river"
ORIGIN = pd.Timestamp("2010-01-04")
S = conf.settings()


def flat(share: float, weeks: int, draws: int = 20) -> np.ndarray:
    return np.full((draws, weeks), share)


def one_dimension(scores: dict) -> dict:
    return {"overall": scores}


# --------------------------------------------------------------------------- centre of gravity
def test_centre_is_the_share_weighted_score():
    tracks = [("A", 0, flat(30.0, 60)), ("B", 0, flat(10.0, 60))]
    rows = centre.weekly(ORIGIN, tracks, one_dimension({"A": {2010: -2.0}, "B": {2010: 2.0}}), S)
    assert len(rows) == 60 and rows[0]["date"] == "2010-01-04" and rows[1]["date"] == "2010-01-11"
    assert all(r["overall"] == [-1.0, -1.0, -1.0] for r in rows)          # (30 * -2 + 10 * 2) / 40


def test_band_is_the_configured_percentiles_of_the_draws():
    rng = np.random.default_rng(1)
    a = 30 + rng.normal(0, 3, size=(200, 10))
    rows = centre.weekly(ORIGIN, [("A", 0, a), ("B", 0, flat(30.0, 10, 200))],
                         one_dimension({"A": {2010: -4.0}, "B": {2010: 4.0}}), S)
    expected = np.percentile((-4 * a[:, 0] + 4 * 30) / (a[:, 0] + 30), [S["interval_low_pct"], 50, S["interval_high_pct"]])
    mid, lo, hi = rows[0]["overall"]
    assert lo < mid < hi
    assert [lo, mid, hi] == [round(float(x), 3) for x in expected]


def test_score_moves_linearly_between_waves_and_is_flat_outside_them():
    by_year = {2010: -1.0, 2014: 3.0}
    assert centre.score_at(by_year, np.array([2005.0, 2010.5, 2012.5, 2014.5, 2020.0])).tolist() == [-1.0, -1.0, 1.0, 3.0, 3.0]


def test_negative_draws_count_as_no_support():
    rows = centre.weekly(ORIGIN, [("A", 0, flat(20.0, 5)), ("B", 0, flat(-3.0, 5))],
                         one_dimension({"A": {2010: 1.0}, "B": {2010: -5.0}}), S)
    assert rows[0]["overall"][0] == 1.0


def test_a_hole_in_the_tracks_drops_the_week():
    b = flat(50.0, 300)
    b[:, 100:105] = 0.0                    # half the support is missing for five weeks
    rows = centre.weekly(ORIGIN, [("A", 0, flat(50.0, 300)), ("B", 0, b)],
                         one_dimension({"A": {2010: -1.0}, "B": {2010: 1.0}}), S)
    dates = {r["date"] for r in rows}
    missing = [(ORIGIN + pd.Timedelta(weeks=i)).date().isoformat() for i in range(100, 105)]
    assert len(rows) == 295 and not dates & set(missing)


def test_a_dip_inside_the_hole_fraction_is_kept():
    b = flat(50.0, 300)
    b[:, 100:105] = 50.0 - 100 * (1 - S["hole_fraction"]) + 1          # just above the limit
    rows = centre.weekly(ORIGIN, [("A", 0, flat(50.0, 300)), ("B", 0, b)],
                         one_dimension({"A": {2010: -1.0}, "B": {2010: 1.0}}), S)
    assert len(rows) == 300


def test_too_little_scored_support_leaves_the_dimension_empty():
    scores = {"overall": {"A": {2010: -1.0}, "C": {2010: 1.0}}, "economy": {"A": {2010: -1.0}}}
    short = 100 - S["coverage_min_pct"] + 5            # C's share: coverage of economy falls below the minimum
    rows = centre.weekly(ORIGIN, [("A", 0, flat(100 - short, 8)), ("C", 0, flat(short, 8))], scores, S)
    assert all(r["overall"] is not None and r["economy"] is None for r in rows)
    enough = 100 - S["coverage_min_pct"] - 5
    rows = centre.weekly(ORIGIN, [("A", 0, flat(100 - enough, 8)), ("C", 0, flat(enough, 8))], scores, S)
    assert all(r["economy"] == [-1.0, -1.0, -1.0] for r in rows)


def test_a_party_counts_only_from_shortly_before_its_first_wave():
    # B is first surveyed in 2019: with a four-year lead it carries a score from mid-2015
    weeks = 52 * 9
    rows = centre.weekly(ORIGIN, [("A", 0, flat(90.0, weeks)), ("B", 0, flat(10.0, weeks))],
                         one_dimension({"A": {2010: 0.0}, "B": {2019: 5.0}}), S)
    by_date = {r["date"]: r["overall"][0] for r in rows}
    start = 2019.5 - S["score_lead_years"]
    before = [v for d, v in by_date.items() if dt.date.fromisoformat(d).year < int(start)]
    after = [v for d, v in by_date.items() if dt.date.fromisoformat(d).year > int(start)]
    assert before and set(before) == {0.0}
    assert after and set(after) == {0.5}


def test_no_value_before_the_first_wave_of_the_country():
    rows = centre.weekly(ORIGIN, [("A", 0, flat(50.0, 150))], one_dimension({"A": {2012: 1.0}}), S)
    assert rows[0]["date"].startswith("2012-01") and len(rows) < 150


def test_a_week_with_no_value_on_any_dimension_is_not_a_row():
    scores = {"overall": {"A": {2010: 1.0}}, "eu": {}}
    rows = centre.weekly(ORIGIN, [("A", 0, flat(50.0, 4))], scores, S)
    assert len(rows) == 4 and all(r["eu"] is None for r in rows)


def test_track_scores_weight_joint_tracks_by_vote():
    r = conf.river()
    code = r["ches"]["countries"]["NL"]
    assert r["score_names"]["NL"]["GLPvdA"] == ["PvdA", "GL"]
    trend = pd.DataFrame(dict(year=[2024, 2024, 2024], country=[code] * 3, party=["PvdA", "GL", "VVD"], vote=[30.0, 10.0, 20.0],
                              lrgen=[3.0, 1.0, 8.0], lrecon=[3.0, 1.0, 8.0], galtan=[2.0, 2.0, 5.0],
                              immigrate_policy=[np.nan] * 3, eu_position=[7.0, 7.0, 4.0]))
    overall = centre.track_scores(trend, "overall", "NL")
    assert overall["GLPvdA"] == {2024: pytest.approx(-2.5)}             # (30 * 3 + 10 * 1) / 40 - 5
    assert overall["VVD"] == {2024: 3.0}
    assert centre.track_scores(trend, "immigration", "NL")["VVD"] == {}          # not asked: no score
    assert centre.track_scores(trend, "eu", "NL")["VVD"] == {2024: 0.0}          # 4 of 1..7 is the middle
    assert centre.track_scores(trend, "eu", "NL")["GLPvdA"] == {2024: -5.0}      # 7 is fully for integration


def test_waves_need_enough_of_the_vote_scored():
    r = conf.river()
    dk, se = r["ches"]["countries"]["DK"], r["ches"]["countries"]["SE"]
    trend = pd.DataFrame(dict(
        year=[2019] * 4, country=[dk, dk, se, se], party=list("abcd"), vote=[60.0, 30.0, 40.0, 10.0], electionyear=[2019] * 4,
        lrgen=[3.0, 8.0, 5.0, 5.0], lrecon=[3.0, 8.0, 5.0, 5.0], galtan=[3.0, 8.0, 5.0, 5.0],
        immigrate_policy=[3.0, 8.0, 5.0, 5.0], eu_position=[4.0, 4.0, 4.0, 4.0]))
    got = waves.rows(trend, S)
    assert {row["country"] for row in got} == {"DK"}                    # Sweden: half the vote scored, under the minimum
    first = got[0]
    assert first == dict(dimension="overall", country="DK", year=2019, centre=round((60 * -2 + 30 * 3) / 90, 3),
                         coverage=90.0, election=2019)
    assert [row["dimension"] for row in got] == list(DIMENSIONS)


# --------------------------------------------------------------------------- the build
def fit_file(folder: Path, cc: str, weeks: list[dict], **extra) -> None:
    doc = dict(country=cc, fitted_on="2026-12-06", seed=S["seed"], latest_poll="2026-12-01", weeks=weeks,
               tracks={"A": dict(rhat_max=1.01, ess_min=400.0, divergences=0, attempts=1),
                       "B": dict(rhat_max=S["retry_rhat"] + 0.1, ess_min=30.0, divergences=3, attempts=2)}, **extra)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{cc}.json").write_text(json.dumps(doc), encoding="utf-8")


def weeks_of(n: int, start: str = "2026-01-05", shift: float = 0.0) -> list[dict]:
    first = dt.date.fromisoformat(start)
    out = []
    for i in range(n):
        v = round(0.5 + shift + i / 1000, 3)
        out.append(dict(date=(first + dt.timedelta(weeks=i)).isoformat(), overall=[v, v - 0.045, v + 0.1],
                        economy=[-0.004, -0.2, 0.3], social=None, immigration=[1.0, 1.0, 1.0], eu=[-2.005, -2.1, -1.9]))
    return out


def run_build(fits: Path, data: Path, only=("DK", "SE"), **kw):
    return build.build(fits, data, dt.date(2026, 12, 6), list(only), trend_csv=data / "no-trend.csv", **kw)


def test_build_writes_the_exact_weekly_format(tmp_path):
    fits, data = tmp_path / "fits", tmp_path / "data"
    fit_file(fits, "SE", weeks_of(2))
    fit_file(fits, "DK", weeks_of(3))
    meta, kept_back = run_build(fits, data)
    assert kept_back == []
    lines = (data / "river_weekly.csv").read_text(encoding="utf-8").split("\n")
    assert lines[0] == ("country,date,overall,overall_lo,overall_hi,economy,economy_lo,economy_hi,social,social_lo,social_hi,"
                        "immigration,immigration_lo,immigration_hi,eu,eu_lo,eu_hi")
    assert lines[1] == "DK,2026-01-05,0.5,0.46,0.6,-0.0,-0.2,0.3,,,,1.0,1.0,1.0,-2.0,-2.1,-1.9"
    assert [x[:13] for x in lines[1:6]] == ["DK,2026-01-05", "DK,2026-01-12", "DK,2026-01-19", "SE,2026-01-05", "SE,2026-01-12"]
    assert lines[6] == "" and len(lines) == 7                      # ends with one newline
    written = json.loads((data / "river_meta.json").read_text(encoding="utf-8"))
    assert written == meta and written["fitted_on"] == "2026-12-06"
    assert written["countries"]["DK"] == dict(
        status="ok", fitted_on="2026-12-06", weeks=3, first="2026-01-05", last="2026-01-19", tracks=2, tracks_above_rhat=1,
        latest_poll="2026-12-01", last_error=None, consecutive_failures=0)
    assert not (data / "river_waves.csv").exists()                 # no survey extract here: the file is left alone


def test_committed_weekly_file_has_the_format_the_build_writes():
    text = (ROOT / "data" / "river_weekly.csv").read_text(encoding="utf-8")
    assert text.split("\n", 1)[0] == build.header()
    rows = build.previous_lines(ROOT / "data" / "river_weekly.csv")
    assert list(rows) == sorted(rows) and set(rows) <= set(conf.countries())
    for cc, mine in rows.items():
        dates = [row.split(",")[1] for row in mine]
        assert dates == sorted(set(dates)), cc


BAD = {
    "missing": None,
    "empty": lambda d: d.update(weeks=[]),
    "not json": "{",
    "another country": lambda d: d.update(country="NO"),
    "no tracks": lambda d: d.update(tracks={}),
    "not finite": lambda d: d["weeks"][3].update(overall=[float("nan"), 0.1, 0.2]),
    "infinite": lambda d: d["weeks"][3].update(eu=[0.1, float("-inf"), 0.2]),
    "off the scale": lambda d: d["weeks"][3].update(overall=[5.5, 5.4, 5.6]),
    "band out of order": lambda d: d["weeks"][3].update(overall=[0.5, 0.6, 0.7]),
    "week with nothing": lambda d: d["weeks"][3].update({k: None for k in DIMENSIONS}),
    "weeks out of order": lambda d: d["weeks"].reverse(),
    "too few weeks": lambda d: d.update(weeks=d["weeks"][:int(40 * S["fail_build_if_weeks_below_previous_pct"] / 100) - 1]),
}


@pytest.mark.parametrize("case", sorted(BAD))
def test_build_fails_closed(tmp_path, case):
    fits, data = tmp_path / "fits", tmp_path / "data"
    fit_file(fits, "DK", weeks_of(40))
    fit_file(fits, "SE", weeks_of(40))
    run_build(fits, data)
    before = (data / "river_weekly.csv").read_text(encoding="utf-8")

    fit_file(fits, "DK", weeks_of(41, shift=0.2))                  # Denmark refits; Sweden's file is bad
    path, bad = fits / "SE.json", BAD[case]
    if bad is None:
        path.unlink()
    elif isinstance(bad, str):
        path.write_text(bad, encoding="utf-8")
    else:
        doc = json.loads(path.read_text(encoding="utf-8"))
        bad(doc)
        path.write_text(json.dumps(doc), encoding="utf-8")         # json writes NaN and Infinity as such
    assert build.main([str(fits), "--data", str(data), "--countries", "DK", "SE", "--date", "2026-12-13"]) == 1

    after = (data / "river_weekly.csv").read_text(encoding="utf-8")
    assert [x for x in after.split("\n") if x.startswith("SE,")] == [x for x in before.split("\n") if x.startswith("SE,")]
    assert sum(x.startswith("DK,") for x in after.split("\n")) == 41          # the good country still goes out
    meta = json.loads((data / "river_meta.json").read_text(encoding="utf-8"))["countries"]
    assert meta["DK"]["status"] == "ok" and meta["DK"]["weeks"] == 41
    se = meta["SE"]
    assert se["status"] == "stale" and se["last_error"] and se["consecutive_failures"] == 1
    assert (se["weeks"], se["fitted_on"], se["last"]) == (40, "2026-12-06", weeks_of(40)[-1]["date"])


def test_a_slightly_shorter_fit_is_accepted_and_recovery_clears_the_flag(tmp_path):
    fits, data = tmp_path / "fits", tmp_path / "data"
    fit_file(fits, "DK", weeks_of(40))
    run_build(fits, data, only=["DK"])
    (fits / "DK.json").unlink()
    _, kept_back = run_build(fits, data, only=["DK"])
    assert kept_back == ["DK"]
    fit_file(fits, "DK", weeks_of(int(40 * S["fail_build_if_weeks_below_previous_pct"] / 100) + 1))
    meta, kept_back = run_build(fits, data, only=["DK"])
    assert kept_back == [] and meta["countries"]["DK"]["status"] == "ok" and meta["countries"]["DK"]["consecutive_failures"] == 0


def test_a_country_never_published_is_failed_not_stale(tmp_path):
    meta, kept_back = run_build(tmp_path / "fits", tmp_path / "data", only=["DK"])
    assert kept_back == ["DK"] and meta["countries"]["DK"]["status"] == "failed" and meta["countries"]["DK"]["weeks"] == 0
    assert (tmp_path / "data" / "river_weekly.csv").read_text(encoding="utf-8") == build.header() + "\n"


def test_countries_outside_the_run_stay_as_they_are(tmp_path):
    fits, data = tmp_path / "fits", tmp_path / "data"
    fit_file(fits, "DK", weeks_of(5))
    fit_file(fits, "SE", weeks_of(5))
    first, _ = run_build(fits, data)
    (fits / "SE.json").unlink()
    fit_file(fits, "DK", weeks_of(6))
    second, kept_back = run_build(fits, data, only=["DK"])
    assert kept_back == [] and second["countries"]["SE"] == first["countries"]["SE"] and second["countries"]["DK"]["weeks"] == 6


def test_dry_run_writes_nothing(tmp_path):
    fits, data = tmp_path / "fits", tmp_path / "data"
    fit_file(fits, "DK", weeks_of(5))
    assert build.main([str(fits), "--data", str(data), "--countries", "DK", "--dry-run"]) == 0
    assert not data.exists()
    assert build.main([str(fits), "--data", str(data), "--countries", "SE", "--dry-run"]) == 1


def test_committed_meta_describes_the_committed_rows():
    meta = json.loads((ROOT / "data" / "river_meta.json").read_text(encoding="utf-8"))
    rows = build.previous_lines(ROOT / "data" / "river_weekly.csv")
    assert set(meta["countries"]) == set(rows)
    for cc, entry in meta["countries"].items():
        assert entry["status"] in ("ok", "stale") and {k: entry[k] for k in ("weeks", "first", "last")} == build.span(rows[cc]), cc


# --------------------------------------------------------------------------- configuration
def river_problems(doc) -> list[str]:
    schema = json.loads((ROOT / "schemas" / "river.schema.json").read_text(encoding="utf-8"))
    spec = importlib.util.spec_from_file_location("validate_config", ROOT / "tools" / "validate_config.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return [e.message for e in Draft202012Validator(schema).iter_errors(tool.iso(doc))]


def raw_river() -> dict:
    return yaml.safe_load((ROOT / "config" / "river.yaml").read_text(encoding="utf-8"))


def test_river_yaml_passes_its_schema():
    assert river_problems(raw_river()) == []


@pytest.mark.parametrize("damage", [
    lambda d: d["history"]["DK"]["cycles"][0].pop("revision"),             # a cycle without its pinned revision
    lambda d: d["ches"].update(sha256="abc"),
    lambda d: d["live"]["DK"].pop("parties"),
    lambda d: d["population_millions"].update({False: 5.6}),               # an unquoted NO
    lambda d: d.update(extra=1),
])
def test_a_damaged_river_yaml_fails_its_schema(damage):
    doc = raw_river()
    damage(doc)
    assert river_problems(doc)


def test_river_countries_are_the_fifteen_with_history_and_a_live_contest():
    assert conf.countries() == ["AT", "DE", "DK", "ES", "FI", "FR", "GR", "HU", "IE", "IT", "NL", "PL", "PT", "SE", "UK"]
    contests = {k["contest_id"] for k in config.contests()}
    assert all(conf.river()["live"][cc]["contest"] in contests for cc in conf.countries())


def test_workflow_fits_every_river_country_and_one_on_a_pull_request():
    text = (ROOT / ".github" / "workflows" / "river.yml").read_text(encoding="utf-8")
    flow = yaml.safe_load(text)
    matrix = flow["jobs"]["fit"]["strategy"]["matrix"]["country"]
    lists = [json.loads(part.split("'")[0]) for part in matrix.split("'[")[1:] for part in ["[" + part]]
    assert lists == [["DK"], conf.countries()]
    assert flow["permissions"] == {"contents": "read"}
    assert [name for name, job in flow["jobs"].items() if job.get("permissions", {}).get("contents") == "write"] == ["commit"]
    assert "requirements-river.txt" in text and "cmdstanpy" not in (ROOT / "requirements.txt").read_text(encoding="utf-8")


def test_live_party_ids_map_to_tracks(tmp_path):
    assert fit.live_names("DK")["dk-venstre"] == "V"
    names = fit.live_names("FR")                                   # candidates, through their nominating party
    assert names and set(names.values()) <= set(conf.river()["score_names"]["FR"])
    assert all(k.startswith("fr-") for k in names)


def test_polls_join_history_and_live_and_pool_small_houses(tmp_path):
    (tmp_path / "history").mkdir()
    few = S["min_polls_per_house"] - 1
    rows = [dict(country="DK", cycle=2022, poll=f"h{i}", date=f"2022-01-{i + 1:02d}", pollster="Gallup (for TV)", sample="",
                 party="V", value=20.0, revision=1) for i in range(S["min_polls_per_house"])]
    rows += [dict(country="DK", cycle=2022, poll=f"s{i}", date=f"2022-02-{i + 1:02d}", pollster="Tiny House", sample=100,
                  party="V", value=22.0, revision=1) for i in range(few)]
    pd.DataFrame(rows).to_csv(tmp_path / "history" / "polls_DK.csv.gz", index=False)
    live = dict(poll_id="live1", contest_id="dk-parl-next", round=1, pollster="Gallup", fieldwork_end="2026-12-01",
                sample_size=9000, value=18.0)
    pd.DataFrame([dict(live, party_id="dk-venstre"), dict(live, party_id="dk-not-a-track"),
                  dict(live, party_id="dk-venstre", contest_id="dk-sub-other", poll_id="live2")]
                 ).to_csv(tmp_path / "polls_DK.csv", index=False)
    got = fit.polls("DK", tmp_path, S)
    assert len(got) == S["min_polls_per_house"] + few + 1
    assert set(got["pollster"]) == {"gallup", fit.OTHER}                       # the note in brackets is dropped
    assert got.loc[got["pollster"] == fit.OTHER, "sample"].unique().tolist() == [S["sample_min"]]
    latest = got.sort_values("date").iloc[-1]
    assert (latest["party"], latest["value"], latest["sample"]) == ("V", 18.0, S["sample_max"])
    assert got.loc[got["poll"] == "h0", "sample"].item() == S["sample_default"]


# --------------------------------------------------------------------------- past-cycle parser
def cached(revision: int) -> str:
    with gzip.open(FIXTURES / f"{revision}.html.gz", "rt", encoding="utf-8") as fh:
        return fh.read()


def cycle(cc: str, key: int) -> dict:
    return next(c for c in conf.river()["history"][cc]["cycles"] if c["key"] == key)


def parsed(cc: str, key: int) -> pd.DataFrame:
    c = cycle(cc, key)
    return pd.DataFrame(history.read(cc, c, cached(c["revision"])))


def test_history_reads_a_share_table():
    got = parsed("DK", 2015)
    assert got["poll"].nunique() == 390 and len(got) == 3120
    assert set(got["party"]) == {"DF", "EL", "KF", "LA", "RV", "SD", "SF", "V"}
    assert (got["date"].min(), got["date"].max()) == ("2011-10-06", "2015-06-17")
    first = got[got["poll"] == "DK2015-0-1"].set_index("party")
    assert first["pollster"].unique().tolist() == ["Gallup"] and first.loc["V", "value"] == 20.6 and first.loc["SD", "value"] == 25.9
    assert set(got["revision"]) == {1226393672} and list(got.columns) == history.COLUMNS


def test_history_reads_dutch_seats_as_shares_of_the_chamber():
    got = parsed("NL", 2017)
    assert got["poll"].nunique() == 394
    assert set(got["party"]) == {"50PLUS", "CDA", "CU", "D66", "GL", "PVV", "PvdA", "PvdD", "SGP", "SP", "VVD"}
    first = got[got["poll"] == "NL2017-0-1"].set_index("party")
    assert first["pollster"].unique().tolist() == ["TNS NIPO"]
    assert first.loc["VVD", "value"] == 18.0 and first.loc["PvdA", "value"] == 7.33           # 27 and 11 of 150 seats
    assert got.groupby("poll")["value"].sum().between(50, 101).all()


def test_history_reads_french_candidates_as_their_parties():
    got = parsed("FR", 2002)
    assert got["poll"].nunique() == 159
    assert set(got["party"]) == {"EELV", "LR", "MODEM", "MPF", "PCF", "PS", "RN"}
    first = got[got["poll"] == "FR2002-0-1"].set_index("party")
    assert first["pollster"].unique().tolist() == ["BVA"] and first["sample"].unique().tolist() == [631]
    assert first.loc["LR", "value"] == 19.0 and first.loc["PS", "value"] == 18.0 and first.loc["RN", "value"] == 14.0


def test_history_rows_match_the_committed_file():
    committed = pd.read_csv(conf.history_path("DK"), keep_default_na=False, dtype=str)
    committed = committed[committed["cycle"] == "2015"].reset_index(drop=True)
    got = parsed("DK", 2015).astype(str)
    pd.testing.assert_frame_equal(got, committed)


def test_history_file_is_the_same_bytes_every_time(tmp_path):
    rows = parsed("DK", 2015).to_dict("records")
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        history.write(tmp_path / name / "polls_DK.csv.gz", rows)
    a, b = (tmp_path / "a" / "polls_DK.csv.gz").read_bytes(), (tmp_path / "b" / "polls_DK.csv.gz").read_bytes()
    assert a == b and a[4:8] == b"\x00\x00\x00\x00"                 # no timestamp in the gzip header
    back = pd.read_csv(tmp_path / "a" / "polls_DK.csv.gz")
    assert list(back.columns) == history.COLUMNS and len(back) == len(rows)


def test_history_reads_the_cache_before_the_network(monkeypatch):
    monkeypatch.setattr(history.wikipedia, "fetch_html", lambda *a, **k: pytest.fail("fetched a cached revision"))
    assert history.fetch(1226393672, FIXTURES) == cached(1226393672)


def test_history_fails_closed_when_an_article_cannot_be_fetched(tmp_path, monkeypatch):
    def refuse(*a, **k):
        raise base.AdapterError("HTTP 503")

    monkeypatch.setattr(history.wikipedia, "fetch_html", refuse)
    monkeypatch.setattr(history.time, "sleep", lambda s: None)
    out = tmp_path / "history"
    assert history.main(["--country", "DK", "--out", str(out)]) == 1
    assert list(out.iterdir()) == []


def test_loose_dates():
    state = dict(year=2011, month=None)
    assert history.loose_date("October 7, 2011", state) == dt.date(2011, 10, 7)
    assert history.loose_date("2009-12-03", state) == dt.date(2009, 12, 3)
    assert history.loose_date("December 2009", state) == dt.date(2009, 12, 15)
    state = dict(year=2012, month=None)
    assert history.loose_date("Feb 3", state) == dt.date(2012, 2, 3)
    assert history.loose_date("Dec 12–17", state) == dt.date(2011, 12, 17)      # newest first: the year steps back
    assert history.loose_date("soon", state) is None


# --------------------------------------------------------------------------- survey extract
def load_tool():
    spec = importlib.util.spec_from_file_location("fetch_ches_trend", ROOT / "tools" / "fetch_ches_trend.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


RAW = (b"country,year,party_id,party,vote,electionyear,lrgen,lrecon,galtan,immigrate_policy,eu_position,extra\n"
       b"2,2024,201,SD,27.5,2022,3.71449,4.0,5.25,6.1,5.5,x\n"
       b"99,2024,9901,XX,10.0,2022,5.0,5.0,5.0,5.0,5.0,x\n")


class Reply:
    content = RAW


def test_extract_keeps_our_countries_and_columns_to_three_decimals():
    tool, ches = load_tool(), conf.river()["ches"]
    assert tool.extract(RAW, ches) == (",".join(ches["columns"]) + "\n" + "2024,2,201,SD,27.5,2022,3.714,4.0,5.25,6.1,5.5\n")


def test_fetch_checks_the_hash_and_fails_closed(tmp_path, monkeypatch):
    tool = load_tool()
    monkeypatch.setattr(tool.base, "get", lambda *a, **k: Reply())
    out = tmp_path / "ches_trend.csv"
    assert tool.main(["--out", str(out), "--cache", str(tmp_path / "cache")]) == 1          # not the pinned file
    assert not out.exists() and not (tmp_path / "cache").exists()

    real = conf.river()
    ches = dict(real["ches"], sha256=hashlib.sha256(RAW).hexdigest())
    monkeypatch.setattr(tool.conf, "river", lambda: dict(real, ches=ches))
    assert tool.main(["--out", str(out), "--cache", str(tmp_path / "cache")]) == 0
    assert out.read_text(encoding="utf-8").count("\n") == 2
    monkeypatch.setattr(tool.base, "get", lambda *a, **k: pytest.fail("downloaded although the file is cached"))
    assert tool.main(["--out", str(out), "--cache", str(tmp_path / "cache")]) == 0


def test_fetch_fails_closed_when_the_download_fails(tmp_path, monkeypatch):
    tool = load_tool()

    def refuse(*a, **k):
        raise base.AdapterError("HTTP 404")

    monkeypatch.setattr(tool.base, "get", refuse)
    out = tmp_path / "ches_trend.csv"
    assert tool.main(["--out", str(out)]) == 1 and not out.exists()


@pytest.mark.skipif(not conf.TREND.exists(), reason="config/ches_trend.csv is fetched at run time, not committed")
def test_real_extract_scores_every_fitted_dimension():
    trend = pd.read_csv(conf.TREND)
    assert list(trend.columns) == conf.river()["ches"]["columns"]
    for cc in conf.countries():
        assert any(centre.track_scores(trend, "overall", cc).values()), cc
