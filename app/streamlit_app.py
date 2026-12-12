"""European election polling dashboard. Run with: streamlit run app/streamlit_app.py

One navigation row: the title, a country picker listing all 18 countries, and Overview, Polls and
Method. The picker chooses the country for every page: the Overview marks it in the river and the
calendar, Polls shows its polling. The Appendix is linked from the foot of the page. The view is in
the address (`tab`, and `country` on the Overview), and only the open page's code runs.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from app import components  # noqa: E402
from app.views import appendix, country, method, overview  # noqa: E402
from pipeline import config  # noqa: E402

TAB, FOCUS = "tab", "country"            # the two query parameters
PAGE, COUNTRY = overview.PAGE, overview.COUNTRY          # the open page and the chosen country, in session state
PAGE_KEY, COUNTRY_KEY = "nav-page", "nav-country"        # the two controls
PAGES = ["Overview", "Polls", "Method"]  # shown in the row; Appendix is reached from the foot or by address
HIDDEN = ["Appendix"]

st.set_page_config(page_title="European election polling", layout="wide")
st.html(components.STATIC / "register.css")  # a .css path is applied to the app as a stylesheet

countries = config.countries()
names = [c["name"] for c in countries]


def _pick_page() -> None:
    if st.session_state.get(PAGE_KEY):                   # clearing the control leaves the page as it is
        st.session_state[PAGE] = st.session_state[PAGE_KEY]


def _pick_country() -> None:
    """The picker sets the country for every page. On the Overview it marks that country's line and
    elections; on Polls it shows its polling; from Method or the Appendix it opens its polling."""
    st.session_state[COUNTRY] = st.session_state.get(COUNTRY_KEY)
    st.session_state[overview.SEL] = None
    if st.session_state[COUNTRY] and st.session_state.get(PAGE) not in ("Overview", "Polls"):
        st.session_state[PAGE] = "Polls"


# The open page and the chosen country live in session state and are mirrored to the address, so a
# reload or a shared link opens the same view: `?tab=France` is France's polls, and
# `?tab=Overview&country=France` is the Overview with France marked.
if PAGE not in st.session_state:
    asked, also = st.query_params.get(TAB, PAGES[0]), st.query_params.get(FOCUS)
    if asked in names:
        st.session_state[PAGE], st.session_state[COUNTRY] = "Polls", asked
    else:
        st.session_state[PAGE] = asked if asked in PAGES + HIDDEN else PAGES[0]
        st.session_state[COUNTRY] = also if also in names else None
if st.session_state.get(PAGE) not in PAGES + HIDDEN:
    st.session_state[PAGE] = PAGES[0]
if st.session_state.get(COUNTRY) not in names:
    st.session_state[COUNTRY] = None
page, chosen = st.session_state[PAGE], st.session_state[COUNTRY]
address = {TAB: chosen, FOCUS: None} if page == "Polls" and chosen else {TAB: page, FOCUS: chosen}
for name, value in address.items():
    if value is None and name in st.query_params:
        del st.query_params[name]
    elif value is not None and st.query_params.get(name) != value:
        st.query_params[name] = value
st.session_state[PAGE_KEY] = page if page in PAGES else None
st.session_state[COUNTRY_KEY] = chosen

head, picker, pages = st.columns([5, 3, 3], vertical_alignment="center")
with head:
    st.html('<div class="rg"><h1 class="rg-apptitle">European election polling</h1></div>')
with picker:
    st.selectbox("Country", names, index=None, key=COUNTRY_KEY, placeholder="Choose a country", label_visibility="collapsed",
                 on_change=_pick_country)
with pages:
    st.segmented_control("Page", PAGES, key=PAGE_KEY, label_visibility="collapsed", on_change=_pick_page)

if page == "Overview":
    overview.render(chosen)
elif page == "Method":
    method.render()
elif page == "Appendix":
    appendix.render()
elif chosen:
    country.render(next(c["code"] for c in countries if c["name"] == chosen))   # only the open country loads
else:
    st.html('<div class="rg"><h2>Polls</h2><p>Choose a country above to see its polling.</p></div>')

st.html('<div class="rg rg-foot"><p class="rg-muted rg-small">'
        f'{components.tab_link("Overview")} · {components.tab_link("Method")} · '
        f'{components.tab_link("Appendix", "Appendix: how the dashboard is kept up")}</p></div>')
