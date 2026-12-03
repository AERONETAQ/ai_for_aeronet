"""Dummy copies of the 20 tables, for a machine without the AERONET data (100+ GB): AERONET's column names and
types, invented values, 16 rows per table (2 sites x 8 rows). Written to DATA/DUMMY/tables/ (git ignores DATA/).

    python tests/make_dummy_data.py

Where the column names come from. tests/dummy_columns.json holds the four column lists that the notebooks in
notebooks/process_data/ printed from the real tables: daily AOD, daily hybrid inversions, lunar AOD and monthly
almucantar inversions. The other tables are built from those four by the rules of the data dictionary
(src/prompt/data_dictionary.py); their column counts come out as the dictionary gives them (71, 98, 97, 76, 335,
339, 491, 497). One gap: the four all-points inversion tables have 192 of about 220 columns, because the names
of the Scattering_Angle_Bin columns are written nowhere in this repo.

The values are random numbers in a plausible range. They are NOT measurements: never read a result off them.
"""
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT  = HERE.parent / "DATA" / "DUMMY" / "tables"
ROWS = 8                                                    # per site

SITES = {"GSFC": (38.9925, -76.8398, 87.0), "Kanpur": (26.5128, 80.2316, 123.0)}     # name: latitude, longitude, elevation (m)
FILTERS = {340, 380, 440, 500, 675, 870, 935, 1020, 1640}  # the wavelengths (nm) a standard instrument has; the others stay empty

RECORDED = json.loads((HERE / "dummy_columns.json").read_text())
AOD_DAILY, INV_DAILY, LUNAR, INV_L15_MONTHLY = (RECORDED[k] for k in ("aod_daily", "hyb_daily", "lunar", "alm_monthly"))

SITE_COLUMNS = ["Site_Latitude_Degrees", "Site_Longitude_Degrees", "Site_Elevation_m"]
EXTRA_L15 = ["Sphericity_Factor_percent", "Inflection_Radius_of_Size_Distribution_um"]    # only in the Level 1.5 inversion tables


def measured(columns):
    """The columns that hold a measured or retrieved quantity: those with a count column (N_<column>) beside them."""
    return [c for c in columns if "N_" + c in columns]


# ── the column lists of the tables the notebooks did not print ───────────────────────────────────────────────────
AOD_VALUES = measured(AOD_DAILY)
AOD_MONTHLY = (["AERONET_Site_Name", "date", "year", "month"] + AOD_VALUES + ["NUM_DAYS_" + c for c in AOD_VALUES]
               + ["NUM_POINTS_" + c for c in AOD_VALUES] + ["Data_Quality_Level"] + SITE_COLUMNS)

AOD_WAVELENGTHS = [c[4:-2] for c in AOD_VALUES if c.startswith("AOD_")]                   # "1640", "1020", ...
AOD_POINTS = (LUNAR[:10] + ["AOD_" + w + "nm" for w in AOD_WAVELENGTHS] + ["Precipitable_Water_cm"]
              + ["Triplet_Variability_" + w for w in AOD_WAVELENGTHS] + ["Triplet_Variability_Precipitable_Water_cm"]
              + [c for c in AOD_VALUES if c.startswith("Angstrom")]
              + ["Data_Quality_Level", "AERONET_Instrument_Number", "Solar_Zenith_Angle_Degrees", "Optical_Air_Mass",
                 "Sensor_Temperature_Degrees_C", "Ozone_Dobson", "NO2_Dobson", "Last_Date_Processed", "Number_of_Wavelengths"]
              + ["Exact_Wavelengths_of_AOD_um_" + w + "nm" for w in AOD_WAVELENGTHS] + ["Exact_Wavelengths_of_PW_um_935nm"])

INV_VALUES = measured(INV_DAILY)
INV_L15_DAILY = INV_DAILY[:10] + INV_VALUES + EXTRA_L15 + ["N_" + c for c in INV_VALUES + EXTRA_L15] + INV_DAILY[-3:]
INV_MONTHLY = [c for c in INV_L15_MONTHLY if not c.endswith(tuple(EXTRA_L15))]
INV_POINTS = (INV_DAILY[:10] + INV_VALUES + EXTRA_L15 + INV_DAILY[-3:]
              + ["Coincident_AOD440nm", "Solar_Zenith_Angle_for_Measurement_Start_Degrees", "Sky_Residual_percent", "Sun_Residual_percent"]
              + [f"Surface_Albedo_{w}m" for w in (440, 443, 667, 675, 865, 870, 1020)]
              + ["Average_Solar_Zenith_Angles_for_Flux_Calculation_Degrees", "Last_Processing_Date_dd_mm_yyyy",
                 "Last_Processing_Time_hh_mm_ss", "If_Retrieval_is_L2_without_L2_0_4_AOD_440_threshold", "If_AOD_is_L2"])

