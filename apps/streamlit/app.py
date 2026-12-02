"""Read-only Streamlit dashboard for Cricket SaaS.

Talks to the NestJS API over REST with the same JWT the web app uses, so all
org scoping and auth stay enforced server-side.
"""
import os

import pandas as pd
import requests
import streamlit as st

API_URL = os.environ.get("API_URL", "http://localhost:3000").rstrip("/")

st.set_page_config(page_title="Cricket SaaS", layout="wide")


def api_get(path: str):
    r = requests.get(
        f"{API_URL}{path}",
        headers={"Authorization": f"Bearer {st.session_state.token}"},
        timeout=10,
    )
    if r.status_code == 401:
        st.session_state.pop("token", None)
        st.error("Session expired - please log in again.")
        st.stop()
    if not r.ok:
        # AllExceptionsFilter shape: { statusCode, error, message }
        st.error(r.json().get("message", r.text))
        st.stop()
    return r.json()


def login_form():
    st.title("Cricket SaaS")
    with st.form("login"):
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Log in"):
            r = requests.post(
                f"{API_URL}/auth/login",
                json={"email": email, "password": password},
                timeout=10,
            )
            if r.ok:
                st.session_state.token = r.json()["accessToken"]
                st.rerun()
            else:
                st.error(r.json().get("message", "Login failed"))


def money(df: pd.DataFrame, *cols: str) -> pd.DataFrame:
    # Prisma Decimals arrive as JSON strings.
    for c in cols:
        if c in df:
            df[c] = pd.to_numeric(df[c])
    return df


def auctions_tab():
    auctions = api_get("/auctions")
    if not auctions:
        st.info("No auctions yet.")
        return
    names = {f"{a['name']} ({a['status']})": a["id"] for a in auctions}
    auction_id = names[st.selectbox("Auction", names)]
    auction = api_get(f"/auctions/{auction_id}")

    c1, c2, c3 = st.columns(3)
    c1.metric("Status", auction["status"])
    c2.metric("Purse per team", f"{float(auction['purseSizePerTeam']):,.0f}")
    c3.metric("Max squad", auction["maxSquadSize"])

    st.subheader("Teams")
    teams = pd.DataFrame(
        {
            "Team": t["team"]["name"],
            "Remaining purse": t["remainingPurse"],
            "Players": t["playersAcquired"],
            "Overseas": t["overseasAcquired"],
        }
        for t in auction["auctionTeams"]
    )
    st.dataframe(money(teams, "Remaining purse"), hide_index=True, width="stretch")

    st.subheader("Lots")
    lots = pd.DataFrame(
        {
            "#": l["lotNumber"],
            "Player": l["player"]["name"],
            "Role": l["player"]["role"],
            "Base price": l["player"]["basePrice"],
            "Status": l["status"],
            "Sold to": (l.get("soldToTeam") or {}).get("team", {}).get("name"),
            "Sold price": l["soldPrice"],
        }
        for l in api_get(f"/auctions/{auction_id}/lots")
    )
    st.dataframe(money(lots, "Base price", "Sold price"), hide_index=True, width="stretch")


def main():
    if "token" not in st.session_state:
        login_form()
        return

    with st.sidebar:
        st.caption(api_get("/auth/me")["email"])
        if st.button("Log out"):
            st.session_state.pop("token")
            st.rerun()

    tab_auctions, tab_players, tab_teams = st.tabs(["Auctions", "Players", "Teams"])
    with tab_auctions:
        auctions_tab()
    with tab_players:
        players = pd.DataFrame(api_get("/players"))
        cols = ["name", "role", "country", "basePrice", "isOverseas"]
        st.dataframe(money(players, "basePrice")[cols], hide_index=True, width="stretch")
    with tab_teams:
        teams = pd.DataFrame(api_get("/teams"))
        cols = ["name", "shortName", "ownerName", "coOwnerName"]
        st.dataframe(teams[cols], hide_index=True, width="stretch")


main()
