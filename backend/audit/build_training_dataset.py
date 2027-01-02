"""
Builds a real-world training/test dataset for a REBUILT flood classifier,
as opposed to build_real_validation_set.py, which only evaluates the
already-shipped model.

Design goal, directly targeting what the black-box + real-event audits found
wrong with the original model (see docs/ML_MODEL_AUDIT.md): the original
model could apparently use raw lat/lon/elevation as a near-complete
"flood-prone region lookup table" instead of actually learning from weather,
most likely because the (lost) training data never showed the SAME location
as both flooded and non-flooded. This dataset deliberately breaks that
shortcut: every district that appears with a flood label also appears with
a non-flood label on a different (dry-season) date, so geography alone
cannot separate the classes - only the weather/discharge features can.

Train/test split is also done by DISTRICT (not by row, not by event), so a
district's rows are entirely in train or entirely in test. This is the
correct way to test "does the model generalize to places it hasn't memorized,"
which is exactly the failure mode being fixed.

Sources: each event lists its districts with a `confidence` tag -
"confirmed" (named explicitly in a cited report for that event) or
"regional" (not individually named for this exact event, but within the
same river corridor/flood wave that IS confirmed, and a standard recurring
flood zone in Bangladesh - e.g. Sirajganj/Bogra/Gaibandha/Kurigram for any
major Brahmaputra-Jamuna monsoon flood). This distinction is preserved in
the output so it can be audited later, not silently blended in.

Run from backend/: python -m audit.build_training_dataset
(needs `requests`, not otherwise a project dependency - pip install requests)
Output: audit/training_dataset.json
"""
import math
import time
import json
from datetime import datetime, timedelta
from pathlib import Path

import requests

AUDIT_DIR = Path(__file__).resolve().parent
OUTPUT_PATH = AUDIT_DIR / "training_dataset.json"

ELEV_URL = "https://api.open-meteo.com/v1/elevation"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FLOOD_URL = "https://flood-api.open-meteo.com/v1/flood"

DELTA_DEG = 0.01
LANDCOVER_PLACEHOLDER = 11  # see docs/ML_MODEL_AUDIT.md - no free per-point landcover source

# District HQ coordinates (approximate).
DISTRICTS = {
    "Sylhet": (24.8949, 91.8687),
    "Moulvibazar": (24.4829, 91.7774),
    "Sunamganj": (25.0658, 91.3950),
    "Habiganj": (24.3745, 91.4155),
    "Netrokona": (24.8706, 90.7276),
    "Kishoreganj": (24.4260, 90.9761),
    "Jamalpur": (24.9375, 89.9370),
    "Sirajganj": (24.4533, 89.7006),
    "Bogra": (24.8465, 89.3773),
    "Kurigram": (25.8054, 89.6361),
    "Gaibandha": (25.3288, 89.5281),
    "Dinajpur": (25.6279, 88.6332),
    "Tangail": (24.2513, 89.9167),
    "Bandarban": (22.1953, 92.2184),
    "Dhaka": (23.8103, 90.4125),
    "Faridpur": (23.6070, 89.8429),
    "Manikganj": (23.8644, 89.9220),
    "Munshiganj": (23.5422, 90.5305),
    "Madaripur": (23.1641, 90.1897),
    "Shariatpur": (23.2423, 90.4348),
    "Bagerhat": (22.6602, 89.7895),
    "Jhalokati": (22.6406, 90.1987),
    "Feni": (23.0159, 91.3976),
    "Comilla": (23.4607, 91.1809),
    "Noakhali": (22.8696, 91.0995),
    "Khagrachari": (23.1193, 91.9847),
    "Rangamati": (22.6533, 92.1787),
    "Rajshahi": (24.3636, 88.6241),
    "Rangpur": (25.7439, 89.2752),
    "Panchagarh": (26.3411, 88.5542),
    "CoxsBazar": (21.4272, 92.0058),
}

# Districts deliberately held out entirely for the test split - mix of a
# heavily-flooded district, a district used in both classes, and a
# never-flooded benchmark district.
TEST_DISTRICTS = {"Sylhet", "Kurigram", "Dinajpur", "Rangpur", "Comilla", "Tangail"}

