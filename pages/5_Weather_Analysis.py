import streamlit as st
import pandas as pd
import numpy as np
import geopandas as gpd
import matplotlib.pyplot as plt
import requests

from shapely.geometry import Point
from scipy.fft import dct, idct
from sklearn.neighbors import LocalOutlierFactor


st.title("Weather analysis")

st.write(
    "This page analyses historical weather data from Open-Meteo "
    "using SPC outlier detection for precipitation and LOF "
    "anomaly detection for temperature."
)


#number of locations stored for each region and used for weather analysis
N_SAMPLED_LOCATIONS = 1000
N_WEATHER_LOCATIONS = 100


#creates random points inside a geographic area
def sample_random_points(geometry, n=1000, seed=42):

    rng = np.random.default_rng(seed)
    min_x, min_y, max_x, max_y = geometry.bounds

    points = []

    while len(points) < n:

        point = Point(
            rng.uniform(min_x, max_x),
            rng.uniform(min_y, max_y)
        )

        if geometry.contains(point):
            points.append(point)

    return points


#loads and creates sampled locations for all weather regions
@st.cache_data
def load_sampled_locations():

    electricity_areas = gpd.read_file(
        "data/shapefiles/electricity_areas/Budområder.shp"
    ).to_crs(epsg=4326)

    nve_regions = gpd.read_file(
        "data/shapefiles/nve_regions/NVE_Region.shp",
        encoding="utf-8"
    ).to_crs(epsg=4326)


    #creates the geographic regions used in the app
    regions = {
        f"NO {i}": electricity_areas[
            electricity_areas["budomr"] == f"NO {i}"
        ].geometry.union_all()
        for i in range(1, 6)
    }

    regions["Norway"] = electricity_areas.geometry.union_all()

    regions["East"] = nve_regions[
        nve_regions["REGION"].isin(["RS", "RØ"])
    ].geometry.union_all()

    regions["West"] = nve_regions[
        nve_regions["REGION"] == "RV"
    ].geometry.union_all()

    regions["North"] = nve_regions[
        nve_regions["REGION"].isin(["RM", "RN"])
    ].geometry.union_all()


    #samples locations inside each region
    location_frames = []

    for region_name, geometry in regions.items():

        points = sample_random_points(
            geometry,
            n=N_SAMPLED_LOCATIONS,
            seed=42
        )

        location_frames.append(
            pd.DataFrame({
                "region": region_name,
                "latitude": [point.y for point in points],
                "longitude": [point.x for point in points]
            })
        )

    return pd.concat(
        location_frames,
        ignore_index=True
    )


sampled_locations = load_sampled_locations()


#loads the Magasinstatistikk areas
@st.cache_data
def load_reservoir_areas():

    url = (
        "https://biapi.nve.no/magasinstatistikk/"
        "api/Magasinstatistikk/HentOffentligData"
    )

    response = requests.get(
        url,
        timeout=30
    )

    response.raise_for_status()

    df = pd.DataFrame(
        response.json()
    )

    return df.rename(columns={
        "omrType": "area_type",
        "omrnr": "area_number"
    })


reservoir_areas = load_reservoir_areas()


#connects Magasinstatistikk areas to weather regions
def get_weather_region(area_type, area_number):

    if area_type == "EL":
        return f"NO {int(area_number)}"

    if area_type == "VASS":
        return {
            1: "East",
            2: "West",
            3: "North"
        }.get(int(area_number))

    if area_type == "NO":
        return "Norway"

    return None


