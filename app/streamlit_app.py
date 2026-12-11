"""European election polling dashboard. Run with: streamlit run app/streamlit_app.py

One navigation row: the title, a country picker listing all 18 countries, and Overview and Method.
The Appendix (upkeep) is linked from the foot of the page. The open page is the `tab` query
parameter, so a link opens on a country, and only the open page's code runs.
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

TAB, PAGE_KEY, COUNTRY_KEY = "tab", "nav-page", "nav-country"
PAGES = ["Overview", "Method"]          # shown in the row; Appendix is reached from the foot or by address
HIDDEN = ["Appendix"]

st.set_page_config(page_title="European election polling", layout="wide")
st.html(components.STATIC / "register.css")  # a .css path is applied to the app as a stylesheet

countries = config.countries()
names = [c["name"] for c in countries]


def _pick(key: str) -> None:
    """A choice in either control opens that page; clearing one leaves the page as it is."""
    if st.session_state.get(key):
        st.session_state[TAB] = st.session_state[key]


# The open page lives in session state under `tab` (the Overview sets it to open a country) and is
# mirrored to the address, so a reload or a shared link opens the same page.
if TAB not in st.session_state:
    st.session_state[TAB] = st.query_params.get(TAB, PAGES[0])
if st.session_state[TAB] not in PAGES + HIDDEN + names:
    st.session_state[TAB] = PAGES[0]
current = st.session_state[TAB]
if st.query_params.get(TAB) != current:
    st.query_params[TAB] = current
st.session_state[PAGE_KEY] = current if current in PAGES else None
st.session_state[COUNTRY_KEY] = current if current in names else None

head, picker, pages = st.columns([5, 3, 3], vertical_alignment="center")
with head:
    st.html('<div class="rg"><h1 class="rg-apptitle">European election polling</h1></div>')
with picker:
    st.selectbox("Country", names, index=None, key=COUNTRY_KEY, placeholder="Choose a country", label_visibility="collapsed",
                 on_change=_pick, args=(COUNTRY_KEY,))
with pages:
    st.segmented_control("Page", PAGES, key=PAGE_KEY, label_visibility="collapsed", on_change=_pick, args=(PAGE_KEY,))

if current == "Overview":
    overview.render()
elif current == "Method":
    method.render()
elif current == "Appendix":
    appendix.render()
else:
    country.render(next(c["code"] for c in countries if c["name"] == current))   # only the open country loads

st.html('<div class="rg rg-foot"><p class="rg-muted rg-small">'
        f'{components.tab_link("Overview")} · {components.tab_link("Method")} · '
        f'{components.tab_link("Appendix", "Appendix: how the dashboard is kept up")}</p></div>')
