import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
from scipy.fft import dct, idct
from sklearn.neighbors import LocalOutlierFactor

from utils.weather import get_weather_region, load_sampled_locations, load_weather_data

st.title("Weather analysis")
st.write("Analyse regional weather data using SATV / SPC outlier detection "
         "and Local Outlier Factor (LOF) anomaly detection.")

AREA_TYPES = ["NO", "EL", "VASS"]
WEATHER_VARIABLES = {"Temperature": {"column": "temperature", "unit": "°C"},
                     "Precipitation": {"column": "precipitation", "unit": "mm"}}
N_WEATHER_LOCATIONS = 100
MARKER_X = {"size": 9, "symbol": "x"}


@st.cache_data
def load_reservoir_areas():
    """Loads available Magasinstatistikk areas."""
    url = "https://biapi.nve.no/magasinstatistikk/api/Magasinstatistikk/HentOffentligData"
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    return pd.DataFrame(response.json()).rename(columns={"omrType": "area_type", "omrnr": "area_number"})


def select_property(key):
    """Weather property picker for one tab; returns the name, unit, column and its clean daily data."""
    name = st.selectbox("Weather property", list(WEATHER_VARIABLES), index=0, key=key)
    column, unit = WEATHER_VARIABLES[name]["column"], WEATHER_VARIABLES[name]["unit"]
    data = weather_df[["date", column]].dropna().sort_values("date").reset_index(drop=True)
    return name, unit, column, data


def show_figure(fig, title, ylabel):
    fig.update_layout(title=f"{title} - {selected_region}", xaxis_title="Date", yaxis_title=ylabel,
                      hovermode="x unified", height=550)
    st.plotly_chart(fig, use_container_width=True)


try:
    reservoir_areas = load_reservoir_areas()
    sampled_locations = load_sampled_locations()
except Exception as error:
    st.error(f"Could not load area data: {error}")
    st.stop()

# area selection, defaulting to the area chosen on other pages
default_type = st.session_state.get("selected_area_type", "EL")
if default_type not in AREA_TYPES:
    default_type = "EL"
selected_type = st.radio("Select area type", AREA_TYPES, horizontal=True, index=AREA_TYPES.index(default_type))

type_data = reservoir_areas[reservoir_areas["area_type"] == selected_type]
available_areas = sorted(type_data["area_number"].unique())
default_area = st.session_state.get("selected_area_number", available_areas[0])
if default_area not in available_areas:
    default_area = available_areas[0]
selected_area = st.selectbox("Select reservoir area", available_areas, index=available_areas.index(default_area))
selected_region = get_weather_region(selected_type, selected_area)
st.caption(f"Weather region used: {selected_region}")

# time period
left, right = st.columns(2)
start_date = left.date_input("Start date", value=pd.Timestamp("2024-01-01").date())
end_date = right.date_input("End date", value=pd.Timestamp("2024-12-31").date())
if start_date >= end_date:
    st.error("The start date must be before the end date.")
    st.stop()

# the same 100 fixed locations used by utils/weather.py
region_locations = sampled_locations[sampled_locations["region"] == selected_region]
used_locations = region_locations.sample(
    n=min(N_WEATHER_LOCATIONS, len(region_locations)), random_state=42).reset_index(drop=True)
n_used = len(used_locations)

