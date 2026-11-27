import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

from utils.weather import load_weekly_weather

st.title("Sliding Window Correlation")
st.write("This page analyses how weather variables correlate with "
         "reservoir variables over time using a sliding window.")

AREA_TYPES = ["NO", "EL", "VASS"]
RESERVOIR_VARIABLES = {"Filling level": "fill_level", "Stored energy": "stored_energy_TWh",
                       "Change in filling level": "change_in_fill_level"}
WEATHER_VARIABLES = {"Temperature": "temperature", "Precipitation": "precipitation"}
N_WEATHER_LOCATIONS = 100


@st.cache_data
def load_reservoir_data():
    """Loads reservoir data from NVE."""
    url = "https://biapi.nve.no/magasinstatistikk/api/Magasinstatistikk/HentOffentligData"
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    df = pd.DataFrame(response.json()).rename(columns={
        "dato_Id": "date", "omrType": "area_type", "omrnr": "area_number", "fyllingsgrad": "fill_level",
        "fylling_TWh": "stored_energy_TWh", "endring_fyllingsgrad": "change_in_fill_level"})
    df["date"] = pd.to_datetime(df["date"])
    return df


try:
    reservoir_df = load_reservoir_data()
except requests.RequestException as error:
    st.error(f"Could not download reservoir data: {error}")
    st.stop()

# area selection, defaulting to the area chosen on other pages
default_type = st.session_state.get("selected_area_type", "EL")
if default_type not in AREA_TYPES:
    default_type = "EL"
selected_type = st.radio("Select area type", AREA_TYPES, horizontal=True, index=AREA_TYPES.index(default_type))

type_data = reservoir_df[reservoir_df["area_type"] == selected_type]
available_areas = sorted(type_data["area_number"].unique())
default_area = st.session_state.get("selected_area_number", available_areas[0])
if default_area not in available_areas:
    default_area = available_areas[0]
selected_area = st.selectbox("Select reservoir area", available_areas, index=available_areas.index(default_area))

# variable selection
left_column, right_column = st.columns(2)
reservoir_label = left_column.selectbox("Reservoir variable", list(RESERVOIR_VARIABLES))
weather_label = right_column.selectbox("Weather variable", list(WEATHER_VARIABLES), index=0)
reservoir_column = RESERVOIR_VARIABLES[reservoir_label]
weather_column = WEATHER_VARIABLES[weather_label]

# time period
min_date, max_date = type_data["date"].min().date(), type_data["date"].max().date()
default_start = max(min_date, pd.Timestamp("2022-01-01").date())
start_date = st.date_input("Start date", value=default_start, min_value=min_date, max_value=max_date)
end_date = st.date_input("End date", value=max_date, min_value=min_date, max_value=max_date)
if start_date >= end_date:
    st.error("The start date must be before the end date.")
    st.stop()

# correlation parameters
window_size = st.slider("Window length (weeks)", min_value=4, max_value=104, value=26, step=1)
lag = st.slider("Weather lag (weeks)", min_value=-26, max_value=26, value=0, step=1)
st.caption("A positive lag means that weather occurs before "
           "the reservoir response. For example, a lag of 4 "
           "compares reservoir values with weather from 4 weeks earlier.")

# weekly reservoir series for the selected area and period
reservoir_data = type_data[(type_data["area_number"] == selected_area)
                           & type_data["date"].between(pd.Timestamp(start_date), pd.Timestamp(end_date))]
reservoir_weekly = (reservoir_data[["date", reservoir_column]].dropna()
                    .groupby("date")[reservoir_column].mean().sort_index()
                    .resample("W-SUN").mean().rename("reservoir"))

# weather data from the shared local cache
try:
    with st.spinner("Loading regional weather data..."):
        weather_df = load_weekly_weather(selected_type, selected_area, start_date, end_date,
                                         n_locations=N_WEATHER_LOCATIONS)
except RuntimeError as error:  # Open-Meteo daily limit (429)
    st.error(str(error))
    st.info("Cached weather data can still be used. Missing periods can be downloaded "
            "when the Open-Meteo API becomes available again.")
    st.stop()
except requests.RequestException as error:
    st.error(f"Could not download weather data: {error}")
    st.stop()
except Exception as error:
    st.error(f"Could not load weather data: {error}")
    st.stop()

if weather_df.empty:
    st.error("No weather data was found for the selected period.")
    st.stop()

weather_weekly = weather_df.set_index("date")[weather_column].rename("weather")
combined = pd.concat([reservoir_weekly, weather_weekly], axis=1).dropna()

# positive lag means earlier weather is compared with current reservoir values
combined["weather_lagged"] = combined["weather"].shift(lag)
combined["correlation"] = combined["reservoir"].rolling(window=window_size).corr(combined["weather_lagged"])
correlation = combined["correlation"].dropna()

if correlation.empty:
    st.warning("Not enough overlapping data for this window length and lag.")
    st.stop()

correlation_fig = go.Figure(go.Scatter(
    x=correlation.index, y=correlation, mode="lines", name="Correlation",
    hovertemplate="Date: %{x|%Y-%m-%d}<br>Correlation: %{y:.3f}<extra></extra>"))
correlation_fig.add_hline(y=0, line_dash="dash")
correlation_fig.update_layout(title=f"Sliding correlation: {weather_label} vs {reservoir_label}",
                              xaxis_title="Date", yaxis_title="Correlation", yaxis_range=[-1, 1],
                              hovermode="x unified", height=550)
st.plotly_chart(correlation_fig, use_container_width=True)

# summary statistics
strongest_week = correlation.abs().idxmax()
col1, col2, col3 = st.columns(3)
col1.metric("Average correlation", f"{correlation.mean():.2f}")
col2.metric("Strongest correlation", f"{correlation[strongest_week]:.2f}")
col3.metric("Strongest week", strongest_week.strftime("%Y-%m-%d"))

st.caption(f"Weather data is aggregated across {N_WEATHER_LOCATIONS} sampled locations "
           "in the selected region and stored locally after download.")