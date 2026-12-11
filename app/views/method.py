"""Method tab: the averaging and inclusion rules, current pollster weights, the full judgement register
and the election calendar it rests on. How the river of opinion is made (`river_blocks`) is written
here and shown on the Appendix."""
from __future__ import annotations

from html import escape
from pathlib import Path

from app import components, data, logic
from app.blocks import Html, Math, to_html, to_streamlit
from pipeline import config


def rules_html() -> str:
    s = config.settings()
    a, t, p, v = s["average"], s["thin_polling"], s["parties"], s["validation"]
    items = [
        f"The headline is a weighted mean of polls whose fieldwork ended in the last {a['window_days']} days. "
        "A poll's date is the last day of its fieldwork.",
        "Each pollster's weight is one over its volatility squared, capped at "
        f"{a['weight_cap_multiple_of_median']:g} times the median, and split equally across its polls in the window.",
        "Volatility is the spread of a pollster's figures around the other pollsters' consensus over the last "
        f"{a['lookback_days']} days, with its own steady lean removed. A pollster with fewer than "
        f"{a['min_polls_for_own_volatility']} polls takes the median volatility.",
        f"With fewer than {a['min_pollsters_in_window']} pollsters in the window it widens to "
        f"{a['widened_window_days']} days and is flagged. Sub-national contests use the unweighted mean of each "
        f"pollster's latest poll in {t['window_days']} days, flagged.",
        "Polls count from the day after the previous election to the same body. Party-commissioned polls are "
        "shown in the table and left out of the average.",
        f"A party has its own line at an average of {p['own_line_min_average_pct']:g}% or more; the rest are summed "
        "into Others. Shares are not rescaled to 100.",
        f"A poll is left out when its shares sum outside {v['share_sum_min_pct']:g}–{v['share_sum_max_pct']:g}%, "
        "its dates are out of order or in the future, or it duplicates another poll. A swing above "
        f"{v['swing_flag_points']:g} points from a pollster's previous poll is flagged, not removed.",
    ]
    return ('<div class="rg"><h2>How the numbers are made</h2><ul>' + "".join(f"<li>{escape(i)}</li>" for i in items)
            + '</ul><p class="rg-muted">The exact rule and its edge cases are in docs/AVERAGING.md.</p></div>')


def weights_html(data_dir: Path = data.DATA) -> str:
    w = data.weights(data_dir)
    if w.empty:
        return ""
    names = {k["contest_id"]: f'{config.country(k["country"])["name"]} · {k["body"]}' for k in config.contests()}
    out = ['<div class="rg"><h2>Pollster weights today</h2>'
           '<p class="rg-muted">Contests whose headline is volatility-weighted. Weight shares sum to 100% per contest.</p>']
    for cid, g in w.groupby("contest_id", sort=False):
        g = g.sort_values("weight_share", ascending=False)
        rows = "".join(
            f"<tr><td>{escape(r.pollster)}</td><td class='rg-num'>{r.volatility:.2f}</td>"
            f"<td>{'Own' if r.volatility_source == 'own' else 'Median (too few polls)'}</td>"
            f"<td class='rg-num'>{r.n_polls_lookback}</td><td class='rg-num'>{r.n_polls_in_window}</td>"
            f"<td class='rg-num'>{100 * r.weight_share:.1f}%</td></tr>" for r in g.itertuples())
        out.append(f'<details class="rg-entry"><summary><span class="rg-q">{escape(names.get(cid, cid))}</span>'
                   f'<span class="rg-short">{len(g)} pollsters in the window on {escape(str(g["date"].iloc[0])[:10])}</span></summary>'
                   '<div class="rg-body"><div class="rg-scroll"><table class="rg-table rg-small"><thead><tr><th>Pollster</th>'
                   '<th class="rg-num">Volatility (points)</th><th>Estimate</th><th class="rg-num">Polls in 12 months</th>'
                   '<th class="rg-num">Polls in window</th><th class="rg-num">Weight share</th></tr></thead>'
                   f"<tbody>{rows}</tbody></table></div></div></details>")
    return "".join(out) + "</div>"