EVENTS = [
    {
        "name": "1998_nationwide_megaflood", "start": "1998-07-20", "end": "1998-09-10",
        "source": "Al Jazeera/Wikipedia: ~two-thirds of Bangladesh under water, Dhaka explicitly named",
        "districts": {"Dhaka": "confirmed", "Faridpur": "regional", "Manikganj": "regional",
                      "Munshiganj": "regional", "Madaripur": "regional", "Tangail": "regional"},
    },
    {
        "name": "2004_nationwide_megaflood", "start": "2004-07-12", "end": "2004-08-10",
        "source": "Al Jazeera: two-thirds of Bangladesh under water, Dhaka explicitly named (39-40/64 districts)",
        "districts": {"Dhaka": "confirmed", "Faridpur": "regional", "Manikganj": "regional",
                      "Munshiganj": "regional", "Tangail": "regional", "Shariatpur": "regional"},
    },
    {
        "name": "2017_NE_flashflood", "start": "2017-03-28", "end": "2017-04-10",
        "source": "Dartmouth Flood Observatory Event 4466",
        "districts": {"Sylhet": "confirmed", "Moulvibazar": "confirmed", "Sunamganj": "confirmed",
                      "Habiganj": "confirmed", "Netrokona": "confirmed", "Kishoreganj": "confirmed"},
    },
    {
        "name": "2017_Aug_Brahmaputra_flood", "start": "2017-08-10", "end": "2017-08-25",
        "source": "Daily Star/BSS/Dhaka Tribune Aug 2017 reporting (Kurigram/Dinajpur isolated, Gaibandha "
                  "29,000 families, Sirajganj embankment failure, Bogra named in recovery reports)",
        "districts": {"Kurigram": "confirmed", "Gaibandha": "confirmed", "Sirajganj": "confirmed",
                      "Dinajpur": "confirmed", "Bogra": "confirmed"},
    },
    {
        "name": "2019_July_monsoon_flood", "start": "2019-07-10", "end": "2019-07-28",
        "source": "OCHA/joint needs assessment: 9 most severely affected districts named",
        "districts": {"Kurigram": "confirmed", "Jamalpur": "confirmed", "Gaibandha": "confirmed",
                      "Sirajganj": "confirmed", "Sunamganj": "confirmed", "Bogra": "confirmed",
                      "Bandarban": "confirmed", "Sylhet": "confirmed", "Tangail": "confirmed"},
    },
    {
        "name": "2020_July_flood", "start": "2020-07-10", "end": "2020-07-30",
        "source": "ReliefWeb FL-2020-000161-BGD names Jamalpur/Sunamganj as worst-affected; "
                  "other districts are the standard Brahmaputra-Jamuna corridor for this flood wave",
        "districts": {"Jamalpur": "confirmed", "Sunamganj": "confirmed", "Sirajganj": "regional",
                      "Bogra": "regional", "Gaibandha": "regional", "Kurigram": "regional", "Tangail": "regional"},
    },
    {
        "name": "2022_Sylhet_Sunamganj_flashflood", "start": "2022-06-14", "end": "2022-06-24",
        "source": "Widely-reported 2022 Sylhet-Sunamganj flash flood; Habiganj/Moulvibazar are adjacent "
                  "Sylhet-basin districts commonly co-affected in this event",
        "districts": {"Sylhet": "confirmed", "Sunamganj": "confirmed", "Habiganj": "regional",
                      "Moulvibazar": "regional"},
    },
    {
        "name": "2024_May_flood_CycloneRemal", "start": "2024-05-26", "end": "2024-06-02",
        "source": "UN Bangladesh: Bagerhat, Habiganj, Jhalokati, Maulvibazar, Sylhet named",
        "districts": {"Sylhet": "confirmed", "Moulvibazar": "confirmed", "Bagerhat": "confirmed",
                      "Habiganj": "confirmed", "Jhalokati": "confirmed"},
    },
    {
        "name": "2024_Aug_eastern_flood", "start": "2024-08-20", "end": "2024-08-28",
        "source": "NASA Applied Sciences: Feni/Comilla/Noakhali/Habiganj/Moulvibazar/Khagrachari/Rangamati named",
        "districts": {"Feni": "confirmed", "Comilla": "confirmed", "Noakhali": "confirmed",
                      "Khagrachari": "confirmed", "Rangamati": "confirmed"},
    },
    {
        "name": "2021_CoxsBazar_flashflood", "start": "2021-07-27", "end": "2021-07-30",
        "source": "Dartmouth Flood Observatory/GDIS event 5106 (found via a separate river-discharge "
                  "reanalysis dataset the user supplied, cross-checked against ReliefWeb/IOM-WFP's "
                  "Aug 2021 Cox's Bazar joint flood impact assessment: monsoon rains from 27 July "
                  "caused flash floods across the Rohingya camps and surrounding Bangladeshi "
                  "communities, 8 deaths, ~47,000 people affected)",
        "districts": {"CoxsBazar": "confirmed"},
    },
]

# Dry-season (no monsoon flooding possible) dates, several different years
# for variety. Used for every district that appears anywhere above.
DRY_DATES = ["2015-01-15", "2018-02-10", "2021-01-25"]

