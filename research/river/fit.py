"""Fit the weekly party tracks with Stan and turn them into each country's centre of gravity.

Usage:  python -m research.river.fit <historical polls csv> <CHES trend csv> <work dir> <out json>
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
REPO = HERE.parent.parent
CHES_COUNTRY = {"DE": 3, "UK": 11}
# our track name -> the trend file's party names that carry its score, in order of succession
SCORE_NAMES = {
    "DE": {"CDU/CSU": ["CDU", "CSU"], "SPD": ["SPD"], "FDP": ["FDP"], "GRUNEN": ["Grunen"], "AfD": ["AfD"],
           "LINKE": ["PDS", "Linkspartei/PDS", "LINKE"], "BSW": ["BSW"], "FW": ["FW"], "Piraten": ["Piraten"]},
    "UK": {"CONS": ["CONS"], "LAB": ["LAB"], "LIBDEM": ["LibDem"], "SNP": ["SNP"], "PLAID": ["PLAID"], "GREEN": ["GREEN"],
           "UKIP": ["UKIP"], "BREXIT": ["BREXIT", "REF UK"], "BNP": ["BNP"]},
}
LIVE = {"DE": ("de-parl-2029", {"de-union": "CDU/CSU", "de-spd": "SPD", "de-fdp": "FDP", "de-gruene": "GRUNEN", "de-afd": "AfD",
                                 "de-linke": "LINKE", "de-bsw": "BSW", "de-fw": "FW"}),
        "UK": ("uk-parl-next", {"uk-con": "CONS", "uk-lab": "LAB", "uk-ld": "LIBDEM", "uk-snp": "SNP", "uk-pc": "PLAID",
                                 "uk-grn": "GREEN", "uk-ref": "BREXIT"})}
MIN_READINGS = 40
MIN_POLLS_PER_HOUSE = 8
DRAWS = 200
CHAINS, WARMUP, SAMPLING = 4, 800, 300
ALIASES = {"mori": "ipsos", "ipsos mori": "ipsos", "savanta comres": "savanta", "comres": "savanta", "kantar public": "kantar",
           "tns-bmrb": "kantar", "tns": "kantar", "redfield and wilton": "redfield & wilton", "bmg research": "bmg"}


def polls(history_csv: str) -> pd.DataFrame:
    h = pd.read_csv(history_csv, parse_dates=["date"])[["country", "poll", "date", "pollster", "sample", "party", "value"]]
    live = []
    for cc, (contest, names) in LIVE.items():
        p = pd.read_csv(REPO / "data" / f"polls_{cc}.csv", parse_dates=["fieldwork_end"])
        p = p[(p["contest_id"] == contest) & (p["round"] == 1) & p["party_id"].isin(names)]
        live.append(pd.DataFrame(dict(country=cc, poll=p["poll_id"], date=p["fieldwork_end"], pollster=p["pollster"],
                                      sample=p["sample_size"], party=p["party_id"].map(names), value=p["value"])))
    out = pd.concat([h] + live, ignore_index=True)
    out["sample"] = pd.to_numeric(out["sample"], errors="coerce").fillna(1000).clip(300, 5000)
    name = out["pollster"].str.lower().str.replace(r"\s+archived .*$", "", regex=True).str.replace(r"\(.*?\)", "", regex=True)
    out["pollster"] = name.str.replace(r"\s+", " ", regex=True).str.strip().replace(ALIASES)
    polls_by = out.drop_duplicates("poll").groupby(["country", "pollster"])["poll"].transform("size")
    counts = out.drop_duplicates("poll").assign(n=polls_by).set_index(["country", "pollster"])["n"].groupby(level=[0, 1]).first()
    few = out.set_index(["country", "pollster"]).index.map(counts) < MIN_POLLS_PER_HOUSE
    out.loc[few, "pollster"] = "other pollsters"           # too few polls to estimate a house effect of their own
    return out


def scores(trend_csv: str) -> dict:
    """Left-right score for each track at each survey wave, re-centred to -5..+5."""
    t = pd.read_csv(trend_csv, low_memory=False)
    out = {}
    for cc, names in SCORE_NAMES.items():
        g = t[t["country"] == CHES_COUNTRY[cc]]
        for track, members in names.items():
            rows = g[g["party"].isin(members)]
            by_year = {}
            for year, w in rows.groupby("year"):
                weight = w["vote"].fillna(0)
                by_year[int(year)] = float(np.average(w["lrgen"], weights=weight) if weight.sum() > 0 else w["lrgen"].mean()) - 5
            out[(cc, track)] = by_year
    return out


def score_at(by_year: dict, when: np.ndarray) -> np.ndarray:
    """Linear between survey waves (dated mid-year), flat before the first and after the last."""
    years = sorted(by_year)
    return np.interp(when, [y + 0.5 for y in years], [by_year[y] for y in years])


def fit_track(args) -> tuple:
    cc, party, frame, origin, work = args
    import cmdstanpy

    weeks = ((frame["date"] - origin).dt.days // 7).to_numpy()
    first = int(weeks.min())
    houses = {h: i + 1 for i, h in enumerate(sorted(frame["pollster"].unique()))}
    p = (frame["value"].clip(1, 99) / 100).to_numpy()
    data = dict(T=int(weeks.max() - first + 1), N=len(frame), H=len(houses), week=(weeks - first + 1).tolist(),
                house=frame["pollster"].map(houses).tolist(), y=frame["value"].tolist(),
                se=(100 * np.sqrt(p * (1 - p) / frame["sample"].to_numpy())).tolist())
    model = cmdstanpy.CmdStanModel(stan_file=str(HERE / "party_track.stan"))
    out_dir = Path(work) / f"{cc}-{party.replace('/', '_')}"
    out_dir.mkdir(parents=True, exist_ok=True)
    fit = model.sample(data=data, chains=CHAINS, parallel_chains=1, iter_warmup=WARMUP, iter_sampling=SAMPLING, seed=20261210,
                       output_dir=str(out_dir), show_progress=False, show_console=False, max_treedepth=11)
    theta = fit.stan_variable("theta")
    theta = theta[np.linspace(0, len(theta) - 1, DRAWS).astype(int)]
    summary = fit.summary().loc[["sigma", "tau_house", "tau_extra"], ["Mean", "R_hat"]]
    full = fit.summary()
    worst = full["R_hat"].idxmax()
    diag = dict(rhat_max=float(full["R_hat"].max()), worst=str(worst), ess_min=float(full["ESS_bulk"].min()), divergences=int(fit.method_variables()["divergent__"].sum()),
                sigma=float(summary.loc["sigma", "Mean"]), tau_house=float(summary.loc["tau_house", "Mean"]),
                tau_extra=float(summary.loc["tau_extra", "Mean"]), readings=len(frame), pollsters=len(houses), weeks=data["T"])
    return cc, party, first, theta, diag


def main(history_csv: str, trend_csv: str, work: str, out: str) -> None:
    import cmdstanpy

    cmdstanpy.CmdStanModel(stan_file=str(HERE / "party_track.stan"))          # compile once, before the workers start
    allpolls, sc = polls(history_csv), scores(trend_csv)
    jobs, origins = [], {}
    for cc, g in allpolls.groupby("country"):
        origins[cc] = g["date"].min().normalize()
        for party, frame in g.groupby("party"):
            if len(frame) >= MIN_READINGS and (cc, party) in sc and sc[(cc, party)]:
                jobs.append((cc, party, frame.sort_values("date"), origins[cc], work))
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(fit_track, jobs))
    result = dict(series={}, diagnostics={})
    for cc in origins:
        mine = [r for r in results if r[0] == cc]
        total = max(r[2] + r[3].shape[1] for r in mine)
        dates = origins[cc] + pd.to_timedelta(np.arange(total) * 7, unit="D")
        when = dates.year + (dates.dayofyear - 1) / 365.25
        num, den = np.zeros((DRAWS, total)), np.zeros((DRAWS, total))
        for _, party, first, theta, diag in mine:
            share = np.clip(theta, 0, None)
            s = score_at(sc[(cc, party)], when[first:first + share.shape[1]].to_numpy())
            num[:, first:first + share.shape[1]] += share * s
            den[:, first:first + share.shape[1]] += share
            result["diagnostics"][f"{cc} {party}"] = diag
        centre = num / den
        lo, mid, hi = np.percentile(centre, [10, 50, 90], axis=0)
        result["series"][cc] = [dict(date=d.date().isoformat(), centre=round(float(m), 3), lo=round(float(a), 3),
                                     hi=round(float(b), 3), covered=round(float(c), 1))
                                for d, m, a, b, c in zip(dates, mid, lo, hi, np.median(den, axis=0))]
    Path(out).write_text(json.dumps(result))
    for k, v in result["diagnostics"].items():
        print(k, {a: round(b, 3) if isinstance(b, float) else b for a, b in v.items()})


if __name__ == "__main__":
    main(*sys.argv[1:5])