# daily weather from the shared cache
try:
    with st.spinner("Loading regional weather data..."):
        weather_df = load_weather_data(selected_type, selected_area, start_date, end_date,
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

st.success(f"Weather data is aggregated across {n_used} sampled locations.")
with st.expander("Sampled weather locations"):
    st.write(f"{n_used} of the 1000 fixed sampled locations are used to represent the {selected_region} region.")
    st.map(used_locations, latitude="latitude", longitude="longitude")

spc_tab, lof_tab = st.tabs(["SATV / SPC", "Anomaly / LOF"])

with spc_tab:
    st.subheader("SATV / SPC outlier analysis")
    st.write("The selected weather variable is filtered using the "
             "Discrete Cosine Transform (DCT). The SATV signal is then "
             "compared with robust SPC boundaries to identify unusual values.")
    spc_property, spc_unit, spc_column, daily_data = select_property("spc_weather_property")

    if len(daily_data) < 10:
        st.warning("Not enough weather observations for SATV / SPC analysis.")
    else:
        cutoff_max = min(50, len(daily_data) - 1)
        cutoff = st.slider("DCT frequency cutoff", min_value=1, max_value=cutoff_max,
                           value=min(10, cutoff_max), step=1)
        n_std = st.slider("Number of robust standard deviations", min_value=1.0, max_value=5.0,
                          value=3.0, step=0.5)

        # DCT high-pass filter
        coefficients = dct(daily_data[spc_column].to_numpy(), norm="ortho")
        coefficients[:cutoff] = 0
        satv = idct(coefficients, norm="ortho")
        daily_data["SATV"] = satv

        # robust SPC statistics
        satv_median = np.median(satv)
        robust_std = 1.4826 * np.median(np.abs(satv - satv_median))
        lower_boundary = satv_median - n_std * robust_std
        upper_boundary = satv_median + n_std * robust_std
        daily_data["outlier"] = (satv < lower_boundary) | (satv > upper_boundary)
        center_line = daily_data[spc_column] - satv
        daily_data["upper_boundary"] = center_line + upper_boundary
        daily_data["lower_boundary"] = center_line + lower_boundary
        outliers = daily_data[daily_data["outlier"]]

        dates = daily_data["date"]
        show_figure(go.Figure([
            go.Scatter(x=dates, y=daily_data[spc_column], mode="lines", name=spc_property),
            go.Scatter(x=dates, y=daily_data["upper_boundary"], mode="lines",
                       name="Upper SPC boundary", line={"dash": "dash"}),
            go.Scatter(x=dates, y=daily_data["lower_boundary"], mode="lines",
                       name="Lower SPC boundary", line={"dash": "dash"}),
            go.Scatter(x=outliers["date"], y=outliers[spc_column], mode="markers",
                       name="Outliers", marker=MARKER_X),
        ]), f"{spc_property} SATV / SPC analysis", f"{spc_property} ({spc_unit})")

        col1, col2, col3 = st.columns(3)
        col1.metric("Detected outliers", len(outliers))
        col2.metric("DCT cutoff", cutoff)
        col3.metric("Robust std. limit", f"{n_std:.1f}")

with lof_tab:
    st.subheader("LOF anomaly analysis")
    st.write("Local Outlier Factor identifies weather observations "
             "that differ from nearby observations in the selected period.")
    lof_property, lof_unit, lof_column, lof_data = select_property("lof_weather_property")

    if len(lof_data) < 3:
        st.warning("Not enough weather observations for LOF analysis.")
    else:
        outlier_proportion = st.slider("Proportion of anomalies", min_value=0.01, max_value=0.10,
                                       value=0.01, step=0.01, format="%.2f")
        lof = LocalOutlierFactor(n_neighbors=min(20, len(lof_data) - 1), contamination=outlier_proportion)
        lof_data["anomaly"] = lof.fit_predict(lof_data[lof_column].to_numpy().reshape(-1, 1)) == -1
        anomalies = lof_data[lof_data["anomaly"]]

        show_figure(go.Figure([
            go.Scatter(x=lof_data["date"], y=lof_data[lof_column], mode="lines", name=lof_property),
            go.Scatter(x=anomalies["date"], y=anomalies[lof_column], mode="markers",
                       name="LOF anomalies", marker=MARKER_X),
        ]), f"{lof_property} LOF analysis", f"{lof_property} ({lof_unit})")

        col1, col2, col3 = st.columns(3)
        col1.metric("Detected anomalies", len(anomalies))
        col2.metric("Anomaly proportion", f"{outlier_proportion:.0%}")
        col3.metric("Sampled locations", n_used)

with st.expander("Data source"):
    st.write("Weather data comes from the Open-Meteo Historical Weather API "
             "using ERA5. The app stores daily regional weather locally in "
             "Parquet files. Each region has 1000 fixed sampled locations, "
             f"with {N_WEATHER_LOCATIONS} locations used for the regional "
             "weather calculation.")