
from fastapi import FastAPI, HTTPException
import pandas as pd
from datetime import datetime
import os
import time

app = FastAPI(title="Prayer Times API")

DATA_ROOT_FOLDER = "data"

CSV_CACHE = {}
CACHE_TTL = 300  # 5 minutes

# Standard internal column names
REQUIRED_COLUMNS = [
    "Dato",
    "Fajr",
    "Fajr slutt",
    "Duhr",
    "Asr",
    "Maghrib",
    "Isha"
]

# Convert new column names to old column names
COLUMN_MAPPING = {
    "Date": "Dato",
    "Sunrise": "Fajr slutt",
    "Dhuhr": "Duhr"
}


def normalize_city(city: str) -> str:
    city = city.strip()

    if not city:
        raise HTTPException(
            status_code=400,
            detail="City is required"
        )

    if city in (".", "..") or "/" in city or "\\" in city:
        raise HTTPException(
            status_code=400,
            detail="Invalid city name"
        )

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


def set_cached_csv(
    city: str,
    year_month: str,
    df: pd.DataFrame
):
    cache_key = get_cache_key(city, year_month)

    CSV_CACHE[cache_key] = {
        "dataframe": df,
        "expires_at": time.time() + CACHE_TTL
    }


def normalize_csv(df: pd.DataFrame) -> pd.DataFrame:

    df = df.copy()

    # Remove unnecessary spaces and BOM from headers
    df.columns = (
        df.columns
        .str.strip()
        .str.replace("\ufeff", "", regex=False)
    )

    # Support both old and new column names
    df = df.rename(columns=COLUMN_MAPPING)

    # Check required columns
    missing_columns = [
        col for col in REQUIRED_COLUMNS
        if col not in df.columns
    ]

    if missing_columns:
        raise ValueError(
            f"CSV is missing columns: "
            f"{', '.join(missing_columns)}"
        )

    # Read date values as strings
    date_strings = df["Dato"].astype(str).str.strip()

    # Try original date format: DD-MM-YYYY
    old_dates = pd.to_datetime(
        date_strings,
        format="%d-%m-%Y",
        errors="coerce"
    )

    # Try new date format: D/M/YYYY
    new_dates = pd.to_datetime(
        date_strings,
        format="%d/%m/%Y",
        errors="coerce"
    )

    # Also support ISO date format: YYYY-MM-DD
    iso_dates = pd.to_datetime(
        date_strings,
        format="%Y-%m-%d",
        errors="coerce"
    )

    # Combine all supported date formats
    df["Dato"] = (
        old_dates
        .fillna(new_dates)
        .fillna(iso_dates)
    )

    # Remove invalid date rows
    df = df.dropna(subset=["Dato"])

    if df.empty:
        raise ValueError(
            "No valid dates found in CSV"
        )

    return df


def read_csv_file(filepath: str) -> pd.DataFrame:

    df = pd.read_csv(
        filepath,
        encoding="utf-8-sig",
        dtype=str,
        sep=None,
        engine="python"
    )

    return normalize_csv(df)


