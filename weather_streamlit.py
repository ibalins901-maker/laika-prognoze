"""Interaktīva laika prognozes lietotne latviešu valodā."""

import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd
import streamlit as st


TIMEOUT_SECONDS = 20
USER_AGENT = "weather-streamlit/1.0 (weather forecast app)"


def get_json(url, params):
    """Iegūst JSON datus no API un saprotami paziņo par savienojuma kļūdām."""
    request = Request(
        f"{url}?{urlencode(params)}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)
    except HTTPError as error:
        raise RuntimeError(f"Datu serveris atgrieza kļūdu HTTP {error.code}.") from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError("Neizdevās pieslēgties datu serverim. Mēģini vēlreiz.") from error
    except json.JSONDecodeError as error:
        raise RuntimeError("Datu serveris atgrieza nederīgus datus.") from error


@st.cache_data(ttl=3600, show_spinner=False)
def find_location(city):
    """Atrod pilsētas koordinātas, izmantojot OpenStreetMap Nominatim."""
    results = get_json(
        "https://nominatim.openstreetmap.org/search",
        {"q": city, "format": "jsonv2", "limit": 1, "accept-language": "lv"},
    )
    if not results:
        raise ValueError(f'Pilsētu "{city}" neizdevās atrast. Pārbaudi nosaukumu.')
    place = results[0]
    return float(place["lat"]), float(place["lon"]), place.get("display_name", city)


@st.cache_data(ttl=1800, show_spinner=False)
def get_forecast(latitude, longitude, days):
    """Iegūst dienas temperatūru; ilgākai prognozei izmanto ECMWF sezonālo modeli."""
    if days <= 16:
        url = "https://api.open-meteo.com/v1/forecast"
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "daily": "temperature_2m_max,temperature_2m_min",
            "forecast_days": days,
            "timezone": "auto",
        }
        forecast_type = "Īstermiņa prognoze"
    else:
        url = "https://seasonal-api.open-meteo.com/v1/seasonal"
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "daily": "temperature_2m_max,temperature_2m_min",
            "forecast_days": days,
            "timezone": "auto",
        }
        forecast_type = "Ilgtermiņa ECMWF prognoze"

    response = get_json(url, params)
    try:
        daily = response["daily"]
        frame = pd.DataFrame(
            {
                "Datums": pd.to_datetime(daily["time"]),
                "Maksimālā temperatūra (°C)": daily["temperature_2m_max"],
                "Minimālā temperatūra (°C)": daily["temperature_2m_min"],
            }
        )
    except (KeyError, TypeError, ValueError) as error:
        raise RuntimeError("Prognozes datos trūkst temperatūras informācijas.") from error
    if frame.empty:
        raise RuntimeError("Prognozes serveris neatgrieza datus izvēlētajam periodam.")
    return frame, forecast_type


@st.cache_data(ttl=1800, show_spinner=False)
def get_water_temperature(latitude, longitude, days):
    """Iegūst jūras virsmas temperatūru no ECMWF 6 stundu prognozes."""
    response = get_json(
        "https://seasonal-api.open-meteo.com/v1/seasonal",
        {
            "latitude": latitude,
            "longitude": longitude,
            "hourly": "sea_surface_temperature",
            "forecast_days": days,
            "timezone": "auto",
        },
    )
    hourly = response.get("hourly", {})
    times = hourly.get("time", [])
    values = hourly.get("sea_surface_temperature", [])
    if not times or not values:
        return None
    frame = pd.DataFrame({"Datums": pd.to_datetime(times), "Ūdens temperatūra (°C)": values})
    return frame.dropna().set_index("Datums").resample("D").mean().reset_index()


def main():
    st.set_page_config(page_title="Laika ziņas", page_icon="🌦️", layout="wide")
    st.title("🌦️ Laika prognoze")
    st.write("Atrodi pilsētu, aplūko temperatūras prognozi un satelīta attēlu.")

    with st.form("meklesana"):
        left, right = st.columns([3, 1])
        city = left.text_input("Pilsēta", placeholder="Piemēram, Rīga")
        days = right.select_slider("Prognozes ilgums (dienas)", options=list(range(1, 31)), value=7)
        submitted = st.form_submit_button("Rādīt prognozi", type="primary", use_container_width=True)

    if not submitted:
        st.info("Ievadi pilsētu un izvēlies prognozes ilgumu.")
        return
    if not city.strip():
        st.error("Lūdzu, ievadi pilsētas nosaukumu.")
        return

    try:
        with st.spinner("Meklēju pilsētu un ielādēju prognozi…"):
            latitude, longitude, location = find_location(city.strip())
            forecast, forecast_type = get_forecast(latitude, longitude, days)
    except (RuntimeError, ValueError, KeyError) as error:
        st.error(str(error))
        return

    st.subheader(f"Prognoze: {location}")
    if days > 16:
        st.warning(
            "Prognoze pēc 16. dienas ir ilgtermiņa modeļa aprēķins ar lielāku nenoteiktību; "
            "tā rāda iespējamo temperatūras tendenci, nevis precīzu dienas solījumu."
        )
    st.caption(f"Datu veids: {forecast_type} · Avots: Open-Meteo / ECMWF")

    chart = forecast.set_index("Datums")
    st.subheader("Gaisa temperatūra")
    st.line_chart(
        chart[["Maksimālā temperatūra (°C)", "Minimālā temperatūra (°C)"]],
        y_label="Temperatūra (°C)",
        color=["#ef6c00", "#1976d2"],
    )
    shown = forecast.copy()
    shown["Datums"] = shown["Datums"].dt.strftime("%d.%m.%Y")
    st.dataframe(shown, hide_index=True, use_container_width=True)

    st.subheader("Ūdens temperatūra")
    try:
        with st.spinner("Ielādēju jūras ūdens temperatūru…"):
            water = get_water_temperature(latitude, longitude, days)
        if water is None:
            st.info("Šai vietai nav pieejama jūras virsmas temperatūra. Pilsēta var atrasties tālu no jūras.")
        else:
            st.line_chart(
                water.set_index("Datums"),
                y_label="Temperatūra (°C)",
                color="#008c95",
            )
            st.caption("Jūras virsmas temperatūra ir modeļa novērtējums; krastā tā var atšķirties.")
    except (RuntimeError, ValueError, KeyError) as error:
        st.info(f"Ūdens temperatūru šobrīd neizdevās iegūt: {error}")

    st.subheader("Satelīta meteo attēli")
    st.caption("Interaktīvs satelīta slānis izvēlētās pilsētas apkārtnei (Windy).")
    windy_url = (
        "https://embed.windy.com/embed2.html?"
        + urlencode(
            {
                "lat": latitude,
                "lon": longitude,
                "detailLat": latitude,
                "detailLon": longitude,
                "width": 1000,
                "height": 520,
                "zoom": 5,
                "level": "surface",
                "overlay": "satellite",
                "product": "satellite",
                "menu": "",
                "message": "true",
                "marker": "true",
                "calendar": "now",
                "type": "map",
                "location": "coordinates",
            }
        )
    )
    st.components.v1.iframe(windy_url, height=540, scrolling=False)
    st.markdown("Datu avoti: [Open-Meteo](https://open-meteo.com/), [OpenStreetMap](https://www.openstreetmap.org/copyright), [Windy](https://www.windy.com/).")


if __name__ == "__main__":
    main()