#downloads ERA5 data for 100 sampled locations and calculates the regional mean
@st.cache_data
def get_weather_data(
    area_type,
    area_number,
    start_date,
    end_date
):

    region = get_weather_region(
        area_type,
        area_number
    )

    region_locations = sampled_locations[
        sampled_locations["region"] == region
    ]

    if region_locations.empty:
        return pd.DataFrame(), pd.DataFrame()


    #selects 100 locations across the region
    used_locations = region_locations.sample(
        n=min(
            N_WEATHER_LOCATIONS,
            len(region_locations)
        ),
        random_state=42
    ).reset_index(drop=True)


    #Open-Meteo supports multiple coordinates in one request
    params = {
        "latitude": ",".join(
            used_locations["latitude"].astype(str)
        ),
        "longitude": ",".join(
            used_locations["longitude"].astype(str)
        ),
        "start_date": str(start_date),
        "end_date": str(end_date),
        "hourly": "temperature_2m,precipitation",
        "models": "era5",
        "timezone": "UTC"
    }

    response = requests.get(
        "https://archive-api.open-meteo.com/v1/archive",
        params=params,
        timeout=180
    )

    response.raise_for_status()

    weather_json = response.json()

    #multiple locations give a list of responses
    if isinstance(weather_json, dict):
        weather_json = [weather_json]


    weather_frames = []

    for location_data in weather_json:

        if "hourly" in location_data:
            weather_frames.append(
                pd.DataFrame(
                    location_data["hourly"]
                )
            )


    if not weather_frames:
        return pd.DataFrame(), used_locations


    #combines all locations and calculates the average for each hour
    weather_df = pd.concat(
        weather_frames,
        ignore_index=True
    )

    weather_df = (
        weather_df
        .groupby("time", as_index=False)[
            ["temperature_2m", "precipitation"]
        ]
        .mean()
    )

    weather_df["time"] = pd.to_datetime(
        weather_df["time"]
    )

    weather_df["region"] = region

    return weather_df, used_locations


#area selection
selected_type = st.radio(
    "Select area type",
    ["NO", "EL", "VASS"],
    horizontal=True,
    index=1
)

type_data = reservoir_areas[
    reservoir_areas["area_type"] == selected_type
]

available_areas = sorted(
    type_data["area_number"].unique()
)

selected_area = st.selectbox(
    "Select reservoir area",
    available_areas
)

selected_region = get_weather_region(
    selected_type,
    selected_area
)

st.caption(
    f"Weather region used: {selected_region}"
)


#time period
start_date = st.date_input(
    "Start date",
    value=pd.Timestamp("2024-01-01").date()
)

end_date = st.date_input(
    "End date",
    value=pd.Timestamp("2024-12-31").date()
)

if start_date > end_date:
    st.error(
        "The start date must be before the end date."
    )
    st.stop()


#downloads weather data
try:

    with st.spinner(
        f"Downloading weather data from {N_WEATHER_LOCATIONS} sampled locations..."
    ):

        weather_df, used_locations = get_weather_data(
            selected_type,
            selected_area,
            start_date,
            end_date
        )

except requests.RequestException as error:

    st.error(
        f"Could not download Open-Meteo data: {error}"
    )

    st.stop()


if weather_df.empty:

    st.error(
        "No weather data was found."
    )

    st.stop()


st.success(
    f"Weather data averaged across {len(used_locations)} sampled locations."
)


#shows the locations used in the analysis
with st.expander("Sampled weather locations"):

    st.write(
        f"{len(used_locations)} locations are used to represent "
        f"the {selected_region} region."
    )

    st.map(
        used_locations,
        latitude="latitude",
        longitude="longitude"
    )


#analysis tabs
spc_tab, lof_tab = st.tabs(
    [
        "Outlier / SPC",
        "Anomaly / LOF"
    ]
)