#        file name                                         columns          one row is  level
TABLES = {"AERONET_AOD_L2_Daily_V3.parquet":                (AOD_DAILY,       "day",      "lev20"),
          "AERONET_AOD_L15_Daily_V3.parquet":               (AOD_DAILY,       "day",      "lev15"),
          "AERONET_AOD_L2_Monthly_V3.parquet":              (AOD_MONTHLY,     "month",    "lev20"),
          "AERONET_AOD_L15_Monthly_V3.parquet":             (AOD_MONTHLY,     "month",    "lev15"),
          "AERONET_AOD_L2_AllPoints_V3.parquet":            (AOD_POINTS,      "point",    "lev20"),
          "AERONET_AOD_L15_AllPoints_V3.parquet":           (AOD_POINTS,      "point",    "lev15"),
          "AERONET_Lunar_AOD_L2_AllPoints_V3.parquet":      (LUNAR,           "point",    "lev20"),
          "AERONET_Lunar_AOD_L15_AllPoints_V3.parquet":     (LUNAR,           "point",    "lev15"),
          "AERONET_INV_Hybrid_L2_Daily_V3.parquet":         (INV_DAILY,       "day",      "lev20"),
          "AERONET_INV_Hybrid_L15_Daily_V3.parquet":        (INV_L15_DAILY,   "day",      "lev15"),
          "AERONET_INV_Hybrid_L2_Monthly_V3.parquet":       (INV_MONTHLY,     "month",    "lev20"),
          "AERONET_INV_Hybrid_L15_Monthly_V3.parquet":      (INV_L15_MONTHLY, "month",    "lev15"),
          "AERONET_INV_Hybrid_L2_AllPoints_V3.parquet":     (INV_POINTS,      "point",    "lev20"),
          "AERONET_INV_Hybrid_L15_AllPoints_V3.parquet":    (INV_POINTS,      "point",    "lev15"),
          "AERONET_INV_Almucantar_L2_Daily_V3.parquet":     (INV_DAILY,       "day",      "lev20"),
          "AERONET_INV_Almucantar_L15_Daily_V3.parquet":    (INV_L15_DAILY,   "day",      "lev15"),
          "AERONET_INV_Almucantar_L2_Monthly_V3.parquet":   (INV_MONTHLY,     "month",    "lev20"),
          "AERONET_INV_Almucantar_L15_Monthly_V3.parquet":  (INV_L15_MONTHLY, "month",    "lev15"),
          "AERONET_INV_Almucantar_L2_AllPoints_V3.parquet": (INV_POINTS,      "point",    "lev20"),
          "AERONET_INV_Almucantar_L15_AllPoints_V3.parquet": (INV_POINTS,     "point",    "lev15")}

# ── the values ───────────────────────────────────────────────────────────────────────────────────────────────────
COUNT = re.compile(r"(?:N|NUM_DAYS|NUM_POINTS)_(.+)")       # N_AOD_500nm -> AOD_500nm: the column a count belongs to
WHOLE = ["Day_of_Year", "AERONET_Instrument_Number", "Number_of_Wavelengths", "If_Retrieval_is_L2_without_L2_0_4_AOD_440_threshold", "If_AOD_is_L2"]

RANGES = [("Single_Scattering_Albedo", 0.85, 0.99), ("Refractive_Index_Real", 1.35, 1.55), ("Refractive_Index_Imaginary", 0.001, 0.02),   # the first name
          ("Asymmetry_Factor", 0.60, 0.75), ("Angstrom", 0.6, 1.8), ("Precipitable_Water", 0.5, 3.0), ("Lidar_Ratio", 30, 70),           # part found in the
          ("Depolarization", 0.0, 0.3), ("Triplet_Variability", 0.0, 0.02), ("dVdlnr", 0.0, 0.1), ("Rad_Forcing", -80, -10),            # column decides
          ("Forcing_Eff", -250, -50), ("Flux", 100, 900), ("Diffuse", 50, 300), ("Zenith_Angle", 20, 70), ("Phase_Angle", -80, 80),
          ("Optical_Air_Mass", 1.0, 3.0), ("Sensor_Temperature", 15, 35), ("Ozone", 250, 350), ("NO2", 0.1, 0.5), ("Residual", 1, 7),
          ("Sphericity", 10, 99), ("Altitude", 0.1, 120), ("REff", 0.1, 3.0), ("VMR", 0.1, 3.0), ("Std", 0.4, 0.7), ("Surface_Albedo", 0.05, 0.3),
          ("AOD", 0.05, 0.9)]


