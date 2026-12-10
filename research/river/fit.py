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
CHES_COUNTRY = {"DE": 3, "UK": 11, "ES": 5, "FR": 6, "IT": 8, "NL": 10, "AT": 13, "PT": 12, "IE": 7, "GR": 4, "PL": 26,
                "HU": 23, "CZ": 21, "SE": 16, "FI": 14, "DK": 2}
# our track name -> the trend file's party names that carry its score, in order of succession
SCORE_NAMES = {
    "DE": {"CDU/CSU": ["CDU", "CSU"], "SPD": ["SPD"], "FDP": ["FDP"], "GRUNEN": ["Grunen"], "AfD": ["AfD"],
           "LINKE": ["PDS", "Linkspartei/PDS", "LINKE"], "BSW": ["BSW"], "FW": ["FW"], "Piraten": ["Piraten"]},
    "UK": {"CONS": ["CONS"], "LAB": ["LAB"], "LIBDEM": ["LibDem"], "SNP": ["SNP"], "PLAID": ["PLAID"], "GREEN": ["GREEN"],
           "UKIP": ["UKIP"], "BREXIT": ["BREXIT", "REF UK"], "BNP": ["BNP"]},
    "ES": {"PP": ["PP"], "PSOE": ["PSOE"], "IU": ["IU"], "Podemos": ["Podemos"], "Cs": ["Cs"], "Vox": ["Vox"],
           "UPyD": ["UPyD"], "Sumar": ["Sumar"], "ERC": ["ERC"], "CiU": ["CiU", "PdeCat", "Junts"], "PNV": ["PNV", "EAJ/PNV"]},
    "IT": {"PD": ["DS", "PD"], "FI": ["FI", "PDL"], "LN": ["LN", "Lega"], "M5S": ["M5S", "MS5"], "FdI": ["FdI", "FDI"],
           "AN": ["AN"], "UDC": ["UDC"], "IdV": ["IdV"], "SI": ["SEL", "SI", "EV"], "RC": ["RC"], "SC": ["SC"], "A": ["A"],
           "+E": ["+E"]},
    "FR": {"PS": ["PS"], "LR": ["RPR", "UMP", "LR"], "RN": ["FN", "RN"], "MODEM": ["UDF", "MODEM", "MoDem"],
           "RE": ["LREM", "RE"], "FI": ["PG", "FI"], "PCF": ["PCF"], "EELV": ["VERTS", "EELV", "LE/EELV"], "REC": ["REC"],
           "DLF": ["DLF"], "MPF": ["MPF"], "Horizons": ["Horizons"]},
    "NL": {"SP": ["SP"], "PvdD": ["PVdD", "PvdD"], "VVD": ["VVD"], "PVV": ["PVV"], "CDA": ["CDA"], "D66": ["D66"],
           "CU": ["CU"], "DENK": ["DENK"], "SGP": ["SGP"], "50PLUS": ["50PLUS"], "FvD": ["FvD"], "Volt": ["Volt"],
           "BBB": ["BBB"], "PvdA": ["PvdA"], "GL": ["GL"], "GLPvdA": ["PvdA", "GL"], "NSC": ["NSC"]},
    "AT": {"OVP": ["OVP"], "SPO": ["SPO"], "Grune": ["Grune"], "FPO": ["FPO"], "NEOS": ["NEOS"], "BZO": ["BZO"], "LIF": ["LIF"]},
    "PT": {"PS": ["PS"], "PSD": ["PSD", "PPD/PSD"], "CDU": ["CDU", "PCP"], "BE": ["BE"], "CDS-PP": ["CDS-PP", "PP"],
           "PAN": ["PAN"], "IL": ["IL"], "Chega": ["Chega"], "L": ["L"]},
    "IE": {"FG": ["FG"], "FF": ["FF"], "SF": ["SF"], "GP": ["GREENS", "GP"], "Lab": ["LP", "LAB", "Lab"], "Aon": ["Aon"],
           "SD": ["SD"], "S-PBP": ["S-PBP"]},
    "GR": {"ND": ["ND"], "PASOK": ["PASOK"], "SYRIZA": ["SYN", "SYRIZA"], "KKE": ["KKE"], "XA": ["XA"], "ANEL": ["ANEL"],
           "LAOS": ["LAOS"], "DIMAR": ["DIMAR"], "EL": ["EL"], "MR25": ["MR25"], "OP": ["OP"]},
    "PL": {"PiS": ["PiS"], "PO": ["PO"], "PSL": ["PSL"], "SLD": ["SLD", "Nowa Lewica"], "Kukiz": ["Kukiz"],
           "Polska 2050": ["Polska 2050"], "TD": ["PSL", "Polska 2050"], "Konfederacja": ["Konfederacja"], "RP": ["RP"],
           "S": ["S"], "LPR": ["LPR"], "Razem": ["Lewica Razem"], "Wiosnia": ["Wiosnia"]},
    "HU": {"Fidesz": ["Fidesz-M", "Fidesz", "Fidesz-KDNP"], "DK": ["DK"], "MKKP": ["MKKP"], "JOBBIK": ["JOBBIK"],
           "LMP": ["LMP", "LMP-MZP"], "Momentum": ["MM", "Momentum"], "MSZP": ["MSzP", "MSZP"], "MHM": ["MHM"], "Tisza": ["Tisza"]},
    "CZ": {"CSSD": ["CSSD", "SOCDEM"], "ODS": ["ODS"], "TOP09": ["TOP09"], "KSCM": ["KSCM"], "Pirates": ["Pirates"],
           "ANO2011": ["ANO2011"], "STAN": ["STAN"], "SPD": ["SPD"], "KDU-CSL": ["KDU-CSL"], "SZ": ["SZ"],
           "Prisaha": ["Přísaha"], "SPOLU": ["ODS", "KDU-CSL", "TOP09"], "PirSTAN": ["Pirates", "STAN"]},
    "SE": {"SAP": ["SAP", "S/SAP"], "M": ["M"], "MP": ["MP"], "C": ["C"], "SD": ["SD"], "V": ["V"], "KD": ["KD"],
           "L": ["FP", "L"], "FI": ["FI"]},
    "FI": {"KOK": ["KOK"], "SDP": ["SDP"], "PS": ["PS"], "KESK": ["KESK"], "VAS": ["VAS"], "VIHR": ["VIHR"],
           "SFP": ["SFP", "RKP/SFP", "SFP/RKP"], "KD": ["SKL", "KD"]},
    "DK": {"SD": ["SD", "S"], "V": ["V", "v"], "DF": ["DF"], "RV": ["RV"], "EL": ["EL"], "LA": ["LA"], "KF": ["KF", "DKF"],
           "ALT": ["A", "ALT"], "SF": ["SF"], "M": ["M"], "DD": ["DD"], "NB": ["NB"]},
}
LIVE = {"DE": ("de-parl-2029", {"de-union": "CDU/CSU", "de-spd": "SPD", "de-fdp": "FDP", "de-gruene": "GRUNEN", "de-afd": "AfD",
                                 "de-linke": "LINKE", "de-bsw": "BSW", "de-fw": "FW"}),
        "UK": ("uk-parl-next", {"uk-con": "CONS", "uk-lab": "LAB", "uk-ld": "LIBDEM", "uk-snp": "SNP", "uk-pc": "PLAID",
                                 "uk-grn": "GREEN", "uk-ref": "BREXIT"}),
        "ES": ("es-parl-2026", {"es-pp": "PP", "es-psoe": "PSOE", "es-vox": "Vox", "es-sumar": "Sumar", "es-podemos": "Podemos",
                                 "es-erc": "ERC", "es-junts": "CiU", "es-pnv": "PNV", "es-cs": "Cs"}),
        "IT": ("it-parl-2027", {"it-fdi": "FdI", "it-pd": "PD", "it-m5s": "M5S", "it-lega": "LN", "it-fi": "FI", "it-a": "A",
                                 "it-avs": "SI", "it-pluse": "+E"}),
        "FR": ("fr-pres-2027", None),          # candidates: read through each one's nominating party
        "NL": ("nl-parl-next", {f"nl-{k}": v for k, v in dict(sp="SP", pvdd="PvdD", vvd="VVD", pvv="PVV", cda="CDA", d66="D66",
                                cu="CU", denk="DENK", sgp="SGP", fvd="FvD", volt="Volt", bbb="BBB", pro="GLPvdA", nsc="NSC").items()} | {"nl-50plus": "50PLUS"}),
        "AT": ("at-parl-2029", {"at-ovp": "OVP", "at-spo": "SPO", "at-grune": "Grune", "at-fpo": "FPO", "at-neos": "NEOS"}),
        "PT": ("pt-parl-2029", {"pt-ps": "PS", "pt-ad": "PSD", "pt-cdu": "CDU", "pt-be": "BE", "pt-pan": "PAN", "pt-il": "IL",
                                 "pt-ch": "Chega", "pt-l": "L"}),
        "IE": ("ie-parl-next", {"ie-fg": "FG", "ie-ff": "FF", "ie-sf": "SF", "ie-gp": "GP", "ie-lab": "Lab", "ie-aon": "Aon",
                                 "ie-sd": "SD", "ie-pbp-s": "S-PBP"}),
        "GR": ("gr-parl-2027", {"gr-nd": "ND", "gr-pasok": "PASOK", "gr-syriza": "SYRIZA", "gr-kke": "KKE", "gr-el": "EL",
                                 "gr-m25": "MR25"}),
        "PL": ("pl-parl-2027", {"pl-pis": "PiS", "pl-ko": "PO", "pl-psl": "PSL", "pl-lewica": "SLD", "pl-lewica-razem": "SLD",
                                 "pl-razem": "Razem", "pl-polska-2050": "Polska 2050", "pl-td": "TD", "pl-polska-2050-psl": "TD",
                                 "pl-konfederacja": "Konfederacja", "pl-konfederacja-kkp": "Konfederacja"}),
        "HU": ("hu-parl-2030", {"hu-fidesz-kdnp": "Fidesz", "hu-tisza": "Tisza", "hu-mh": "MHM", "hu-dk": "DK", "hu-mkkp": "MKKP"}),
        "SE": ("se-parl-next", {f"se-{k}": v for k, v in dict(s="SAP", m="M", mp="MP", c="C", sd="SD", v="V", kd="KD", l="L").items()}),
        "FI": ("fi-parl-2027", {f"fi-{k}": k.upper() for k in ("kok", "sdp", "ps", "kesk", "vas", "vihr", "sfp", "kd")}),
        "DK": ("dk-parl-next", {"dk-social-democrats": "SD", "dk-venstre": "V", "dk-danish-peoples-party": "DF",
                                 "dk-danish-social-liberal-party": "RV", "dk-red-green-alliance": "EL", "dk-liberal-alliance": "LA",
                                 "dk-conservative-peoples-party": "KF", "dk-the-alternative": "ALT", "dk-green-left": "SF",
                                 "dk-moderates": "M", "dk-denmark-democrats": "DD"})}
