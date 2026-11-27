import time
from functools import lru_cache
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import requests
from shapely.geometry import Point

#paths
PROJECT_ROOT = Path(__file__).resolve().parents[1]
WEATHER_DIR = PROJECT_ROOT / "data" / "weather"
SHAPEFILE_DIR = PROJECT_ROOT / "data" / "shapefiles"
ELECTRICITY_SHAPEFILE = SHAPEFILE_DIR / "electricity_areas" / "Budområder.shp"
NVE_SHAPEFILE = SHAPEFILE_DIR / "nve_regions" / "NVE_Region.shp"
SAMPLED_LOCATIONS_FILE = WEATHER_DIR / "sampled_locations.parquet"

# Open-Meteo settings
OPEN_METEO_URL = "https://archive-api.open-meteo.com/v1/archive"
N_SAMPLED_LOCATIONS = 1000
DEFAULT_WEATHER_LOCATIONS = 100  # locations used when calculating regional weather
DEFAULT_BATCH_SIZE = 25          # coordinates sent in one API request
DATE_CHUNK_DAYS = 365            # large periods are split into smaller date ranges

NVE_REGIONS = {"East": ["RS", "RØ"], "West": ["RV"], "North": ["RM", "RN"]}
VASS_NAMES = {1: "East", 2: "West", 3: "North"}
API_COLUMNS = {"time": "date", "temperature_2m_mean": "temperature", "precipitation_sum": "precipitation"}


def get_weather_region(area_type, area_number):
    """Connects a Magasinstatistikk area to a weather region."""
    area_number = int(area_number)
    if area_type == "EL":
        return f"NO {area_number}"
    if area_type == "VASS":
        return VASS_NAMES.get(area_number)
    return "Norway" if area_type == "NO" else None


@lru_cache(maxsize=1)
def load_region_geometries():
    """Loads the geographic weather regions."""
    el = gpd.read_file(ELECTRICITY_SHAPEFILE).to_crs(epsg=4326)
    nve = gpd.read_file(NVE_SHAPEFILE, encoding="utf-8").to_crs(epsg=4326)
    regions = {f"NO {i}": el[el["budomr"] == f"NO {i}"].geometry.union_all() for i in range(1, 6)}
    regions["Norway"] = el.geometry.union_all()
    regions.update({name: nve[nve["REGION"].isin(codes)].geometry.union_all()
                    for name, codes in NVE_REGIONS.items()})
    return regions


def sample_random_points(geometry, n=1000, seed=42):
    """Creates random points inside a geographic area."""
    rng = np.random.default_rng(seed)
    min_x, min_y, max_x, max_y = geometry.bounds
    points = []
    while len(points) < n:
        point = Point(rng.uniform(min_x, max_x), rng.uniform(min_y, max_y))
        if geometry.contains(point):
            points.append(point)
    return points


def create_sampled_locations(n_per_region=N_SAMPLED_LOCATIONS):
    """Creates fixed sampled locations for every weather region and saves them locally."""
    WEATHER_DIR.mkdir(parents=True, exist_ok=True)
    frames = []
    for number, (region_name, geometry) in enumerate(load_region_geometries().items()):
        points = sample_random_points(geometry, n=n_per_region, seed=42 + number)
        frames.append(pd.DataFrame({"region": region_name,
                                    "latitude": [p.y for p in points],
                                    "longitude": [p.x for p in points]}))
    sampled_locations = pd.concat(frames, ignore_index=True)
    sampled_locations.to_parquet(SAMPLED_LOCATIONS_FILE, index=False)
    return sampled_locations


def load_sampled_locations():
    """Loads the fixed sampled locations, creating them if the file does not exist."""
    if SAMPLED_LOCATIONS_FILE.exists():
        return pd.read_parquet(SAMPLED_LOCATIONS_FILE)
    return create_sampled_locations()


def weather_cache_path(area_type, area_number, n_locations):
    """Returns the local cache file for one area."""
    WEATHER_DIR.mkdir(parents=True, exist_ok=True)
    return WEATHER_DIR / f"{area_type}_{int(area_number)}_{n_locations}_locations.parquet"


def _dedupe_by_date(df):
    """Sorts by date and keeps the newest row for each date."""
    return df.sort_values("date").drop_duplicates(subset="date", keep="last").reset_index(drop=True)


def load_cached_weather(area_type, area_number, n_locations=DEFAULT_WEATHER_LOCATIONS):
    """Loads weather data already stored locally."""
    cache_file = weather_cache_path(area_type, area_number, n_locations)
    if not cache_file.exists():
        return pd.DataFrame()
    df = pd.read_parquet(cache_file)
    df["date"] = pd.to_datetime(df["date"])
    return _dedupe_by_date(df)


def save_weather_cache(df, area_type, area_number, n_locations):
    """Saves regional weather data locally."""
    if df.empty:
        return
    _dedupe_by_date(df).to_parquet(weather_cache_path(area_type, area_number, n_locations), index=False)


