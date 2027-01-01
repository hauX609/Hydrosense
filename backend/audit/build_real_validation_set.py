"""
Builds a small, real-world validation set for the shipped CatBoost flood
model, using documented historical Bangladesh flood events (positive class)
and matched dry-season/low-flood-risk samples (negative class), with
features fetched live from Open-Meteo's free, keyless APIs:

  - Elevation + a coarse slope estimate: api.open-meteo.com/v1/elevation
  - Precipitation (1/3/7/14-day totals): archive-api.open-meteo.com/v1/archive (ERA5, 1940-present)
  - River discharge (last value + 3-day trend): flood-api.open-meteo.com/v1/flood (GloFAS, 1984-present)

landcover is NOT available from any free API without downloading and
processing full-resolution raster tiles (ESA WorldCover etc.), which is out
of scope here - every row uses the same placeholder value (11) already used
elsewhere in this project (see docs/BACKEND_AUDIT.md #5). This is a stated
limitation of this validation, not something quietly hidden. See
docs/ML_MODEL_AUDIT.md for the full writeup, caveats, and results.

Event sources: Dartmouth Flood Observatory event pages, ReliefWeb, UN
Bangladesh, NASA Applied Sciences, and Copernicus Emergency Management
Service flood activations (see the `source` field on each row).

Run from backend/: python -m audit.build_real_validation_set
(needs `requests`, not otherwise a project dependency - pip install requests)
Output: audit/real_events_dataset.json
"""
import math
import time
import json
from pathlib import Path

import requests

AUDIT_DIR = Path(__file__).resolve().parent
OUTPUT_PATH = AUDIT_DIR / "real_events_dataset.json"

ELEV_URL = "https://api.open-meteo.com/v1/elevation"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FLOOD_URL = "https://flood-api.open-meteo.com/v1/flood"

DELTA_DEG = 0.01  # ~1.1km, for the slope finite-difference estimate

# (nickname, lat, lon, event_date YYYY-MM-DD, source note)
POSITIVE_EVENTS = [
    ("Sylhet_2017", 24.8949, 91.8687, "2017-04-02", "DFO Event 4466 (started 2017-03-28)"),
    ("Moulvibazar_2017", 24.4829, 91.7774, "2017-04-02", "DFO Event 4466"),
    ("Sunamganj_2017", 25.0658, 91.3950, "2017-04-05", "DFO Event 4466"),
    ("Habiganj_2017", 24.3745, 91.4155, "2017-04-02", "DFO Event 4466"),
    ("Netrokona_2017", 24.8706, 90.7276, "2017-04-02", "DFO Event 4466"),
    ("Kishoreganj_2017", 24.4260, 90.9761, "2017-04-05", "DFO Event 4466"),
    ("Jamalpur_2020", 24.9375, 89.9370, "2020-07-20", "ReliefWeb FL-2020-000161-BGD"),
    ("Sunamganj_2020", 25.0658, 91.3950, "2020-07-20", "ReliefWeb FL-2020-000161-BGD"),
    ("Sylhet_2022", 24.8949, 91.8687, "2022-06-18", "2022 Sylhet-Sunamganj flash flood"),
    ("Sunamganj_2022", 25.0658, 91.3950, "2022-06-18", "2022 Sylhet-Sunamganj flash flood"),
    ("Habiganj_2022", 24.3745, 91.4155, "2022-06-20", "2022 Sylhet-Sunamganj flash flood"),
    ("Sylhet_2024", 24.8949, 91.8687, "2024-05-29", "UN Bangladesh, 26-29 May 2024 floods"),
    ("Moulvibazar_2024", 24.4829, 91.7774, "2024-05-29", "UN Bangladesh, May 2024 floods"),
    ("Bagerhat_2024", 22.6602, 89.7895, "2024-05-28", "UN Bangladesh, May 2024 (Cyclone Remal coastal flooding)"),
    ("Feni_2024", 23.0159, 91.3976, "2024-08-22", "NASA, Aug 2024 eastern Bangladesh floods"),
    ("Comilla_2024", 23.4607, 91.1809, "2024-08-22", "NASA, Aug 2024 eastern Bangladesh floods"),
    ("Noakhali_2024", 22.8696, 91.0995, "2024-08-23", "NASA, Aug 2024 eastern Bangladesh floods"),
    ("Khagrachari_2024", 23.1193, 91.9847, "2024-08-22", "NASA, Aug 2024 eastern Bangladesh floods"),
]

NEGATIVE_EVENTS = [
    ("Sylhet_dry_2019", 24.8949, 91.8687, "2019-01-15", "dry season, no reported flood"),
    ("Sunamganj_dry_2019", 25.0658, 91.3950, "2019-01-15", "dry season"),
    ("Habiganj_dry_2019", 24.3745, 91.4155, "2019-01-15", "dry season"),
    ("Moulvibazar_dry_2019", 24.4829, 91.7774, "2019-01-15", "dry season"),
    ("Jamalpur_dry_2019", 24.9375, 89.9370, "2019-01-15", "dry season"),
    ("Kishoreganj_dry_2019", 24.4260, 90.9761, "2019-01-15", "dry season"),
    ("Netrokona_dry_2019", 24.8706, 90.7276, "2019-01-15", "dry season"),
    ("Feni_dry_2023", 23.0159, 91.3976, "2023-01-15", "dry season"),
    ("Comilla_dry_2023", 23.4607, 91.1809, "2023-01-15", "dry season"),
    ("Noakhali_dry_2023", 22.8696, 91.0995, "2023-01-15", "dry season"),
    ("Khagrachari_dry_2023", 23.1193, 91.9847, "2023-01-15", "dry season"),
    ("Bagerhat_dry_2023", 22.6602, 89.7895, "2023-01-15", "dry season"),
    ("Rajshahi_monsoon_2021", 24.3636, 88.6241, "2021-07-20", "monsoon season, historically low flood risk (drier NW)"),
    ("Rangpur_monsoon_2021", 25.7439, 89.2752, "2021-07-20", "monsoon season, historically low flood risk"),
    ("Panchagarh_monsoon_2021", 26.3411, 88.5542, "2021-07-20", "monsoon season, historically low flood risk"),
    ("Dinajpur_monsoon_2021", 25.6279, 88.6332, "2021-07-20", "monsoon season, historically low flood risk"),
]