RIVER_WALK = r"""\begin{aligned}
y_i &\sim \mathcal{N}\!\left(\theta_{t[i]} + \delta_{h[i]},\; \sqrt{s_i^2 + \tau_{\text{extra}}^2}\right) && \text{observation}\\
s_i &= 100\sqrt{\frac{p_i(1-p_i)}{n_i}}, \qquad p_i = \frac{y_i}{100} \in [0.01,\,0.99], \quad n_i \in [300,\,5000] && \text{sampling error}\\[6pt]
\theta_1 &\sim \mathcal{N}(y_1,\,10), \qquad \theta_t \sim \mathcal{N}(\theta_{t-1},\,\sigma), \quad t = 2,\dots,T && \text{weekly random walk}\\[6pt]
\delta_h &= \tau_{\text{house}}\,(z_h - \bar z), \qquad z_h \sim \mathcal{N}(0,1) && \text{house effects, summing to zero}\\[6pt]
\sigma &\sim \mathcal{N}^{+}(0,\,0.5), \qquad \tau_{\text{house}} \sim \mathcal{N}^{+}(0,\,1.5), \qquad \tau_{\text{extra}} \sim \mathcal{N}^{+}(0,\,1.5) && \text{priors}
\end{aligned}"""
RIVER_STEPS = r"""\theta_t = \theta_1 + \sigma \sum_{k < t} \varepsilon_k, \qquad \varepsilon_k \sim \mathcal{N}(0,1)"""
RIVER_CENTRE = r"""C_{c,t}^{(d)} \;=\; \frac{\sum_{p} \max\!\big(\theta_{p,t}^{(d)},\,0\big)\,\big(x_{p,k}(t) - 5\big)}{\sum_{p} \max\!\big(\theta_{p,t}^{(d)},\,0\big)}"""
RIVER_BAND = r"""\begin{aligned}
v_c(t) &= \begin{cases}\operatorname{median}_d\, C_{c,t}^{(d)} & \text{if country } c \text{ has a weekly line at } t\\[2pt] \text{straight line between survey-wave values} & \text{otherwise}\end{cases}\\[8pt]
Q_q(t) &= \text{population-weighted } q\text{-quantile of } \{v_c(t)\}, \qquad q \in \{10, 25, 50, 75, 90\}\\[8pt]
R_q(t) &= \tfrac14\big(Q_q(t-1) + 2\,Q_q(t) + Q_q(t+1)\big)
\end{aligned}"""


def _text(html: str) -> Html:
    return Html(f'<div class="rg">{html}</div>')


