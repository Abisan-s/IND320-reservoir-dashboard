# IND320 Reservoir Dashboard

This repository contains my project work for the course IND320 for the fall semester 2026

The project is developed through several parts and combines data collection, data processing, databases, analysis and visualization.

Lastly updated: 27.11.2026

## Project structure

- `app.py` - main Streamlit application
- `pages/` - the Streamlit pages
- `notebooks/` - Jupyter notebooks for the different project parts
- `data/` - local data files used in the project
- `requirements.txt` - Python dependencies

## Project parts

### Part 1

Initial reservoir dashboard using reservoir statistics data and Streamlit.

### Part 2

Extended the project with:

- NVE Magasinstatistikk API
- ENTSO-E API
- Cassandra
- Apache Spark
- MongoDB
- Cross-border electricity transfer visualizations

### Part 3

Added weather and time series analysis using NVE and Open-Meteo data.
The project includes SPC precipitation outlier detection,
LOF temperature anomaly detection, STL decomposition and spectrogram analysis.
The Streamlit app was extended with interactive reservoir analysis and weather Analysis pages.

### Part 4

Part 4 extends the dashboard with an interactive map, weather analysis, correlation analysis and reservoir forecasting.

### New features

- Interactive map for NO, EL and VASS areas
- Reservoir filling, temperature, precipitation and electricity price
- Shared weather cache using Parquet files
- 100 sampled weather locations used from 1000 fixed locations per region
- SATV / SPC and LOF analysis for temperature and precipitation
- Sliding Window Correlation with selectable lag and window length
- River-based reservoir forecasting with selectable history, horizon, lags and optional weather variables
- Interactive Plotly visualisations and forecast animation

### Data sources

- NVE Magasinstatistikk
- Open-Meteo / ERA5
- ENTSO-E
- Norges Bank

The weather data is cached locally to reduce repeated API requests and waiting time.

## Streamlit application

The project includes an interactive Streamlit dashboard where reservoir data, electricity transfer data and later weather analysis can be explored.
Link to the application: https://ind320-reservoir-dashboard-ogxrr3mcdcp4x3bijhecfy.streamlit.app/

## Author

Abisan Sagayathasan
