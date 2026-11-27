import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
from plotly.subplots import make_subplots
from scipy.signal import spectrogram
from statsmodels.tsa.seasonal import STL

st.title("Reservoir analysis")
st.write("This page contains time series analysis of the reservoir "
         "filling level using STL decomposition and a spectrogram.")

AREA_TYPES = ["NO", "EL", "VASS"]
COLUMN_NAMES = {  # Norwegian API column names -> English names
    "dato_Id": "date", "omrType": "area_type", "omrnr": "area_number",
    "iso_aar": "year", "iso_uke": "week", "fyllingsgrad": "fill_level",
    "kapasitet_TWh": "capacity_TWh", "fylling_TWh": "stored_energy_TWh",
    "neste_Publiseringsdato": "next_publication_date",
    "fyllingsgrad_forrige_uke": "fill_level_previous_week",
    "endring_fyllingsgrad": "change_in_fill_level",
}


@st.cache_data
def load_reservoir_data():
    """Loads the reservoir data from NVE."""
    url = "https://biapi.nve.no/magasinstatistikk/api/Magasinstatistikk/HentOffentligData"
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    df = pd.DataFrame(response.json()).rename(columns=COLUMN_NAMES)
    df["date"] = pd.to_datetime(df["date"])
    return df


try:
    reservoir_df = load_reservoir_data()
except requests.RequestException as error:
    st.error(f"Could not download reservoir data: {error}")
    st.stop()

# uses the area selected on the overview page as default
default_type = st.session_state.get("selected_area_type", "NO")
if default_type not in AREA_TYPES:
    default_type = "NO"
selected_type = st.radio("Select area type", AREA_TYPES, horizontal=True,
                         index=AREA_TYPES.index(default_type), key="reservoir_analysis_type")

type_data = reservoir_df[reservoir_df["area_type"] == selected_type]
available_areas = sorted(type_data["area_number"].unique())
default_area = st.session_state.get("selected_area_number", available_areas[0])
if default_area not in available_areas:
    default_area = available_areas[0]
selected_area = st.selectbox("Select reservoir area", available_areas,
                             index=available_areas.index(default_area), key="reservoir_analysis_area")

area_label = f"{selected_type} area {selected_area}"

# weekly time series for the selected area
reservoir_series = (type_data.loc[type_data["area_number"] == selected_area, ["date", "fill_level"]]
                    .dropna().groupby("date")["fill_level"].mean()
                    .sort_index().asfreq("7D").interpolate())
if reservoir_series.empty:
    st.error("No reservoir data was found for the selected area.")
    st.stop()

stl_tab, spectrogram_tab = st.tabs(["STL decomposition", "Spectrogram"])

with stl_tab:
    st.subheader("STL decomposition")
    st.write("STL separates the reservoir filling level into "
             "trend, seasonal variation and residual variation.")

    seasonal_smoother = st.slider("Seasonal smoother", min_value=7, max_value=51, value=13, step=2)
    trend_smoother = st.slider("Trend smoother", min_value=53, max_value=151, value=53, step=2)
    robust = st.checkbox("Use robust STL", value=True)

    stl_result = STL(reservoir_series, period=52, seasonal=seasonal_smoother,
                     trend=trend_smoother, robust=robust).fit()

    components = [("Observed", reservoir_series, "lines"), ("Trend", stl_result.trend, "lines"),
                  ("Seasonal", stl_result.seasonal, "lines"), ("Residual", stl_result.resid, "markers")]
    stl_fig = make_subplots(rows=4, cols=1, shared_xaxes=True, vertical_spacing=0.05,
                            subplot_titles=[name for name, _, _ in components])
    for row, (name, series, mode) in enumerate(components, start=1):
        stl_fig.add_trace(go.Scatter(x=series.index, y=series.values, mode=mode, name=name), row=row, col=1)
    stl_fig.update_layout(title=f"STL decomposition - {area_label}", height=800,
                          hovermode="x unified", showlegend=False)
    stl_fig.update_xaxes(title_text="Date", row=4, col=1)
    stl_fig.update_yaxes(title_text="Filling level", row=1, col=1)
    st.plotly_chart(stl_fig, use_container_width=True)

    st.write(f"Seasonal smoother: **{seasonal_smoother}**  \n"
             f"Trend smoother: **{trend_smoother}**  \n"
             f"Robust decomposition: **{robust}**")

with spectrogram_tab:
    st.subheader("Spectrogram")
    st.write("The spectrogram shows how the frequency content "
             "of the reservoir filling level changes over time.")

    window_length = st.slider("Window length", min_value=32, max_value=256, value=128, step=16)
    max_overlap = window_length - 1
    overlap = st.slider("Window overlap", min_value=0, max_value=max_overlap,
                        value=min(64, max_overlap), step=1)

    frequencies, times, power = spectrogram(reservoir_series.to_numpy(), fs=1,
                                            nperseg=window_length, noverlap=overlap)
    # converts spectrogram positions (in weeks) into dates
    spectrogram_dates = reservoir_series.index[0] + pd.to_timedelta(times * 7, unit="D")

    spectrogram_fig = go.Figure(go.Heatmap(
        x=spectrogram_dates, y=frequencies, z=power, colorscale="Viridis", colorbar={"title": "Power"},
        hovertemplate="Date: %{x|%Y-%m-%d}<br>Frequency: %{y:.3f}<br>Power: %{z:.4f}<extra></extra>"))
    spectrogram_fig.update_layout(title=f"Spectrogram - {area_label}", xaxis_title="Date",
                                  yaxis_title="Frequency", height=550)
    st.plotly_chart(spectrogram_fig, use_container_width=True)

    st.write(f"Window length: **{window_length}**  \n"
             f"Window overlap: **{overlap}**")