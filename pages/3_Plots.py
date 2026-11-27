import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

st.title("Reservoir plots")
st.write("Select an area type, reservoir area, variable and time period.")

PLOT_COLUMNS = ["fill_level", "capacity_TWh", "stored_energy_TWh",
                "fill_level_previous_week", "change_in_fill_level"]
COLUMN_NAMES = {  # Norwegian API column names -> English names
    "dato_Id": "date", "omrType": "area_type", "omrnr": "area_number",
    "iso_aar": "year", "iso_uke": "week", "fyllingsgrad": "fill_level",
    "kapasitet_TWh": "capacity_TWh", "fylling_TWh": "stored_energy_TWh",
    "neste_Publiseringsdato": "next_publication_date",
    "fyllingsgrad_forrige_uke": "fill_level_previous_week",
    "endring_fyllingsgrad": "change_in_fill_level",
}


@st.cache_data
def load_data():
    """Loads reservoir data from NVE."""
    url = "https://biapi.nve.no/magasinstatistikk/api/Magasinstatistikk/HentOffentligData"
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    df = pd.DataFrame(response.json()).rename(columns=COLUMN_NAMES)
    df["date"] = pd.to_datetime(df["date"])
    return df.sort_values("date")


def label(column):
    return column.replace("_", " ").title()


try:
    df = load_data()
except requests.RequestException as error:
    st.error(f"Could not download reservoir data: {error}")
    st.stop()

selected_type = st.radio("Select area type", ["NO", "EL", "VASS"], horizontal=True)
type_data = df[df["area_type"] == selected_type]
selected_area = st.selectbox("Select reservoir area", sorted(type_data["area_number"].unique()))
area_data = type_data[type_data["area_number"] == selected_area].copy()
selected_column = st.selectbox("Select variable", ["All columns"] + PLOT_COLUMNS)

# month range selector
area_data["month"] = area_data["date"].dt.to_period("M")
month_labels = [str(month) for month in sorted(area_data["month"].unique())]
selected_months = st.select_slider("Select month range", options=month_labels,
                                   value=(month_labels[0], month_labels[-1]))
start_month, end_month = (pd.Period(month, freq="M") for month in selected_months)
filtered_data = area_data[area_data["month"].between(start_month, end_month)]

if filtered_data.empty:
    st.warning("No data is available for the selected period.")
    st.stop()

fig = go.Figure()
area_label = f"{selected_type} area {selected_area}"

if selected_column == "All columns":
    # min-max normalise each variable, skipping those that are missing or never change
    for column in PLOT_COLUMNS:
        values = filtered_data[column]
        minimum, maximum = values.min(), values.max()
        if pd.notna(minimum) and pd.notna(maximum) and maximum != minimum:
            fig.add_trace(go.Scatter(x=filtered_data["date"], y=(values - minimum) / (maximum - minimum),
                                     mode="lines", name=label(column)))
    fig.update_layout(title=f"Normalized reservoir variables - {area_label}",
                      yaxis_title="Normalized value (0-1)")
    fig.update_yaxes(range=[0, 1.05])
else:
    fig.add_trace(go.Scatter(x=filtered_data["date"], y=filtered_data[selected_column],
                             mode="lines", name=label(selected_column)))
    fig.update_layout(title=f"{label(selected_column)} - {area_label}", yaxis_title=label(selected_column))

fig.update_layout(xaxis_title="Date", hovermode="x unified", height=550)
st.plotly_chart(fig, use_container_width=True)
st.caption(f"Showing data from {selected_months[0]} to {selected_months[1]}.")