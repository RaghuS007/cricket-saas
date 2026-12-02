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


def photo(player: dict) -> str | None:
    # Same priority as the web app: an uploaded photo (served by the API under
    # a host-relative /uploads path) wins over the external avatarUrl.
    if player.get("photoUrl"):
        return API_URL + player["photoUrl"]
    return player.get("avatarUrl")


PHOTO_COL = {"Photo": st.column_config.ImageColumn("Photo", width="small")}


def auctions_tab():
    auctions = api_get("/auctions")
    if not auctions:
        st.info("No auctions yet.")
        return
    by_label = {f"{a['name']} ({a['status']})": a for a in auctions}
    selected = by_label[st.selectbox("Auction", by_label)]
    refresh = st.toggle("Auto-refresh every 5s", value=selected["status"] == "LIVE")
    st.fragment(run_every=5 if refresh else None)(auction_view)(selected["id"])


def auction_view(auction_id: str):
    # One call: findOne returns teams, all lots, the current lot and lot counts.
    auction = api_get(f"/auctions/{auction_id}")
    purse = float(auction["purseSizePerTeam"])
    counts = {c["status"]: c["_count"] for c in auction["lotCounts"]}

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Status", auction["status"])
    c2.metric("Purse per team", f"{purse:,.0f}")
    c3.metric("Max squad", auction["maxSquadSize"])
    c4.metric("Lots sold", f"{counts.get('SOLD', 0)} / {sum(counts.values())}")

    lot = auction.get("currentLot")
    if lot:
        p = lot["player"]
        bid = lot["bids"][0] if lot["bids"] else None
        top = (
            f"highest bid **{float(bid['amount']):,.0f}** by {bid['auctionTeam']['team']['name']}"
            if bid
            else "no bids yet"
        )
        img, text = st.columns([1, 8], vertical_alignment="center")
        if photo(p):
            img.image(photo(p), width=96)
        text.info(
            f"On the block: **{p['name']}** ({p['role']}) - "
            f"base {float(p['basePrice']):,.0f}, {top}"
        )

    lot_cols = ["#", "Photo", "Player", "Role", "Overseas", "Base price", "Status", "Sold to", "Sold price"]
    lots = money(
        pd.DataFrame(
            [
                [
                    l["lotNumber"],
                    photo(l["player"]),
                    l["player"]["name"],
                    l["player"]["role"],
                    l["player"]["isOverseas"],
                    l["player"]["basePrice"],
                    l["status"],
                    (l.get("soldToTeam") or {}).get("team", {}).get("name"),
                    l["soldPrice"],
                ]
                for l in auction["auctionLots"]
            ],
            columns=lot_cols,
        ),
        "Base price",
        "Sold price",
    )

    st.subheader("Teams")
    teams = money(
        pd.DataFrame(
            {
                "Team": t["team"]["name"],
                "Remaining purse": t["remainingPurse"],
                "Players": t["playersAcquired"],
                "Overseas": t["overseasAcquired"],
            }
            for t in auction["auctionTeams"]
        ),
        "Remaining purse",
    )
    if not teams.empty:
        teams.insert(1, "Spent", purse - teams["Remaining purse"])
        left, right = st.columns([3, 2])
        left.dataframe(teams, hide_index=True, width="stretch")
        right.bar_chart(teams.set_index("Team")[["Spent", "Remaining purse"]], stack=True)

        st.subheader("Squads")
        sold = lots[lots["Status"] == "SOLD"]
        for team in teams["Team"]:
            squad = sold[sold["Sold to"] == team]
            with st.expander(f"{team} - {len(squad)} players, {squad['Sold price'].sum():,.0f} spent"):
                st.dataframe(
                    squad[["Photo", "Player", "Role", "Overseas", "Sold price"]],
                    hide_index=True,
                    width="stretch",
                    column_config=PHOTO_COL,
                )

    st.subheader("Lots")
    st.dataframe(lots, hide_index=True, width="stretch", column_config=PHOTO_COL)
    st.download_button(
        "Download lots CSV",
        lots.to_csv(index=False),
        file_name=f"{auction['name']}-lots.csv",
        mime="text/csv",
    )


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
        players = api_get("/players")
        df = pd.DataFrame(players)
        df.insert(0, "Photo", [photo(p) for p in players])
        cols = ["Photo", "name", "role", "country", "basePrice", "isOverseas"]
        st.dataframe(
            money(df, "basePrice")[cols], hide_index=True, width="stretch", column_config=PHOTO_COL
        )
    with tab_teams:
        teams = pd.DataFrame(api_get("/teams"))
        cols = ["name", "shortName", "ownerName", "coOwnerName"]
        st.dataframe(teams[cols], hide_index=True, width="stretch")


main()
