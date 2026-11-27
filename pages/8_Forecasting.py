import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
from river import linear_model, preprocessing

from utils.weather import load_weekly_weather

st.title("Reservoir forecasting")
st.write("Forecast future reservoir filling using an online machine learning "
         "model with reservoir lags and optional weather variables.")

AREA_TYPES = ["NO", "EL", "VASS"]
DEFAULT_LAGS = [1, 2, 4, 52]
N_WEATHER_LOCATIONS = 100


@st.cache_data
def load_reservoir_data():
    """Loads reservoir data from NVE."""
    url = "https://biapi.nve.no/magasinstatistikk/api/Magasinstatistikk/HentOffentligData"
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    df = pd.DataFrame(response.json()).rename(columns={
        "dato_Id": "date", "omrType": "area_type", "omrnr": "area_number", "fyllingsgrad": "fill_level"})
    df["date"] = pd.to_datetime(df["date"])
    return df


def make_features(history, weather_values=None):
    """Creates model features from reservoir lags and optional weather variables."""
    features = {f"lag_{lag}": float(history.iloc[-lag]) for lag in lags} if use_reservoir else {}
    if weather_values is not None:
        for name, used in [("temperature", use_temperature), ("precipitation", use_precipitation)]:
            if used:
                features[name] = float(weather_values[name])
    return features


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

# weekly reservoir series
reservoir_series = (type_data[type_data["area_number"] == selected_area]
                    .groupby("date")["fill_level"].mean().sort_index()
                    .asfreq("7D").interpolate().dropna())

# forecast origin, defaulting to the week nearest the one picked on the Overview map
available_dates = list(reservoir_series.index)
map_date = st.session_state.get("selected_map_date")
if map_date is not None:
    map_date = pd.Timestamp(map_date)
    default_date = min(available_dates, key=lambda date: abs(date - map_date))
else:
    default_date = available_dates[-1]
forecast_date = st.select_slider("Forecast from week", options=available_dates, value=default_date,
                                 format_func=lambda date: date.strftime("%Y-%m-%d"))
if map_date is not None:
    st.caption("The forecast start defaults to the week selected on the Overview map.")

# model settings
left, right = st.columns(2)
history_weeks = left.selectbox("Training history", options=[260, 520, 1040], index=1,
                               format_func=lambda weeks: f"{weeks // 52} years ({weeks} weeks)")
forecast_horizon = right.slider("Forecast horizon (weeks)", min_value=4, max_value=26, value=12, step=1)
lags = st.multiselect("Reservoir lags (weeks)", options=[1, 2, 4, 8, 12, 26, 52], default=DEFAULT_LAGS)
data_sources = st.multiselect("Data sources", ["Reservoir", "Temperature", "Precipitation"], default=["Reservoir"])

if not data_sources:
    st.warning("Select at least one data source.")
    st.stop()
use_reservoir = "Reservoir" in data_sources
use_temperature = "Temperature" in data_sources
use_precipitation = "Precipitation" in data_sources
use_weather = use_temperature or use_precipitation
if use_reservoir and not lags:
    st.warning("Select at least one reservoir lag.")
    st.stop()

# training period
training_series = reservoir_series[reservoir_series.index <= forecast_date].tail(history_weeks)
required_history = max(lags) if use_reservoir else 1
if len(training_series) <= required_history:
    st.error("Not enough historical reservoir data for the selected lag settings.")
    st.stop()