#SPC precipitation analysis
with spc_tab:

    st.subheader(
        "Precipitation outlier analysis"
    )

    st.write(
        "The precipitation data is averaged across the sampled "
        "locations and filtered using the discrete cosine transform "
        "(DCT) before SPC boundaries are calculated."
    )


    daily_precipitation = (
        weather_df
        .set_index("time")["precipitation"]
        .resample("D")
        .mean()
        .reset_index()
    )


    cutoff = st.slider(
        "DCT frequency cutoff",
        1,
        50,
        10
    )

    n_std = st.slider(
        "Number of robust standard deviations",
        1.0,
        5.0,
        3.0,
        0.5
    )


    precipitation_values = daily_precipitation[
        "precipitation"
    ].to_numpy()


    #DCT high pass filter
    precipitation_dct = dct(
        precipitation_values,
        norm="ortho"
    )

    filtered_dct = precipitation_dct.copy()
    filtered_dct[:cutoff] = 0

    satv = idct(
        filtered_dct,
        norm="ortho"
    )

    daily_precipitation["SATV"] = satv


    #robust SPC statistics
    satv_median = np.median(satv)

    mad = np.median(
        np.abs(
            satv - satv_median
        )
    )

    robust_std = 1.4826 * mad

    lower_boundary = (
        satv_median
        - n_std * robust_std
    )

    upper_boundary = (
        satv_median
        + n_std * robust_std
    )


    daily_precipitation["outlier"] = (
        (satv < lower_boundary)
        |
        (satv > upper_boundary)
    )


    center_line = (
        daily_precipitation["precipitation"]
        - satv
    )

    upper_curve = center_line + upper_boundary
    lower_curve = center_line + lower_boundary

    outliers = daily_precipitation[
        daily_precipitation["outlier"]
    ]


    #SPC plot
    fig1, ax1 = plt.subplots(
        figsize=(12, 5)
    )

    ax1.plot(
        daily_precipitation["time"],
        daily_precipitation["precipitation"],
        label="Average precipitation"
    )

    ax1.plot(
        daily_precipitation["time"],
        upper_curve,
        "--",
        label="Upper SPC boundary"
    )

    ax1.plot(
        daily_precipitation["time"],
        lower_curve,
        "--",
        label="Lower SPC boundary"
    )

    ax1.scatter(
        outliers["time"],
        outliers["precipitation"],
        label="Outliers",
        zorder=3
    )

    ax1.set_title(
        f"Precipitation SPC Analysis - {selected_region}"
    )

    ax1.set_xlabel("Date")
    ax1.set_ylabel("Precipitation (mm)")
    ax1.legend()
    ax1.grid(True)

    st.pyplot(fig1)


    st.write(
        f"Sampled locations: **{len(used_locations)}**  \n"
        f"Detected outliers: **{len(outliers)}**  \n"
        f"DCT cutoff: **{cutoff}**  \n"
        f"Robust standard deviations: **{n_std}**"
    )


#LOF temperature analysis
with lof_tab:

    st.subheader(
        "Temperature anomaly analysis"
    )

    st.write(
        "Local Outlier Factor is used to detect unusual regional "
        "temperature values compared with nearby observations."
    )


    daily_temperature = (
        weather_df
        .set_index("time")["temperature_2m"]
        .resample("D")
        .mean()
        .reset_index()
    )


    outlier_proportion = st.slider(
        "Proportion of anomalies",
        min_value=0.01,
        max_value=0.10,
        value=0.01,
        step=0.01,
        format="%.2f"
    )


    temperature_values = (
        daily_temperature["temperature_2m"]
        .to_numpy()
        .reshape(-1, 1)
    )


    lof = LocalOutlierFactor(
        contamination=outlier_proportion
    )

    daily_temperature["anomaly"] = (
        lof.fit_predict(
            temperature_values
        ) == -1
    )

    anomalies = daily_temperature[
        daily_temperature["anomaly"]
    ]


    #LOF plot
    fig2, ax2 = plt.subplots(
        figsize=(12, 5)
    )

    ax2.plot(
        daily_temperature["time"],
        daily_temperature["temperature_2m"],
        label="Average temperature"
    )

    ax2.scatter(
        anomalies["time"],
        anomalies["temperature_2m"],
        label="LOF anomalies",
        zorder=3
    )

    ax2.set_title(
        f"Temperature LOF Analysis - {selected_region}"
    )

    ax2.set_xlabel("Date")
    ax2.set_ylabel("Temperature (°C)")
    ax2.legend()
    ax2.grid(True)

    st.pyplot(fig2)


    st.write(
        f"Sampled locations: **{len(used_locations)}**  \n"
        f"Detected anomalies: **{len(anomalies)}**  \n"
        f"Outlier proportion: **{outlier_proportion:.2%}**"
    )


#data source information
with st.expander("Data source"):

    st.write(
        "Historical hourly weather data is retrieved from the "
        "Open-Meteo Historical Weather API using the ERA5 model. "
        f"The analysis averages weather data from "
        f"{len(used_locations)} sampled locations across the "
        f"selected region."
    )