def request_weather_batch(locations, start_date, end_date):
    """Downloads one batch of locations from Open-Meteo."""
    params = {
        "latitude": ",".join(locations["latitude"].astype(str)),
        "longitude": ",".join(locations["longitude"].astype(str)),
        "start_date": str(pd.Timestamp(start_date).date()),
        "end_date": str(pd.Timestamp(end_date).date()),
        "daily": "temperature_2m_mean,precipitation_sum", "models": "era5", "timezone": "UTC",
    }
    response = requests.get(OPEN_METEO_URL, params=params, timeout=180)
    if response.status_code == 429:
        raise RuntimeError("Open-Meteo daily API limit reached. "
                           "Use the already cached data or try again later.")
    response.raise_for_status()
    data = response.json()

    frames = []
    for location in (data if isinstance(data, list) else [data]):
        if "daily" not in location:
            continue
        daily = pd.DataFrame(location["daily"])
        if daily.empty:
            continue
        daily = daily.rename(columns=API_COLUMNS)
        daily["date"] = pd.to_datetime(daily["date"])
        for column in ["temperature", "precipitation"]:
            daily[column] = pd.to_numeric(daily[column], errors="coerce")
        frames.append(daily[["date", "temperature", "precipitation"]])
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def download_weather_period(locations, start_date, end_date, batch_size=DEFAULT_BATCH_SIZE):
    """Downloads weather for all locations, split into API batches, and returns the regional mean."""
    frames = []
    for start_index in range(0, len(locations), batch_size):
        batch_data = request_weather_batch(locations.iloc[start_index:start_index + batch_size],
                                           start_date, end_date)
        if not batch_data.empty:
            frames.append(batch_data)
        time.sleep(0.1)  # small pause between API requests
    if not frames:
        return pd.DataFrame()
    # regional mean across all sampled locations
    return pd.concat(frames, ignore_index=True).groupby("date", as_index=False).agg(
        temperature=("temperature", "mean"), precipitation=("precipitation", "mean"))


def split_date_range(start_date, end_date, chunk_days=DATE_CHUNK_DAYS):
    """Splits a large date range into smaller periods."""
    current_start, end_date = pd.Timestamp(start_date), pd.Timestamp(end_date)
    periods = []
    while current_start <= end_date:
        current_end = min(current_start + pd.Timedelta(days=chunk_days - 1), end_date)
        periods.append((current_start, current_end))
        current_start = current_end + pd.Timedelta(days=1)
    return periods


def download_weather_data(area_type, area_number, start_date, end_date,
                          n_locations=DEFAULT_WEATHER_LOCATIONS, batch_size=DEFAULT_BATCH_SIZE):
    """Downloads regional weather data and saves each completed date chunk locally.
    Existing cached data is kept."""
    region = get_weather_region(area_type, area_number)
    if region is None:
        raise ValueError(f"Unknown weather region for {area_type} {area_number}")

    sampled_locations = load_sampled_locations()
    region_locations = sampled_locations[sampled_locations["region"] == region]
    if region_locations.empty:
        raise ValueError(f"No sampled locations found for region {region}.")
    used_locations = region_locations.sample(
        n=min(n_locations, len(region_locations)), random_state=42).reset_index(drop=True)

    cached = load_cached_weather(area_type, area_number, n_locations)
    for period_start, period_end in split_date_range(start_date, end_date):
        # skip date chunks that are already cached
        if not cached.empty:
            cached_days = cached["date"].between(period_start, period_end).sum()
            if cached_days >= (period_end - period_start).days + 1:
                continue
        period_data = download_weather_period(used_locations, period_start, period_end, batch_size=batch_size)
        if period_data.empty:
            continue
        cached = pd.concat([cached, period_data], ignore_index=True)
        save_weather_cache(cached, area_type, area_number, n_locations)  # save after every chunk

    return load_cached_weather(area_type, area_number, n_locations)


def load_weather_data(area_type, area_number, start_date, end_date,
                      n_locations=DEFAULT_WEATHER_LOCATIONS, batch_size=DEFAULT_BATCH_SIZE,
                      allow_download=True):
    """Main function used by the Streamlit pages.
    Local data is used first; Open-Meteo is only called when requested dates are missing from the cache."""
    start_date, end_date = pd.Timestamp(start_date), pd.Timestamp(end_date)
    cached = load_cached_weather(area_type, area_number, n_locations)
    
    expected_days = (end_date - start_date).days + 1

    if cached.empty:
        cached_days = 0
    else:
        cached_days = (
            cached["date"]
            .between(start_date, end_date)
            .sum()
        )
    
    cache_complete = cached_days >= expected_days

    if not cache_complete and allow_download:
        cached = download_weather_data(area_type, area_number, start_date, end_date,
                                       n_locations=n_locations, batch_size=batch_size)
    if cached.empty:
        return pd.DataFrame()
    return cached[cached["date"].between(start_date, end_date)].reset_index(drop=True)


def load_weekly_weather(area_type, area_number, start_date, end_date,
                        n_locations=DEFAULT_WEATHER_LOCATIONS, batch_size=DEFAULT_BATCH_SIZE,
                        allow_download=True):
    """Loads regional weather and aggregates it to weeks."""
    daily = load_weather_data(area_type, area_number, start_date, end_date, n_locations=n_locations,
                              batch_size=batch_size, allow_download=allow_download)
    if daily.empty:
        return pd.DataFrame()
    return (daily.set_index("date").resample("W-SUN")
            .agg(temperature=("temperature", "mean"), precipitation=("precipitation", "sum"))
            .reset_index())