# weather is only loaded when selected, from the shared local cache
weather_weekly = None
if use_weather:
    try:
        with st.spinner("Loading historical weather data..."):
            weather_df = load_weekly_weather(selected_type, selected_area,
                                             training_series.index.min().date(),
                                             training_series.index.max().date(),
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
    weather_weekly = weather_df.set_index("date")[["temperature", "precipitation"]].sort_index()

# online River model, trained one week at a time
model = preprocessing.StandardScaler() | linear_model.LinearRegression()
for i in range(required_history, len(training_series)):
    weather_values = None
    if weather_weekly is not None:
        weather_before = weather_weekly[weather_weekly.index <= training_series.index[i]]
        if weather_before.empty:
            continue
        weather_values = weather_before.iloc[-1]
    model.learn_one(make_features(training_series.iloc[:i], weather_values), float(training_series.iloc[i]))

# historical weekly weather climatology, used to estimate future weather
weather_climatology = None
if weather_weekly is not None:
    iso_weeks = weather_weekly.index.isocalendar().week.astype(int).rename("week")
    weather_climatology = weather_weekly.groupby(iso_weeks)[["temperature", "precipitation"]].mean()

# recursive forecast: each prediction becomes history for the next week
forecast_history = training_series.copy()
forecast_rows = []
for _ in range(forecast_horizon):
    forecast_week = forecast_history.index[-1] + pd.Timedelta(weeks=1)
    weather_values = None
    if weather_climatology is not None:
        iso_week = int(forecast_week.isocalendar().week)
        if iso_week in weather_climatology.index:
            weather_values = weather_climatology.loc[iso_week]
    prediction = model.predict_one(make_features(forecast_history, weather_values))
    if prediction is None:
        prediction = float(forecast_history.iloc[-1])
    prediction = float(np.clip(prediction, 0, 1))  # filling level stays between 0 and 1
    forecast_rows.append({"date": forecast_week, "prediction": prediction})
    forecast_history.loc[forecast_week] = prediction
forecast_df = pd.DataFrame(forecast_rows)

# recent history (last 104 weeks) and the forecast, animated week by week
plot_history = training_series.tail(104)
dates, predictions = forecast_df["date"], forecast_df["prediction"]
week_labels = dates.dt.strftime("%Y-%m-%d").tolist()
frames = [go.Frame(name=label, traces=[1], data=[go.Scatter(x=dates.iloc[:k], y=predictions.iloc[:k])])
          for k, label in enumerate(week_labels, start=1)]  # frame k shows the first k forecast weeks


def animate(frame_names, duration):
    return [frame_names, {"frame": {"duration": duration, "redraw": False},
                          "transition": {"duration": 0}, "mode": "immediate"}]


fig = go.Figure([
    go.Scatter(x=plot_history.index, y=plot_history.values, mode="lines", name="Historical filling"),
    go.Scatter(x=dates.iloc[:1], y=predictions.iloc[:1], mode="lines+markers",
               name="Forecast", line={"dash": "dash"}),
], frames=frames)
fig.add_vline(x=forecast_date.timestamp() * 1000, line_dash="dot")
fig.update_layout(
    title=f"Reservoir filling forecast - {selected_type} area {selected_area}",
    xaxis_title="Date", yaxis_title="Filling level", yaxis_range=[0, 1],
    xaxis_range=[plot_history.index[0], dates.iloc[-1] + pd.Timedelta(weeks=1)],  # fixed during the animation
    hovermode="x unified", height=650,
    updatemenus=[{"type": "buttons", "direction": "left", "showactive": False,
                  "x": 0, "y": -0.15, "xanchor": "left", "yanchor": "top",
                  "buttons": [{"label": "▶ Play", "method": "animate", "args": animate(None, 300)},
                              {"label": "❚❚ Pause", "method": "animate", "args": animate([None], 0)}]}],
    sliders=[{"active": 0, "x": 0.2, "y": -0.1, "len": 0.8,
              "currentvalue": {"prefix": "Forecast week: "},
              "steps": [{"label": label, "method": "animate", "args": animate([label], 0)}
                        for label in week_labels]}],
)
st.plotly_chart(fig, use_container_width=True)

# forecast summary
current_fill, final_fill = training_series.iloc[-1], forecast_df["prediction"].iloc[-1]
col1, col2, col3 = st.columns(3)
col1.metric("Current filling", f"{current_fill:.1%}")
col2.metric(f"Forecast after {forecast_horizon} weeks", f"{final_fill:.1%}")
col3.metric("Forecast change", f"{final_fill - current_fill:+.1%}")

st.caption(f"Model: River linear regression | Training history: {len(training_series)} weeks | "
           f"Forecast horizon: {forecast_horizon} weeks | Data sources: {', '.join(data_sources)}")
if use_weather:
    st.caption(f"Weather data is aggregated across {N_WEATHER_LOCATIONS} sampled locations. "
               "Future weather values are estimated from historical "
               "weekly climatology for the selected region.")