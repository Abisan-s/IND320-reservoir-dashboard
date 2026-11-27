import streamlit as st


st.set_page_config(
    page_title="IND320 Reservoir Dashboard",
    page_icon="🏞️",
    layout="wide"
)


st.title("IND320 - Reservoir Dashboard💧⚡")

st.subheader("About the project")
st.write(
    "This dashboard was developed as part of the IND320 project at NMBU for the fall semester of 2026. "
    "It combines Norwegian reservoir, weather and electricity data for "
    "interactive exploration, anomaly detection, correlation analysis "
    "and reservoir forecasting."
)

st.write(
    "For more information about the code and implementation, feel free to check out the GitHub repository"
)
st.link_button(
    "View GitHub repository",
    "https://github.com/Abisan-s/IND320-reservoir-dashboard"
)

st.divider()

st.subheader("Information about the pages")

st.write(
    """
- **Overview:** Interactive map for reservoir filling, weather and electricity prices
- **Data:** Overview of reservoir data
- **Plots:** Interactive visualization of reservoir variables
- **ENTSO-E:** Electricity transfer data between Norway and neighbouring countries
- **Reservoir Analysis:** STL decomposition and spectrogram analysis
- **Weather Analysis:** SATV / SPC and LOF weather anomaly analysis
- **Correlation:** Sliding window correlation between weather and reservoir variables
- **Forecasting:** River machine learning forecast with selectable parameters and weather variables
"""
)

st.divider()

st.subheader("Data sources used in this project")
st.markdown(
    """
- **NVE Magasinstatistikk:** Reservoir filling levels and stored energy
- **Open-Meteo / ERA5:** Historical temperature and precipitation data
- **ENTSO-E:** Electricity prices and electricity transfer data
- **Norges Bank:** EUR/NOK and USD/NOK exchange rates used in the project notebook
"""
)

st.divider()

st.subheader("Limitations")
st.markdown(
    """
- Weather values represent regional averages based on sampled locations rather than every location in an area.
- The Streamlit app normally uses 100 weather locations selected from a fixed set of 1000 sampled locations per region.
- Open-Meteo has API usage limits. Weather data is therefore cached locally when possible to reduce repeated requests.
- Some historical weather periods may temporarily be unavailable if the Open-Meteo API limit has been reached
- The forecasting model is a relatively simple River linear regression model. Reservoir-only forecasting is used as the default because it performed better than the tested model with weather variables.
- Forecasts should be interpreted as model estimates rather than exact predictions of future reservoir filling.
"""
)

st.info(
    " ← Use the page menu on the left to explore the different pages and analyses."
)


st.sidebar.title("Navigation")
st.sidebar.write(
    "Use the menu above to navigate between the dashboard pages."
)

st.caption("Author: Abisan Sagayathasan")
st.caption("Last updated: 27.11.2026")