def river_blocks() -> list:
    """How the Overview's river of opinion is made: plain words, then the equations."""
    r = logic.river_settings()
    return [
        _text('<h2 id="river" class="rg-first">How the river of opinion is made</h2>'
              "<p>The Overview shows where party support leans in each country and across Europe, on a scale from "
              "−5 to +5 with 0 at the centre. Each party has a position from an expert survey; a country's position "
              "is the average of its parties' positions, each counted by its share of support. The river is the "
              "spread of those country positions, counted by population. Nothing is added up into sides: the chart "
              "shows one position per country and the range between countries.</p>"
              "<p>The approach is the standard poll-pooling model from the election-forecasting literature, in its "
              "simplest form. The published state of the art goes further; the gaps are listed at the end.</p>"
              "<h3>1. Weekly support for each party (Stan)</h3>"
              "<p>One model is fitted per party per country, independently. For poll reading <i>i</i> of that party, "
              "taken in week <i>t[i]</i> by pollster <i>h[i]</i>, with reported share <i>y<sub>i</sub></i> in "
              "percentage points and sample size <i>n<sub>i</sub></i>:</p>"),
        Math(RIVER_WALK),
        _text('<p class="rg-muted">Where a poll table gives no sample size, <i>n<sub>i</sub></i> = 1000. σ is the weekly '
              "drift, τ<sub>house</sub> the spread of pollster leans and τ<sub>extra</sub> the noise beyond sampling "
              "error.</p>"
              "<p><b>Small or thin parties</b> (median share under 4, or fewer than one reading every two weeks) use "
              "the same walk written as scaled steps. The model is identical; it only samples better:</p>"),
        Math(RIVER_STEPS),
        _text("<ul><li><b>Sampling:</b> 4 chains, 800 warm-up and 300 kept draws each. A track with R-hat above 1.08 "
              "or more than 20 divergences is refitted once with the other form and a longer warm-up, and the better "
              "run is kept. Two French tracks (PS and LR) are still above 1.08.</li>"
              "<li><b>Inclusion:</b> a party needs at least 40 readings and a survey score.</li></ul>"
              "<h3>2. From party tracks to a country line</h3>"
              "<p>For country <i>c</i>, week <i>t</i>, posterior draw <i>d</i> and issue view <i>k</i>:</p>"),
        Math(RIVER_CENTRE),
        _text("<ul><li><i>x<sub>p,k</sub>(t)</i> is the party's Chapel Hill score on a 0 to 10 scale, linear between "
              "survey waves (dated mid-year) and flat outside them.</li>"
              "<li>Overall uses the general left-right score, economy the economic left-right score, social values "
              "the GAL-TAN score and immigration the immigration-policy score. EU integration uses "
              "(4 − EU position) × 5/3 in place of (<i>x</i> − 5).</li>"
              "<li>A party counts only from four years before its first scored wave.</li>"
              "<li>The line is the median of <i>C</i> over draws; its 10th to 90th percentile is kept beside it. "
              "A country's position today is the last weekly value of that line.</li>"
              "<li>A week is dropped if scored parties make up under 80% of tracked support, or if the parties "
              "present add up to under 85% of their two-year norm.</li></ul>"
              "<h3>3. From country lines to the river</h3><p>On a quarterly grid from mid-1999:</p>"),
        Math(RIVER_BAND),
        _text('<p class="rg-muted">For the quantile, each country sits at the midpoint of its population mass and values '
              "are linear between countries.</p>"
              f"<p>A quarter needs at least {r['min_countries']} countries. Inside a country's weekly line, a gap of "
              f"more than {r['max_gap_years']:g} years gives no value. The river uses only each country's median, so it "
              "shows the spread between countries and carries none of the model's uncertainty. Norway has no line; "
              "Belgium and the Czech Republic have survey waves only, so they count in the river and have no position "
              "today.</p>"
              "<h3>Where it falls short of the literature</h3>"
              "<ul><li>Parties are fitted separately, so shares need not sum to 100. The multiparty papers model them "
              "jointly on a log-ratio scale.</li>"
              "<li>Election results are not used as anchors, so house effects are relative to the average pollster "
              "and an industry-wide miss goes uncorrected.</li>"
              "<li>The walk is on the raw percentage scale with normal errors; negative support is clipped to zero "
              "afterwards.</li>"
              "<li>Party positions between survey waves are interpolated, not estimated.</li></ul>"
              "<h3>References</h3>"
              '<p class="rg-muted">Cited from memory and not yet checked against the journals; verify before quoting.</p>'
              "<ul><li>Jackman (2005), “Pooling the polls over an election campaign”, <i>Australian Journal of "
              "Political Science</i> 40(4). The random walk with house effects.</li>"
              "<li>Linzer (2013), “Dynamic Bayesian forecasting of presidential elections in the states”, <i>Journal "
              "of the American Statistical Association</i> 108(501).</li>"
              "<li>Walther (2015), “Picking the winner(s): forecasting elections in multiparty systems”, <i>Electoral "
              "Studies</i> 40.</li>"
              "<li>Stoetzer, Neunhoeffer, Gschwend, Munzert and Sternberg (2019), “Forecasting elections in "
              "multiparty systems: a Bayesian approach combining polls and fundamentals”, <i>Political Analysis</i> "
              "27(2).</li>"
              "<li>Heidemanns, Gelman and Morris (2020), “An updated dynamic Bayesian forecasting model for the US "
              "presidential election”, <i>Harvard Data Science Review</i> 2(4).</li>"
              "<li>Shirani-Mehr, Rothschild, Goel and Gelman (2018), “Disentangling bias and variance in election "
              "polls”, <i>Journal of the American Statistical Association</i> 113(522). The case for the extra-noise "
              "term.</li>"
              "<li>Gross and Sigelman (1984), “Comparing party systems: a multidimensional approach”, <i>Comparative "
              "Politics</i> 16(4). The support-weighted centre of gravity.</li>"
              "<li>Rovny and others (2025), “The 2024 Chapel Hill Expert Survey on political party "
              "positioning in Europe”, <i>Electoral Studies</i> 97, doi:10.1016/j.electstud.2025.102981. The "
              "party scores.</li></ul>"
              '<p class="rg-muted">Data: party positions from the Chapel Hill Expert Survey trend file 1999–2024; polls '
              "from Wikipedia poll tables, CC BY-SA 4.0.</p>"),
    ]


def build(data_dir: Path = data.DATA) -> list:
    """The Method tab as blocks: rules, a pointer to the river's method, weights, the register and the calendar."""
    countries = config.countries()
    return [
        Html(rules_html()),
        Html('<div class="rg"><h2>River of opinion</h2><p>The Overview\'s river places each country by its parties\' '
             "expert-survey positions, each counted by its share of support, and shows the spread between countries. "
             f"The full method, with the model written out, is in the {components.tab_link('Appendix', 'Appendix')} "
             "under “River of opinion: method”.</p></div>"),
        Html(weights_html(data_dir)
             + '<div class="rg"><h2>Judgement register</h2>'
             "<p>Every classification call the dashboard makes is one entry here. Entries change only by "
             "pull request approved by the owner.</p></div>"
             + components.register_html(config.judgements(), countries)
             + '<div class="rg"><h2>Election calendar</h2>'
             "<p>Every contest in configuration, with how its date was checked.</p></div>"
             + components.calendar_html(config.contests(), countries)),
    ]


def page_html(data_dir: Path = data.DATA) -> str:
    """The Method tab as static HTML (the equations need MathJax on the page; scripts/snapshot.py adds it)."""
    return to_html(build(data_dir))


def render() -> None:
    to_streamlit(build())
