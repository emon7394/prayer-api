from fastapi import FastAPI, HTTPException
import pandas as pd
from datetime import datetime
import os
import time

app = FastAPI(title="Prayer Times API")

DATA_ROOT_FOLDER = "data"

CSV_CACHE = {}
CACHE_TTL = 300  # 5 minutes


def normalize_city(city: str) -> str:
    city = city.strip()
    if not city:
        raise HTTPException(status_code=400, detail="City is required")
    return city.title()


def get_filename(city: str, year_month: str) -> str:
    return f"Bonnetid_{city}_{year_month}.csv"


def get_cache_key(city: str, year_month: str) -> str:
    return f"{city}_{year_month}"


def get_cached_csv(city: str, year_month: str):
    cache_key = get_cache_key(city, year_month)
    cached = CSV_CACHE.get(cache_key)

    if cached and cached["expires_at"] > time.time():
        return cached["dataframe"]

    return None


def set_cached_csv(city: str, year_month: str, df: pd.DataFrame):
    cache_key = get_cache_key(city, year_month)
    CSV_CACHE[cache_key] = {
        "dataframe": df,
        "expires_at": time.time() + CACHE_TTL
    }


def load_csv_from_local(city: str, year_month: str) -> pd.DataFrame:
    filename = get_filename(city, year_month)
    filepath = os.path.join(DATA_ROOT_FOLDER, city, filename)

    if not os.path.isdir(os.path.join(DATA_ROOT_FOLDER, city)):
        raise HTTPException(
            status_code=404,
            detail=f"City folder not found: {city}"
        )

    if not os.path.isfile(filepath):
        raise HTTPException(
            status_code=404,
            detail=f"CSV file not found: {filename}"
        )

    try:
        return pd.read_csv(filepath)
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to read CSV: {filename}"
        ) from e


def get_csv(city: str, year_month: str) -> pd.DataFrame:
    cached_df = get_cached_csv(city, year_month)
    if cached_df is not None:
        return cached_df

    df = load_csv_from_local(city, year_month)
    set_cached_csv(city, year_month, df)
    return df


@app.get("/")
def root():
    return {
        "message": "Prayer Times API is running",
        "endpoint": "/prayer-times?city=Molde&date=2026-04-01"
    }


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/debug/cities")
def debug_cities():
    if not os.path.isdir(DATA_ROOT_FOLDER):
        raise HTTPException(status_code=500, detail="Data folder not found")

    cities = [
        name for name in os.listdir(DATA_ROOT_FOLDER)
        if os.path.isdir(os.path.join(DATA_ROOT_FOLDER, name))
    ]

    return {"cities": sorted(cities)}


@app.get("/debug/city-files")
def debug_city_files(city: str):
    city = normalize_city(city)
    city_path = os.path.join(DATA_ROOT_FOLDER, city)

    if not os.path.isdir(city_path):
        raise HTTPException(status_code=404, detail=f"City folder not found: {city}")

    files = [
        name for name in os.listdir(city_path)
        if os.path.isfile(os.path.join(city_path, name))
    ]

    return {
        "city": city,
        "files": sorted(files)
    }


@app.get("/prayer-times")
def get_prayer_times(city: str, date: str):
    city = normalize_city(city)

    try:
        input_date = datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Date must be in YYYY-MM-DD format"
        )

    year_month = input_date.strftime("%Y-%m")

    df = get_csv(city, year_month)

    required_columns = [
        "Dato",
        "Fajr",
        "Fajr slutt",
        "Duhr",
        "Asr",
        "Maghrib",
        "Isha"
    ]

    missing_columns = [col for col in required_columns if col not in df.columns]
    if missing_columns:
        raise HTTPException(
            status_code=500,
            detail=f"CSV is missing columns: {', '.join(missing_columns)}"
        )

    try:
        df["Dato"] = pd.to_datetime(df["Dato"], format="%d-%m-%Y")
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail="Could not parse 'Dato' column. Expected format: DD-MM-YYYY"
        ) from e

    result = df[df["Dato"] == input_date]

    if result.empty:
        raise HTTPException(status_code=404, detail="Date not found in CSV")

    row = result.iloc[0]

    return {
        "city": city,
        "date": date,
        "fajr": str(row["Fajr"]),
        "fajr_end": str(row["Fajr slutt"]),
        "dhuhr": str(row["Duhr"]),
        "asr": str(row["Asr"]),
        "maghrib": str(row["Maghrib"]),
        "isha": str(row["Isha"])
    }


@app.get("/clear-cache")
def clear_cache():
    CSV_CACHE.clear()
    return {"message": "Cache cleared successfully"}