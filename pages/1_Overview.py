import json
import os
import xml.etree.ElementTree as ET

import geopandas as gpd
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
from dotenv import load_dotenv

from utils.weather import load_weather_data

load_dotenv()

st.title("Overview")
st.write("Select an area type, area, property and week. "
         "The selected area is stored and can be reused on other pages.")

AREA_COLUMNS = ["area_type", "area_number", "area_name", "geometry"]
VASS_REGIONS = {1: ("East", ["RS", "RØ"]), 2: ("West", ["RV"]), 3: ("North", ["RM", "RN"])}
ENTSOE_DOMAINS = {1: "10YNO-1--------2", 2: "10YNO-2--------T", 3: "10YNO-3--------J",
                  4: "10YNO-4--------9", 5: "10Y1001A1001A48H"}  # ENTSO-E bidding zones NO1-NO5
N_WEATHER_LOCATIONS = 100

# How each property is shown. "range" is a fixed colour range; otherwise the range comes
# from the data and is widened by "pad" when every area has the same value.
WEATHER_EMPTY = "No weather data was found for this period."
PROPERTIES = {
    "Reservoir filling": {"fmt": "{:.1%}", "colorscale": "Viridis", "range": (0, 1),
                          "colorbar": {"title": "Filling level", "tickformat": ".0%"}},
    "Temperature": {"fmt": "{:.1f} °C", "colorscale": "RdBu_r", "pad": 0.1, "empty": WEATHER_EMPTY,
                    "colorbar": {"title": "Temperature °C"}},
    "Precipitation": {"fmt": "{:.1f} mm", "colorscale": "Blues", "pad": 0.1, "empty": WEATHER_EMPTY,
                      "colorbar": {"title": "Precipitation mm"}},
    "Electricity price": {"fmt": "{:.2f} EUR/MWh", "colorscale": "YlOrRd", "pad": 1,
                          "empty": "No electricity price values were found.",
                          "colorbar": {"title": "EUR/MWh"}},
}


@st.cache_data
def load_map_areas():
    """Loads the shapefiles and prepares the three area types."""
    el = gpd.read_file("data/shapefiles/electricity_areas/Budområder.shp").to_crs(epsg=4326)
    nve = gpd.read_file("data/shapefiles/nve_regions/NVE_Region.shp", encoding="utf-8").to_crs(epsg=4326)

    el["area_type"] = "EL"
    el["area_number"] = el["budomr"].str.extract(r"(\d+)").astype(int)
    el["area_name"] = "EL " + el["area_number"].astype(str)

    norway = gpd.GeoDataFrame({"area_type": ["NO"], "area_number": [0], "area_name": ["Norway"],
                               "geometry": [el.geometry.union_all()]}, crs="EPSG:4326")
    vass = gpd.GeoDataFrame([
        {"area_type": "VASS", "area_number": number, "area_name": name,
         "geometry": nve[nve["REGION"].isin(codes)].geometry.union_all()}
        for number, (name, codes) in VASS_REGIONS.items()
    ], crs="EPSG:4326")
    return {"NO": norway, "EL": el[AREA_COLUMNS], "VASS": vass}


@st.cache_data
def load_reservoir_data():
    """Loads reservoir filling data from NVE."""
    url = "https://biapi.nve.no/magasinstatistikk/api/Magasinstatistikk/HentOffentligData"
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    df = pd.DataFrame(response.json()).rename(columns={
        "dato_Id": "date", "omrType": "area_type", "omrnr": "area_number", "fyllingsgrad": "fill_level"})
    df["date"] = pd.to_datetime(df["date"])
    return df


def load_map_weather(area_type, selected_date):
    """Loads weekly regional weather for every area from the shared local weather cache."""
    end_date = pd.Timestamp(selected_date)
    start_date = end_date - pd.Timedelta(days=6)
    rows = []
    for area_number in sorted(area_maps[area_type]["area_number"].unique()):
        weather = load_weather_data(area_type, int(area_number), start_date, end_date,
                                    n_locations=N_WEATHER_LOCATIONS)
        if not weather.empty:
            rows.append({"area_number": int(area_number),
                         "temperature": weather["temperature"].mean(),
                         "precipitation": weather["precipitation"].sum()})
    return pd.DataFrame(rows)


def get_entsoe_token():
    """Gets the ENTSO-E token from Streamlit secrets, falling back to the local .env."""
    try:
        if "ENTSOE_TOKEN" in st.secrets:
            return st.secrets["ENTSOE_TOKEN"]
    except Exception:
        pass
    return os.getenv("ENTSOE_TOKEN")


@st.cache_data
def load_electricity_prices(selected_date_string):
    """Downloads the weekly mean day-ahead price for NO1-NO5."""
    token = get_entsoe_token()
    if not token:
        return pd.DataFrame()
    selected = pd.Timestamp(selected_date_string)
    period = {"periodStart": (selected - pd.Timedelta(days=6)).strftime("%Y%m%d0000"),
              "periodEnd": (selected + pd.Timedelta(days=1)).strftime("%Y%m%d0000")}  # end is exclusive
    rows = []
    for area_number, domain in ENTSOE_DOMAINS.items():
        params = {"securityToken": token, "documentType": "A44", "in_Domain": domain,
                  "out_Domain": domain, "contract_MarketAgreement.type": "A01", **period}
        try:
            response = requests.get("https://web-api.tp.entsoe.eu/api", params=params, timeout=90)
            if response.status_code != 200:
                continue
            prices = [float(e.text) for e in ET.fromstring(response.content).findall(".//{*}price.amount")
                      if e.text is not None]
        except (requests.RequestException, ET.ParseError, ValueError):
            continue
        if prices:
            rows.append({"area_number": area_number, "electricity_price": np.mean(prices)})
    return pd.DataFrame(rows)