LANDCOVER_PLACEHOLDER = 11  # see module docstring


def get(url, params, retries=3):
    for attempt in range(retries):
        try:
            r = requests.get(url, params=params, timeout=15)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            if attempt == retries - 1:
                raise
            print(f"  retry ({e})...")
            time.sleep(2)


def fetch_elevation_and_slope(lat, lon):
    lats = [lat, lat + DELTA_DEG, lat - DELTA_DEG, lat, lat]
    lons = [lon, lon, lon, lon + DELTA_DEG, lon - DELTA_DEG]
    data = get(ELEV_URL, {
        "latitude": ",".join(str(v) for v in lats),
        "longitude": ",".join(str(v) for v in lons),
    })
    elev_c, elev_n, elev_s, elev_e, elev_w = data["elevation"]

    lat_rad = math.radians(lat)
    dy_m = DELTA_DEG * 110540  # meters per degree latitude (~constant)
    dx_m = DELTA_DEG * 111320 * math.cos(lat_rad)  # meters per degree longitude at this latitude

    dz_dy = (elev_n - elev_s) / (2 * dy_m)
    dz_dx = (elev_e - elev_w) / (2 * dx_m)
    slope_deg = math.degrees(math.atan(math.sqrt(dz_dx ** 2 + dz_dy ** 2)))

    return elev_c, round(slope_deg, 3)


def date_minus(date_str, days):
    from datetime import datetime, timedelta
    d = datetime.strptime(date_str, "%Y-%m-%d") - timedelta(days=days)
    return d.strftime("%Y-%m-%d")


def day_of_year(date_str):
    from datetime import datetime
    return datetime.strptime(date_str, "%Y-%m-%d").timetuple().tm_yday


def fetch_precip(lat, lon, event_date):
    start = date_minus(event_date, 13)
    data = get(ARCHIVE_URL, {
        "latitude": lat, "longitude": lon,
        "start_date": start, "end_date": event_date,
        "daily": "precipitation_sum", "timezone": "auto",
    })
    precip = data["daily"]["precipitation_sum"]
    precip = [p if p is not None else 0.0 for p in precip]
    # precip[-1] is event_date, working backwards
    return {
        "precip_1d": sum(precip[-1:]),
        "precip_3d": sum(precip[-3:]),
        "precip_7d": sum(precip[-7:]),
        "precip_14d": sum(precip[-14:]),
    }


def fetch_discharge(lat, lon, event_date):
    start = date_minus(event_date, 3)
    data = get(FLOOD_URL, {
        "latitude": lat, "longitude": lon,
        "start_date": start, "end_date": event_date,
        "daily": "river_discharge",
    })
    discharge = data["daily"]["river_discharge"]
    discharge = [d if d is not None else 0.0 for d in discharge]
    dis_last = discharge[-1]
    dis_3_ago = discharge[0] if len(discharge) >= 4 else discharge[0]
    return {"dis_last": dis_last, "dis_trend_3": dis_last - dis_3_ago}


def build_row(nickname, lat, lon, event_date, label, note):
    print(f"Fetching {nickname} ({event_date})...")
    elevation, slope = fetch_elevation_and_slope(lat, lon)
    time.sleep(0.3)
    precip = fetch_precip(lat, lon, event_date)
    time.sleep(0.3)
    discharge = fetch_discharge(lat, lon, event_date)
    time.sleep(0.3)

    return {
        "nickname": nickname,
        "lat": lat,
        "lon": lon,
        "date": day_of_year(event_date),
        "elevation": elevation,
        "slope": slope,
        "landcover": LANDCOVER_PLACEHOLDER,
        **precip,
        **discharge,
        "dayofyear": day_of_year(event_date),
        "label": label,
        "event_date": event_date,
        "source": note,
    }


def main():
    rows = []
    for nickname, lat, lon, event_date, note in POSITIVE_EVENTS:
        rows.append(build_row(nickname, lat, lon, event_date, 1, note))
    for nickname, lat, lon, event_date, note in NEGATIVE_EVENTS:
        rows.append(build_row(nickname, lat, lon, event_date, 0, note))

    with open(OUTPUT_PATH, "w") as f:
        json.dump(rows, f, indent=2)

    print(f"\nWrote {len(rows)} rows to {OUTPUT_PATH}")
    print(f"Positives: {sum(1 for r in rows if r['label'] == 1)}, Negatives: {sum(1 for r in rows if r['label'] == 0)}")


if __name__ == "__main__":
    main()
