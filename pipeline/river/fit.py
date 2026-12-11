"""Fit one country's weekly party tracks with Stan and write its weekly centre of gravity.

Usage:  python -m pipeline.river.fit --country DK --out <dir>
Reads data/history/polls_DK.csv.gz, the live polls in data/polls_DK.csv and config/ches_trend.csv; writes
<dir>/DK.json with the weekly rows and each track's diagnostics. Exits non-zero, writing nothing, when
the country cannot be fitted. The seed is a setting, so a rerun on the same polls gives the same line.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from pipeline import config
from pipeline.river import centre, conf

MODEL = Path(__file__).parent / "party_track.stan"
OTHER = "other pollsters"


def live_names(cc: str) -> dict[str, str]:
    """Dashboard party id -> track, for the country's live contest."""
    live = conf.river()["live"][cc]
    if "parties" in live:
        return live["parties"]
    # candidates: read through each one's nominating party
    listed = yaml.safe_load((config.CONFIG / "parties" / f"{cc}.yaml").read_text(encoding="utf-8"))["parties"]
    return {x["party_id"]: live["nominating"][x["party_id_nominating"]] for x in listed
            if x.get("party_id_nominating") in live["nominating"]}


def polls(cc: str, data: Path = conf.DATA, s: dict | None = None) -> pd.DataFrame:
    """The country's readings, past cycles and live: one row per pollster, day and track."""
    s, r = s or conf.settings(), conf.river()
    h = pd.read_csv(conf.history_path(cc, data / "history"), parse_dates=["date"])
    h = h[["country", "poll", "date", "pollster", "sample", "party", "value"]]
    names, seats = live_names(cc), r["seats"].get(cc)
    p = pd.read_csv(data / f"polls_{cc}.csv", parse_dates=["fieldwork_end"])
    p = p[(p["contest_id"] == r["live"][cc]["contest"]) & (p["round"] == 1) & p["party_id"].isin(names)]
    live = pd.DataFrame(dict(country=cc, poll=p["poll_id"], date=p["fieldwork_end"], pollster=p["pollster"],
                             sample=p["sample_size"], party=p["party_id"].map(names),
                             value=p["value"] * (100 / seats if seats else 1)))
    out = pd.concat([h, live], ignore_index=True)
    out = out.dropna(subset=["value", "party", "date"])
    out["sample"] = (pd.to_numeric(out["sample"], errors="coerce").fillna(s["sample_default"])
                     .clip(s["sample_min"], s["sample_max"]))
    name = out["pollster"].str.lower().str.replace(r"\s+archived .*$", "", regex=True).str.replace(r"\(.*?\)", "", regex=True)
    out["pollster"] = name.str.replace(r"\s+", " ", regex=True).str.strip().replace(r["pollster_aliases"])
    # one reading per pollster, day and party: a poll that tests several line-ups counts once, at its mean
    out = out.groupby(["country", "date", "pollster", "party"], as_index=False).agg(
        poll=("poll", "first"), sample=("sample", "first"), value=("value", "mean"))
    counts = out.drop_duplicates("poll").groupby("pollster")["poll"].size()
    few = out["pollster"].map(counts) < s["min_polls_per_house"]
    out.loc[few, "pollster"] = OTHER           # too few polls to estimate a house effect of their own
    return out