SEATS = {"NL": 150}
FR_PARTY = {"fr-lfi": "FI", "fr-pcf": "PCF", "fr-le": "EELV", "fr-ens": "RE", "fr-hor": "Horizons", "fr-lr": "LR",
            "fr-dlf": "DLF", "fr-rn": "RN", "fr-rec": "REC", "fr-ps": "PS"}
MIN_READINGS = 40
SMALL_SHARE, THIN_PER_WEEK = 4.0, 0.5
RETRY_RHAT, RETRY_DIVERGENCES = 1.08, 20
MIN_POLLS_PER_HOUSE = 8
DRAWS = 200
CHAINS, WARMUP, SAMPLING = 4, 800, 300
ALIASES = {"mori": "ipsos", "ipsos mori": "ipsos", "savanta comres": "savanta", "comres": "savanta", "kantar public": "kantar",
           "tns-bmrb": "kantar", "tns": "kantar", "redfield and wilton": "redfield & wilton", "bmg research": "bmg"}


def polls(history_csv: str) -> pd.DataFrame:
    h = pd.read_csv(history_csv, parse_dates=["date"])[["country", "poll", "date", "pollster", "sample", "party", "value"]]
    live = []
    for cc, (contest, names) in LIVE.items():
        if names is None:
            import yaml
            listed = yaml.safe_load((REPO / "config" / "parties" / f"{cc}.yaml").read_text())["parties"]
            names = {x["party_id"]: FR_PARTY[x["party_id_nominating"]] for x in listed
                     if x.get("party_id_nominating") in FR_PARTY}
        p = pd.read_csv(REPO / "data" / f"polls_{cc}.csv", parse_dates=["fieldwork_end"])
        p = p[(p["contest_id"] == contest) & (p["round"] == 1) & p["party_id"].isin(names)]
        live.append(pd.DataFrame(dict(country=cc, poll=p["poll_id"], date=p["fieldwork_end"], pollster=p["pollster"],
                                      sample=p["sample_size"], party=p["party_id"].map(names),
                                      value=p["value"] * (100 / SEATS[cc] if cc in SEATS else 1))))
    out = pd.concat([h] + live, ignore_index=True)
    out = out.dropna(subset=["value", "party", "date"])
    out["sample"] = pd.to_numeric(out["sample"], errors="coerce").fillna(1000).clip(300, 5000)
    name = out["pollster"].str.lower().str.replace(r"\s+archived .*$", "", regex=True).str.replace(r"\(.*?\)", "", regex=True)
    out["pollster"] = name.str.replace(r"\s+", " ", regex=True).str.strip().replace(ALIASES)
    # one reading per pollster, day and party: a poll that tests several line-ups counts once, at its mean
    out = out.groupby(["country", "date", "pollster", "party"], as_index=False).agg(poll=("poll", "first"), sample=("sample", "first"),
                                                                               value=("value", "mean"))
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
                se=(100 * np.sqrt(p * (1 - p) / frame["sample"].to_numpy())).tolist(),
                # a small or thinly polled party barely moves week to week: sample its walk as scaled steps
                noncentred=int(frame["value"].median() < SMALL_SHARE or len(frame) / (weeks.max() - first + 1) < THIN_PER_WEEK))
    model = cmdstanpy.CmdStanModel(stan_file=str(HERE / "party_track.stan"))
    out_dir = Path(work) / f"{cc}-{party.replace('/', '_')}"
    out_dir.mkdir(parents=True, exist_ok=True)

    def run(flag: int, warmup: int, delta: float):
        fit = model.sample(data=dict(data, noncentred=flag), chains=CHAINS, parallel_chains=1, iter_warmup=warmup,
                           iter_sampling=SAMPLING, seed=20261210, output_dir=str(out_dir), show_progress=False,
                           show_console=False, max_treedepth=11, adapt_delta=delta)
        full = fit.summary()
        return fit, dict(rhat_max=float(full["R_hat"].max()), worst=str(full["R_hat"].idxmax()), ess_min=float(full["ESS_bulk"].min()),
                         divergences=int(fit.method_variables()["divergent__"].sum()), sigma=float(full.loc["sigma", "Mean"]),
                         tau_house=float(full.loc["tau_house", "Mean"]), tau_extra=float(full.loc["tau_extra", "Mean"]),
                         noncentred=flag, readings=len(frame), pollsters=len(houses), weeks=data["T"], attempts=1)

    fit, diag = run(data["noncentred"], WARMUP, 0.8)
    if diag["rhat_max"] > RETRY_RHAT or diag["divergences"] > RETRY_DIVERGENCES:
        # second attempt: the other form of the walk, longer warm-up, smaller steps; keep whichever mixed better
        again, diag2 = run(1 - data["noncentred"], 2 * WARMUP, 0.95)
        if (diag2["rhat_max"], diag2["divergences"]) < (diag["rhat_max"], diag["divergences"]):
            fit, diag = again, diag2
        diag["attempts"] = 2
    (out_dir / "best.txt").write_text("\n".join(Path(f).name for f in fit.runset.csv_files))          # which run to read back
    theta = fit.stan_variable("theta")
    theta = theta[np.linspace(0, len(theta) - 1, DRAWS).astype(int)]
    return cc, party, first, theta, diag


def main(history_csv: str, trend_csv: str, work: str, out: str, only: str = "") -> None:
    """`only` is an optional comma-separated list of countries or tracks to fit, leaving the others' fits as they are."""
    import cmdstanpy

    cmdstanpy.CmdStanModel(stan_file=str(HERE / "party_track.stan"))          # compile once, before the workers start
    allpolls, sc = polls(history_csv), scores(trend_csv)
    if only:          # "NL,AT" for whole countries, "FR/PS" for a single track
        keep = only.split(",")
        allpolls = allpolls[allpolls["country"].isin(keep) | (allpolls["country"] + "/" + allpolls["party"]).isin(keep)]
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
        if not mine:
            continue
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
    main(*sys.argv[1:6])