# A few districts that never appear as flood-positive anywhere above, used
# as an extra never-flooded benchmark (sampled in both dry season and
# monsoon season, since they're in the historically drier northwest).
EXTRA_NEGATIVE_ONLY_DISTRICTS = ["Rajshahi", "Rangpur", "Panchagarh"]
EXTRA_NEGATIVE_DATES = ["2015-01-15", "2018-02-10", "2021-07-20"]  # incl. one monsoon-season date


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
    dy_m = DELTA_DEG * 110540
    dx_m = DELTA_DEG * 111320 * math.cos(lat_rad)
    dz_dy = (elev_n - elev_s) / (2 * dy_m)
    dz_dx = (elev_e - elev_w) / (2 * dx_m)
    slope_deg = math.degrees(math.atan(math.sqrt(dz_dx ** 2 + dz_dy ** 2)))
    return elev_c, round(slope_deg, 3)


def day_of_year(date_str):
    return datetime.strptime(date_str, "%Y-%m-%d").timetuple().tm_yday


def date_minus(date_str, days):
    d = datetime.strptime(date_str, "%Y-%m-%d") - timedelta(days=days)
    return d.strftime("%Y-%m-%d")


def fetch_precip(lat, lon, event_date):
    start = date_minus(event_date, 13)
    data = get(ARCHIVE_URL, {
        "latitude": lat, "longitude": lon,
        "start_date": start, "end_date": event_date,
        "daily": "precipitation_sum", "timezone": "auto",
    })
    precip = [p if p is not None else 0.0 for p in data["daily"]["precipitation_sum"]]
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
    discharge = [d if d is not None else 0.0 for d in data["daily"]["river_discharge"]]
    dis_last = discharge[-1]
    dis_3_ago = discharge[0]
    return {"dis_last": dis_last, "dis_trend_3": dis_last - dis_3_ago}


def build_row(district, lat, lon, event_date, label, group, source):
    print(f"  {district} {event_date} (label={label})...")
    elevation, slope = fetch_elevation_and_slope(lat, lon)
    time.sleep(0.25)
    precip = fetch_precip(lat, lon, event_date)
    time.sleep(0.25)
    discharge = fetch_discharge(lat, lon, event_date)
    time.sleep(0.25)
    doy = day_of_year(event_date)
    return {
        "district": district, "lat": lat, "lon": lon,
        "date": doy, "dayofyear": doy,
        "elevation": elevation, "slope": slope, "landcover": LANDCOVER_PLACEHOLDER,
        **precip, **discharge,
        "label": label, "event_date": event_date,
        "group": group, "split": "test" if group in TEST_DISTRICTS else "train",
        "source": source,
    }


def spaced_dates(start, end, n):
    start_d = datetime.strptime(start, "%Y-%m-%d")
    end_d = datetime.strptime(end, "%Y-%m-%d")
    span = (end_d - start_d).days
    if n == 1:
        picks = [span // 2]
    else:
        picks = [round(i * span / (n - 1)) for i in range(n)]
    return [(start_d + timedelta(days=p)).strftime("%Y-%m-%d") for p in picks]


def main():
    rows = []

    print("Positive (flood) events:")
    for event in EVENTS:
        dates = spaced_dates(event["start"], event["end"], 2)
        for district, confidence in event["districts"].items():
            lat, lon = DISTRICTS[district]
            for d in dates:
                source = f"{event['name']} ({confidence}): {event['source']}"
                rows.append(build_row(district, lat, lon, d, 1, district, source))

    print("\nNegative (dry-season / never-flooded) samples:")
    all_flood_districts = {d for e in EVENTS for d in e["districts"]}
    for district in sorted(all_flood_districts):
        lat, lon = DISTRICTS[district]
        for d in DRY_DATES:
            rows.append(build_row(district, lat, lon, d, 0, district, "dry season, no reported flood"))

    for district in EXTRA_NEGATIVE_ONLY_DISTRICTS:
        lat, lon = DISTRICTS[district]
        for d in EXTRA_NEGATIVE_DATES:
            rows.append(build_row(district, lat, lon, d, 0, district,
                                   "historically low flood risk (drier NW Bangladesh)"))

    with open(OUTPUT_PATH, "w") as f:
        json.dump(rows, f, indent=2)

    n_pos = sum(1 for r in rows if r["label"] == 1)
    n_train = sum(1 for r in rows if r["split"] == "train")
    print(f"\nWrote {len(rows)} rows to {OUTPUT_PATH}")
    print(f"Positives: {n_pos}, Negatives: {len(rows) - n_pos}")
    print(f"Train: {n_train}, Test: {len(rows) - n_train} (held-out districts: {sorted(TEST_DISTRICTS)})")


if __name__ == "__main__":
    main()
