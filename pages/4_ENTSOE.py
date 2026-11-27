import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from pymongo import MongoClient

st.title("ENTSO-E Cross border transfers")
st.write("This page shows cross-border electricity transfers "
         "between Norway and neighbouring countries using data "
         "from the ENTSO-E Transparency Platform.")

MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]

# connects Streamlit to MongoDB
try:
    collection = MongoClient(st.secrets["MONGODB_URI"])["ind320"]["entsoe_transfers"]
except Exception as error:
    st.error(f"Could not connect to MongoDB: {error}")
    st.stop()


@st.cache_data
def load_entsoe_data():
    """Loads ENTSO-E transfer data from MongoDB."""
    df = pd.DataFrame(list(collection.find({}, {"_id": 0})))
    if not df.empty:
        df["datetime"] = pd.to_datetime(df["datetime"])
    return df


try:
    df = load_entsoe_data()
except Exception as error:
    st.error(f"Could not load ENTSO-E data: {error}")
    st.stop()

if df.empty:
    st.error("No ENTSO-E data was found in MongoDB.")
    st.stop()

connection = st.selectbox("Select connection", sorted(df["connection"].dropna().unique()))
available_years = sorted(df["datetime"].dt.year.unique())
year = st.selectbox("Select year", available_years, index=len(available_years) - 1)
yearly_data = df[(df["connection"] == connection) & (df["datetime"].dt.year == year)]
title_suffix = f"{connection} ({year})"

yearly_tab, monthly_tab = st.tabs(["Yearly transfer", "Monthly transfer"])

with yearly_tab:
    st.subheader("Yearly transfer")
    if yearly_data.empty:
        st.warning("No data is available for this connection and year.")
    else:
        summary = yearly_data.groupby("direction", as_index=False)["flow_mw"].sum()
        fig_year = go.Figure(go.Pie(
            labels=summary["direction"], values=summary["flow_mw"], hole=0.35,
            hovertemplate="<b>%{label}</b><br>Total flow: %{value:,.0f} MW<br>Share: %{percent}<extra></extra>"))
        fig_year.update_layout(title=f"Yearly electricity transfer - {title_suffix}", height=500)
        st.plotly_chart(fig_year, use_container_width=True)
        st.caption("The chart shows the share of total recorded electricity "
                   "flow in each direction during the selected year.")

with monthly_tab:
    st.subheader("Monthly transfer")
    months = st.multiselect("Select months", MONTH_NAMES, default=MONTH_NAMES)

    # an empty selection shows every month
    monthly_data = yearly_data[yearly_data["datetime"].dt.month_name().isin(months or MONTH_NAMES)]
    if monthly_data.empty:
        st.warning("No data is available for the selected months.")
    else:
        fig_month = go.Figure([
            go.Scatter(x=group["datetime"], y=group["flow_mw"], mode="lines", name=direction,
                       hovertemplate="<b>%{fullData.name}</b><br>Date: %{x|%Y-%m-%d %H:%M}<br>"
                                     "Flow: %{y:,.1f} MW<extra></extra>")
            for direction, group in monthly_data.sort_values("datetime").groupby("direction")
        ])
        fig_month.update_layout(title=f"Electricity flow - {title_suffix}", xaxis_title="Date",
                                yaxis_title="Flow (MW)", hovermode="x unified", height=550)
        st.plotly_chart(fig_month, use_container_width=True)

with st.expander("Data source"):
    st.write("Data source: ENTSO-E Transparency Platform. "
             "The cross-border electricity transfer data is retrieved "
             "through the ENTSO-E web API, processed with Spark and "
             "stored in MongoDB before being displayed in this Streamlit app.")