def load_csv_from_local(
    city: str,
    year_month: str
) -> pd.DataFrame:

    city_path = os.path.join(
        DATA_ROOT_FOLDER,
        city
    )

    if not os.path.isdir(city_path):
        raise HTTPException(
            status_code=404,
            detail=f"City folder not found: {city}"
        )

    # Original filename convention
    filename = get_filename(city, year_month)

    preferred_path = os.path.join(
        city_path,
        filename
    )

    # Find all CSV files in the city folder
    csv_files = sorted([
        os.path.join(city_path, name)
        for name in os.listdir(city_path)
        if name.lower().endswith(".csv")
        and os.path.isfile(
            os.path.join(city_path, name)
        )
    ])

    # Give priority to the original filename
    if preferred_path in csv_files:
        csv_files.remove(preferred_path)
        csv_files.insert(0, preferred_path)

    matching_dataframes = []
    read_errors = []

    # Search CSV files for the requested month
    for filepath in csv_files:

        try:
            df = read_csv_file(filepath)

            monthly_df = df[
                df["Dato"].dt.strftime("%Y-%m")
                == year_month
            ]

            if not monthly_df.empty:
                matching_dataframes.append(
                    monthly_df
                )

        except Exception as e:
            read_errors.append(
                f"{os.path.basename(filepath)}: {e}"
            )

    if matching_dataframes:

        combined_df = pd.concat(
            matching_dataframes,
            ignore_index=True
        )

        # Prevent duplicate dates
        combined_df = combined_df.drop_duplicates(
            subset=["Dato"],
            keep="first"
        )

        return combined_df.sort_values(
            "Dato"
        ).reset_index(drop=True)

    if read_errors:
        raise HTTPException(
            status_code=500,
            detail={
                "message": (
                    f"No usable prayer data found "
                    f"for {city}, {year_month}"
                ),
                "errors": read_errors
            }
        )

    raise HTTPException(
        status_code=404,
        detail=(
            f"No CSV data found for "
            f"{city}, {year_month}"
        )
    )


def get_csv(
    city: str,
    year_month: str
) -> pd.DataFrame:

    cached_df = get_cached_csv(
        city,
        year_month
    )

    if cached_df is not None:
        return cached_df

    df = load_csv_from_local(
        city,
        year_month
    )

    set_cached_csv(
        city,
        year_month,
        df
    )

    return df


@app.get("/")
def root():
    return {
        "message": "Prayer Times API is running",
        "endpoint": (
            "/prayer-times?"
            "city=Molde&date=2026-04-01"
        )
    }


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/debug/cities")
def debug_cities():

    if not os.path.isdir(DATA_ROOT_FOLDER):
        raise HTTPException(
            status_code=500,
            detail="Data folder not found"
        )

    cities = [
        name for name in os.listdir(DATA_ROOT_FOLDER)
        if os.path.isdir(
            os.path.join(DATA_ROOT_FOLDER, name)
        )
    ]

    return {
        "cities": sorted(cities)
    }


@app.get("/debug/city-files")
def debug_city_files(city: str):

    city = normalize_city(city)

    city_path = os.path.join(
        DATA_ROOT_FOLDER,
        city
    )

    if not os.path.isdir(city_path):
        raise HTTPException(
            status_code=404,
            detail=f"City folder not found: {city}"
        )

    files = [
        name for name in os.listdir(city_path)
        if os.path.isfile(
            os.path.join(city_path, name)
        )
    ]

    return {
        "city": city,
        "files": sorted(files)
    }


@app.get("/prayer-times")
def get_prayer_times(city: str, date: str):

    city = normalize_city(city)

    try:
        input_date = datetime.strptime(
            date,
            "%Y-%m-%d"
        )

    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Date must be in YYYY-MM-DD format"
        )

    year_month = input_date.strftime("%Y-%m")

    df = get_csv(
        city,
        year_month
    )

    result = df[
        df["Dato"] == input_date
    ]

    if result.empty:
        raise HTTPException(
            status_code=404,
            detail="Date not found in CSV"
        )

    row = result.iloc[0]

    # Validate that prayer times are present
    for column in REQUIRED_COLUMNS[1:]:

        if pd.isna(row[column]) or not str(row[column]).strip():
            raise HTTPException(
                status_code=500,
                detail=f"Missing prayer time: {column}"
            )

    # Keep original JSON response unchanged
    return {
        "city": city,
        "date": date,
        "fajr": str(row["Fajr"]).strip(),
        "fajr_end": str(row["Fajr slutt"]).strip(),
        "dhuhr": str(row["Duhr"]).strip(),
        "asr": str(row["Asr"]).strip(),
        "maghrib": str(row["Maghrib"]).strip(),
        "isha": str(row["Isha"]).strip()
    }


@app.get("/clear-cache")
def clear_cache():

    CSV_CACHE.clear()

    return {
        "message": "Cache cleared successfully"
    }