def wavelength(col):
    """The wavelength (nm) a column is about, or None: AOD_500nm -> 500, Triplet_Variability_870 -> 870."""
    m = re.search(r"(\d{3,4})n?m(?![A-Za-z])", col) or re.fullmatch(r"Triplet_Variability_(\d+)", col)
    return int(m.group(1)) if m else None


def values(col, n, rng):
    """n invented values for one column, or NaN when a standard instrument has no such channel."""
    if "Polar" in col or (wavelength(col) is not None and wavelength(col) not in FILTERS):
        return np.full(n, np.nan)
    if col.startswith("Exact_Wavelengths"):
        return np.full(n, wavelength(col) / 1000)
    low, high = next(((lo, hi) for part, lo, hi in RANGES if part in col), (0.0, 1.0))
    return rng.uniform(low, high, n).round(4)


def site_table(site, columns, step, level, scan, lunar, rng):
    """The rows of one site."""
    lat, lon, elev = SITES[site]
    if step == "day":
        when = pd.date_range("2024-06-01 12:00", periods=ROWS, freq="D")
    elif step == "month":
        when = pd.date_range("2024-01-01", periods=ROWS, freq="MS")
    else:
        when = pd.date_range("2024-06-01 02:00" if lunar else "2024-06-01 14:00", periods=ROWS, freq="15min")
    fixed = {"AERONET_Site_Name": pd.array([site] * ROWS, dtype="string"), "datetime_utc": when, "date": when.normalize(),
             "year": when.year.astype("int16"), "month": when.month.astype("int8"),
             "Day_of_Year": when.dayofyear, "Day_of_Year_Fraction": when.dayofyear + when.hour / 24 + when.minute / 1440,
             "Site_Latitude_Degrees": lat, "Site_Longitude_Degrees": lon, "Site_Elevation_m": elev,
             "Data_Quality_Level": level, "Retrieval_Measurement_Scan_Type": scan, "Measurement_Type_solar_or_lunar": "lunar",
             "AERONET_Instrument_Number": 101, "Number_of_Wavelengths": 8, "If_Retrieval_is_L2_without_L2_0_4_AOD_440_threshold": 1,
             "If_AOD_is_L2": 1, "Last_Date_Processed": "01:07:2024", "Last_Processing_Date_dd_mm_yyyy": "01:07:2024",
             "Last_Processing_Time_hh_mm_ss": "00:00:00"}
    df = pd.DataFrame({c: fixed[c] if c in fixed else values(c, ROWS, rng) for c in columns if not COUNT.fullmatch(c)}, index=range(ROWS))
    if step == "month":                                     # a monthly table has a row for every month, many of them empty
        df.loc[ROWS - 1, [c for c in df.columns if c in measured_all(columns)]] = np.nan
    counts = {c: np.where(df[COUNT.fullmatch(c).group(1)].isna(), 0, rng.integers(3, 30, ROWS)) for c in columns if COUNT.fullmatch(c)}
    df = pd.concat([df, pd.DataFrame(counts, index=df.index)], axis=1)[columns]
    text = [c for c in columns if isinstance(fixed.get(c), str)]
    return df.astype({c: "string" for c in text} | {c: "Int32" for c in columns if COUNT.fullmatch(c) or c in WHOLE})


def measured_all(columns):
    """The measured columns of a monthly table: those with a NUM_DAYS_ column."""
    return [c for c in columns if "NUM_DAYS_" + c in columns]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(0)                          # the same tables on every run
    for name, (columns, step, level) in TABLES.items():
        scan = "Almucantar" if "Almucantar" in name else "Hybrid"
        df = pd.concat([site_table(site, columns, step, level, scan, "Lunar" in name, rng) for site in SITES], ignore_index=True)
        df.to_parquet(OUT / name, compression="zstd", index=False)
        print(f"{name:50s} {len(df)} rows, {df.shape[1]} columns")
    print(f"\nwrote {len(TABLES)} dummy tables to {OUT}")


if __name__ == "__main__":
    main()