def fit_track(args) -> tuple:
    cc, party, frame, origin, s = args
    import cmdstanpy

    weeks = ((frame["date"] - origin).dt.days // 7).to_numpy()
    first = int(weeks.min())
    houses = {h: i + 1 for i, h in enumerate(sorted(frame["pollster"].unique()))}
    p = (frame["value"].clip(1, 99) / 100).to_numpy()
    span = weeks.max() - first + 1
    data = dict(T=int(span), N=len(frame), H=len(houses), week=(weeks - first + 1).tolist(),
                house=frame["pollster"].map(houses).tolist(), y=frame["value"].tolist(),
                se=(100 * np.sqrt(p * (1 - p) / frame["sample"].to_numpy())).tolist())
    # a small or thinly polled party barely moves week to week: sample its walk as scaled steps
    noncentred = int(frame["value"].median() < s["small_share_pct"] or len(frame) / span < s["thin_readings_per_week"])
    model = cmdstanpy.CmdStanModel(stan_file=str(MODEL))

    def run(flag: int, warmup: int, delta: float):
        fit = model.sample(data=dict(data, noncentred=flag), chains=s["chains"], parallel_chains=1, iter_warmup=warmup,
                           iter_sampling=s["sampling"], seed=s["seed"], show_progress=False, show_console=False,
                           max_treedepth=s["max_treedepth"], adapt_delta=delta)
        full = fit.summary()
        return fit, dict(rhat_max=float(full["R_hat"].max()), worst=str(full["R_hat"].idxmax()), ess_min=float(full["ESS_bulk"].min()),
                         divergences=int(fit.method_variables()["divergent__"].sum()), sigma=float(full.loc["sigma", "Mean"]),
                         tau_house=float(full.loc["tau_house", "Mean"]), tau_extra=float(full.loc["tau_extra", "Mean"]),
                         noncentred=flag, readings=len(frame), pollsters=len(houses), weeks=data["T"], attempts=1)

    fit, diag = run(noncentred, s["warmup"], s["adapt_delta"])
    if diag["rhat_max"] > s["retry_rhat"] or diag["divergences"] > s["retry_divergences"]:
        # second attempt: the other form of the walk, longer warm-up, smaller steps; keep whichever mixed better
        again, diag2 = run(1 - noncentred, s["retry_warmup_multiple"] * s["warmup"], s["retry_adapt_delta"])
        if (diag2["rhat_max"], diag2["divergences"]) < (diag["rhat_max"], diag["divergences"]):
            fit, diag = again, diag2
        diag["attempts"] = 2
    theta = fit.stan_variable("theta")
    theta = theta[np.linspace(0, len(theta) - 1, s["draws_kept"]).astype(int)]
    return party, first, np.clip(theta, 0, None), diag


def fit_country(cc: str, data: Path = conf.DATA, trend_csv: Path = conf.TREND, today: dt.date | None = None) -> dict:
    """Fit every track of the country that has enough readings and a left-right score; return its result file."""
    import cmdstanpy

    s = conf.settings()
    readings = polls(cc, data, s)
    scores = centre.all_scores(pd.read_csv(trend_csv), cc)
    scored = scores["overall"]
    origin = readings["date"].min().normalize()
    jobs = [(cc, party, frame.sort_values("date"), origin, s) for party, frame in readings.groupby("party")
            if len(frame) >= s["min_readings"] and scored.get(party)]
    if not jobs:
        raise RuntimeError(f"{cc}: no track has {s['min_readings']} readings and a left-right score")
    cmdstanpy.CmdStanModel(stan_file=str(MODEL))          # compile once, before the workers start
    with ProcessPoolExecutor(max_workers=s["workers"]) as pool:
        results = list(pool.map(fit_track, jobs))
    weeks = centre.weekly(origin, [(party, first, theta) for party, first, theta, _ in results], scores, s)
    if not weeks:
        raise RuntimeError(f"{cc}: no week passed the coverage rules")
    return dict(country=cc, fitted_on=(today or dt.datetime.now(dt.timezone.utc).date()).isoformat(), seed=s["seed"],
                readings=int(len(readings)), latest_poll=readings["date"].max().date().isoformat(), weeks=weeks,
                tracks={party: {k: (None if isinstance(v, float) and not math.isfinite(v) else v) for k, v in diag.items()}
                        for party, _, _, diag in results})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--country", required=True, choices=conf.countries())
    ap.add_argument("--out", required=True, type=Path, help="folder for <country>.json")
    ap.add_argument("--date", type=dt.date.fromisoformat, help="fitted-on date to record (default: today, UTC)")
    a = ap.parse_args(argv)
    try:
        result = fit_country(a.country, today=a.date)
    except Exception as exc:          # a country that cannot be fitted leaves no file: the build keeps its last rows
        print(f"{a.country}: not fitted: {exc!r}", file=sys.stderr)
        return 1
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / f"{a.country}.json").write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
    limit = conf.settings()["retry_rhat"]
    for party, d in result["tracks"].items():
        print(a.country, party, {k: round(v, 3) if isinstance(v, float) else v for k, v in d.items()})
    print(a.country, len(result["weeks"]), "weeks", result["weeks"][0]["date"], "to", result["weeks"][-1]["date"], "|",
          len(result["tracks"]), "tracks,", sum((d["rhat_max"] or math.inf) > limit for d in result["tracks"].values()),
          "above R-hat", limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