try:
    area_maps = load_map_areas()
    reservoir_df = load_reservoir_data()
except Exception as error:
    st.error(f"Could not load map or reservoir data: {error}")
    st.stop()

# global session state, shared with other pages
st.session_state.setdefault("selected_area_type", "EL")
st.session_state.setdefault("selected_area_number", 1)

selected_type = st.radio("Select area type", ["NO", "EL", "VASS"], horizontal=True, key="selected_area_type")
current_map = area_maps[selected_type].copy()
available_areas = sorted(current_map["area_number"].unique())

if st.session_state.selected_area_number not in available_areas:  # area type was changed
    st.session_state.selected_area_number = available_areas[0]

selected_area = st.selectbox("Select area", available_areas,
                             index=available_areas.index(st.session_state.selected_area_number))
st.session_state.selected_area_number = selected_area

# electricity prices only exist for EL bidding zones
property_options = [p for p in PROPERTIES if p != "Electricity price" or selected_type == "EL"]
selected_property = st.selectbox("Colour areas by", property_options)
prop = PROPERTIES[selected_property]

reservoir_type_data = reservoir_df[reservoir_df["area_type"] == selected_type]
available_dates = sorted(reservoir_type_data["date"].dropna().unique())
selected_date = pd.Timestamp(st.select_slider(
    "Select week", options=available_dates, value=available_dates[-1],
    format_func=lambda date: pd.Timestamp(date).strftime("%Y-%m-%d")))
st.session_state.selected_map_date = selected_date  # stored for other pages

# fetch the values for the selected property
if selected_property == "Reservoir filling":
    week_data = reservoir_type_data[reservoir_type_data["date"] == selected_date]
    values = week_data.groupby("area_number", as_index=False)["fill_level"].mean()
    value_column = "fill_level"
elif selected_property in ("Temperature", "Precipitation"):
    try:
        with st.spinner("Loading regional weather data..."):
            values = load_map_weather(selected_type, selected_date)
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
    value_column = selected_property.lower()
else:
    with st.spinner("Downloading ENTSO-E day-ahead prices..."):
        values = load_electricity_prices(str(selected_date.date()))
    if values.empty:
        st.error("No ENTSO-E price data was found. Check that the ENTSOE_TOKEN is available "
                 "and that the selected week has price data.")
        st.stop()
    value_column = "electricity_price"

if values.empty:
    st.error(prop.get("empty", "No data was found."))
    st.stop()

current_map = current_map.merge(values[["area_number", value_column]].rename(columns={value_column: "map_value"}),
                                on="area_number", how="left")
current_map["display_value"] = current_map["map_value"].apply(
    lambda value: prop["fmt"].format(value) if pd.notna(value) else "No data")

# colour range
if "range" in prop:
    zmin, zmax = prop["range"]
else:
    valid_values = current_map["map_value"].dropna()
    if valid_values.empty:
        st.error(prop["empty"])
        st.stop()
    zmin, zmax = valid_values.min(), valid_values.max()
    if zmin == zmax:
        zmin, zmax = zmin - prop["pad"], zmax + prop["pad"]

# unique identifier for GeoJSON
current_map["area_id"] = current_map["area_type"] + "_" + current_map["area_number"].astype(str)
selected_map = current_map[current_map["area_number"] == selected_area]


def choropleth(gdf, **kwargs):
    return go.Choroplethmap(geojson=json.loads(gdf.to_json()), locations=gdf["area_id"],
                            featureidkey="properties.area_id", **kwargs)


fig = go.Figure([
    # colours areas according to the selected property
    choropleth(current_map, z=current_map["map_value"], zmin=zmin, zmax=zmax,
               colorscale=prop["colorscale"], colorbar=prop["colorbar"],
               marker_opacity=0.55, marker_line_width=1.5, marker_line_color="#333333",
               customdata=current_map[["area_number", "area_name", "display_value"]].values,
               hovertemplate=(
                   "<b>%{customdata[1]}</b><br>"
                   "Area number: %{customdata[0]}<br>"
                   f"{selected_property}: %{{customdata[2]}}<extra></extra>"
                )),
    # highlights the selected area
    choropleth(selected_map, z=[1] * len(selected_map), colorscale=[[0, "#ef4444"], [1, "#ef4444"]],
               marker_opacity=0.15, marker_line_width=4, marker_line_color="#ef4444",
               showscale=False, hoverinfo="skip"),
])

min_x, min_y, max_x, max_y = current_map.total_bounds
fig.update_layout(
    map={"style": "carto-positron", "center": {"lon": (min_x + max_x) / 2, "lat": (min_y + max_y) / 2},
         "zoom": 3.5},
    margin={"l": 0, "r": 0, "t": 10, "b": 0}, height=650, clickmode="event+select")

map_event = st.plotly_chart(fig, use_container_width=True, key="overview_area_map",
                            on_select="rerun", selection_mode="points")

# updates the selected area when a map polygon is clicked
if map_event.selection.points:
    clicked = current_map.loc[current_map["area_id"] == map_event.selection.points[0].get("location"),
                              "area_number"]
    if not clicked.empty and int(clicked.iloc[0]) != st.session_state.selected_area_number:
        st.session_state.selected_area_number = int(clicked.iloc[0])
        st.rerun()

st.success(f"Selected area: {selected_type} - {selected_map.iloc[0]['area_name']} | "
           f"Week: {selected_date.date()} | Property: {selected_property}")
st.caption(
    "Reservoir filling is retrieved from NVE Magasinstatistikk. "
    "Weather data uses ERA5 from Open-Meteo and is stored locally "
    f"after being aggregated across {N_WEATHER_LOCATIONS} sampled locations. "
    "Electricity prices use ENTSO-E day-ahead prices for NO1-NO5."
)