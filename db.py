"""SQLite database initialization, schema management, and demo seed data for TrackX."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from werkzeug.security import generate_password_hash


DEFAULT_DB_PATH = Path(__file__).resolve().parent / "trackx.db"


def get_db_path() -> str:
    """Return the configured SQLite database file path."""
    return os.environ.get("TRACKX_DB_PATH", str(DEFAULT_DB_PATH))


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    """Create a SQLite connection with row factory and foreign keys enabled."""
    conn = sqlite3.connect(db_path or get_db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: str | None = None, seed: bool = True) -> None:
    """Initialize all TrackX tables and optionally populate demo data if empty."""
    conn = get_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                account_type TEXT NOT NULL DEFAULT 'personal',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS vehicles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                plate_number TEXT NOT NULL,
                make TEXT NOT NULL,
                model TEXT NOT NULL,
                year INTEGER NOT NULL,
                vin TEXT DEFAULT '',
                fuel_type TEXT NOT NULL DEFAULT 'Petrol',
                tank_capacity_liters REAL NOT NULL DEFAULT 50.0,
                odometer_km REAL NOT NULL DEFAULT 0.0,
                geofence_lat REAL,
                geofence_lng REAL,
                geofence_radius_m REAL NOT NULL DEFAULT 5000.0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS telemetry_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vehicle_id INTEGER NOT NULL,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                location_name TEXT NOT NULL,
                speed_kmh REAL NOT NULL DEFAULT 0.0,
                heading_deg INTEGER NOT NULL DEFAULT 0,
                ignition_on INTEGER NOT NULL DEFAULT 0,
                fuel_level_pct REAL NOT NULL,
                fuel_liters REAL NOT NULL,
                estimated_range_km REAL NOT NULL,
                engine_temp_c REAL NOT NULL,
                battery_voltage REAL NOT NULL,
                oil_life_pct REAL NOT NULL,
                brake_health_pct REAL NOT NULL,
                tire_fl_psi REAL NOT NULL,
                tire_fr_psi REAL NOT NULL,
                tire_rl_psi REAL NOT NULL,
                tire_rr_psi REAL NOT NULL,
                coolant_ok INTEGER NOT NULL DEFAULT 1,
                dtc_code TEXT NOT NULL DEFAULT 'NONE',
                health_score INTEGER NOT NULL,
                condition_status TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                FOREIGN KEY (vehicle_id) REFERENCES vehicles (id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS fuel_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vehicle_id INTEGER NOT NULL,
                liters REAL NOT NULL,
                cost REAL NOT NULL,
                price_per_liter REAL NOT NULL,
                odometer_km REAL NOT NULL,
                station_name TEXT NOT NULL,
                full_tank INTEGER NOT NULL DEFAULT 1,
                logged_at TEXT NOT NULL,
                notes TEXT DEFAULT '',
                FOREIGN KEY (vehicle_id) REFERENCES vehicles (id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS maintenance_expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vehicle_id INTEGER NOT NULL,
                service_date TEXT NOT NULL,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                workshop_name TEXT NOT NULL,
                odometer_km REAL NOT NULL,
                parts_cost REAL NOT NULL DEFAULT 0.0,
                labor_cost REAL NOT NULL DEFAULT 0.0,
                total_cost REAL NOT NULL,
                next_due_km REAL,
                next_due_date TEXT,
                invoice_ref TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Completed',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (vehicle_id) REFERENCES vehicles (id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vehicle_id INTEGER NOT NULL,
                alert_type TEXT NOT NULL,
                severity TEXT NOT NULL,
                message TEXT NOT NULL,
                is_acknowledged INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (vehicle_id) REFERENCES vehicles (id) ON DELETE CASCADE
            );
            """
        )
        conn.commit()

        if seed:
            existing = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            if existing == 0:
                _seed_demo_data(conn)
    finally:
        conn.close()


def compute_health_metrics(data: dict) -> tuple[int, str]:
    """Compute overall vehicle health score (0-100) and condition status from sensor inputs."""
    score = 100

    engine_temp = float(data["engine_temp_c"])
    if engine_temp >= 108:
        score -= 35
    elif engine_temp >= 98:
        score -= 15

    battery = float(data["battery_voltage"])
    if battery < 11.8:
        score -= 25
    elif battery < 12.2:
        score -= 10

    oil_life = float(data["oil_life_pct"])
    if oil_life <= 15:
        score -= 20
    elif oil_life <= 30:
        score -= 8

    brake_health = float(data["brake_health_pct"])
    if brake_health <= 20:
        score -= 20
    elif brake_health <= 35:
        score -= 8

    tires = [
        float(data["tire_fl_psi"]),
        float(data["tire_fr_psi"]),
        float(data["tire_rl_psi"]),
        float(data["tire_rr_psi"]),
    ]
    for psi in tires:
        if psi < 26 or psi > 42:
            score -= 10
        elif psi < 29 or psi > 38:
            score -= 4

    if not int(data.get("coolant_ok", 1)):
        score -= 15

    dtc = str(data.get("dtc_code", "NONE")).strip().upper()
    if dtc and dtc != "NONE":
        score -= 20

    score = max(0, min(100, int(round(score))))
    if score < 60:
        status = "Critical"
    elif score < 82:
        status = "Warning"
    else:
        status = "Normal"
    return score, status


def _iso_ago(hours: float = 0, days: int = 0) -> str:
    dt = datetime.now(timezone.utc) - timedelta(days=days, hours=hours)
    return dt.replace(microsecond=0).isoformat()


def _seed_demo_data(conn: sqlite3.Connection) -> None:
    """Populate realistic demo accounts, vehicles, telemetry trails, fuel logs, maintenance expenses, and alerts."""
    now = _iso_ago(0)

    # Demo user 1: Personal vehicle owner (2 vehicles)
    cur = conn.execute(
        """
        INSERT INTO users (name, email, password_hash, account_type, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        ("Aarav Mehta", "owner@trackx.io", generate_password_hash("trackx123"), "personal", now),
    )
    owner_id = cur.lastrowid

    # Demo user 2: Small fleet operator (2 commercial vehicles)
    cur = conn.execute(
        """
        INSERT INTO users (name, email, password_hash, account_type, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        ("TrackX Fleet Ops", "fleet@trackx.io", generate_password_hash("fleet123"), "fleet", now),
    )
    fleet_id = cur.lastrowid

    vehicles_seed = [
        # Owner vehicles
        {
            "user_id": owner_id,
            "name": "City Commuter Sedan",
            "plate_number": "DL-08-TX-4821",
            "make": "Honda",
            "model": "Civic ZX",
            "year": 2023,
            "vin": "2HGFE2F59PH501482",
            "fuel_type": "Petrol",
            "tank_capacity_liters": 47.0,
            "odometer_km": 24860.0,
            "geofence_lat": 28.6139,
            "geofence_lng": 77.2090,
            "geofence_radius_m": 8000.0,
        },
        {
            "user_id": owner_id,
            "name": "Weekend Highway SUV",
            "plate_number": "DL-01-TX-9034",
            "make": "Hyundai",
            "model": "Creta SX",
            "year": 2022,
            "vin": "MALC381CLNM409034",
            "fuel_type": "Diesel",
            "tank_capacity_liters": 50.0,
            "odometer_km": 41320.0,
            "geofence_lat": 28.5355,
            "geofence_lng": 77.3910,
            "geofence_radius_m": 10000.0,
        },
        # Fleet vehicles
        {
            "user_id": fleet_id,
            "name": "Cargo Van Alpha",
            "plate_number": "MH-12-TX-1102",
            "make": "Tata",
            "model": "Winger Cargo",
            "year": 2023,
            "vin": "MAT456102P9A1102",
            "fuel_type": "Diesel",
            "tank_capacity_liters": 60.0,
            "odometer_km": 68450.0,
            "geofence_lat": 19.0760,
            "geofence_lng": 72.8777,
            "geofence_radius_m": 12000.0,
        },
        {
            "user_id": fleet_id,
            "name": "Express Delivery Pickup",
            "plate_number": "MH-14-TX-7749",
            "make": "Mahindra",
            "model": "Bolero Pik-Up",
            "year": 2021,
            "vin": "MA1ZN2GHKM2D7749",
            "fuel_type": "Diesel",
            "tank_capacity_liters": 57.0,
            "odometer_km": 92110.0,
            "geofence_lat": 18.5204,
            "geofence_lng": 73.8567,
            "geofence_radius_m": 15000.0,
        },
    ]

    vehicle_ids: list[int] = []
    for v in vehicles_seed:
        c = conn.execute(
            """
            INSERT INTO vehicles (
                user_id, name, plate_number, make, model, year, vin, fuel_type,
                tank_capacity_liters, odometer_km, geofence_lat, geofence_lng, geofence_radius_m, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                v["user_id"],
                v["name"],
                v["plate_number"],
                v["make"],
                v["model"],
                v["year"],
                v["vin"],
                v["fuel_type"],
                v["tank_capacity_liters"],
                v["odometer_km"],
                v["geofence_lat"],
                v["geofence_lng"],
                v["geofence_radius_m"],
                now,
            ),
        )
        vehicle_ids.append(c.lastrowid)

    # Telemetry trails per vehicle (8 points each over recent hours)
    telemetry_profiles = [
        # Vehicle 1: Healthy Honda Civic around Connaught Place / India Gate, New Delhi
        [
            (28.6315, 77.2167, "Connaught Place Outer Circle, New Delhi", 38, 125, 1, 76, 88, 12.7, 78, 82, 33, 33, 32, 32, 1, "NONE", 7),
            (28.6260, 77.2195, "Barakhamba Road, New Delhi", 44, 140, 1, 74, 89, 12.7, 78, 82, 33, 33, 32, 32, 1, "NONE", 6),
            (28.6195, 77.2242, "Mandi House Circle, New Delhi", 31, 155, 1, 72, 90, 12.7, 78, 82, 33, 33, 32, 32, 1, "NONE", 5),
            (28.6129, 77.2295, "India Gate C-Hexagon, New Delhi", 48, 175, 1, 69, 91, 12.6, 77, 81, 33, 33, 32, 32, 1, "NONE", 4),
            (28.6042, 77.2240, "Khan Market Zone, New Delhi", 26, 210, 1, 67, 91, 12.6, 77, 81, 33, 33, 32, 32, 1, "NONE", 3),
            (28.6088, 77.2112, "Lodhi Road Junction, New Delhi", 52, 290, 1, 65, 92, 12.6, 77, 81, 33, 33, 32, 32, 1, "NONE", 2),
            (28.6139, 77.2090, "Central Secretariat Metro Gate 2", 29, 345, 1, 64, 90, 12.6, 77, 81, 33, 33, 32, 32, 1, "NONE", 1),
            (28.6172, 77.2136, "Janpath Avenue Parking Bay, New Delhi", 0, 12, 0, 63, 86, 12.6, 77, 81, 33, 33, 32, 32, 1, "NONE", 0.2),
        ],
        # Vehicle 2: Hyundai Creta with LOW FUEL & low rear-left tire pressure warning
        [
            (28.5700, 77.3210, "DND Flyway Entry, Noida", 64, 110, 1, 29, 92, 12.4, 42, 61, 33, 33, 28, 33, 1, "NONE", 6),
            (28.5562, 77.3450, "Sector 18 Market Link Rd, Noida", 42, 118, 1, 25, 94, 12.4, 42, 61, 33, 33, 27, 33, 1, "NONE", 4),
            (28.5450, 77.3680, "Sector 37 Botanical Garden Rd", 55, 105, 1, 21, 95, 12.3, 41, 60, 33, 32, 27, 33, 1, "NONE", 2),
            (28.5355, 77.3910, "Noida Expressway Sector 44", 68, 130, 1, 16, 97, 12.2, 41, 60, 33, 32, 26, 33, 1, "NONE", 0.5),
        ],
        # Vehicle 3: Fleet Cargo Van Alpha in Mumbai
        [
            (19.1136, 72.8697, "Andheri East MIDC Hub, Mumbai", 34, 180, 1, 82, 88, 12.7, 68, 74, 38, 38, 40, 40, 1, "NONE", 5),
            (19.0910, 72.8740, "BKC Connector, Mumbai", 49, 175, 1, 79, 91, 12.6, 68, 74, 38, 38, 40, 40, 1, "NONE", 3),
            (19.0760, 72.8777, "Kurla Logistics Depot, Mumbai", 18, 160, 1, 75, 90, 12.6, 67, 74, 38, 38, 40, 40, 1, "NONE", 0.3),
        ],
        # Vehicle 4: Fleet Pickup with high engine temp + DTC fault in Pune
        [
            (18.5679, 73.9143, "Viman Nagar Hub, Pune", 45, 220, 1, 44, 96, 12.1, 24, 34, 36, 36, 35, 34, 1, "NONE", 4),
            (18.5410, 73.8820, "Bund Garden Road, Pune", 32, 235, 1, 40, 103, 11.9, 23, 33, 36, 36, 34, 34, 0, "P0118", 2),
            (18.5204, 73.8567, "Shivajinagar Transit Point, Pune", 24, 240, 1, 37, 109, 11.7, 22, 33, 36, 36, 34, 34, 0, "P0118", 0.1),
        ],
    ]

    for idx, vid in enumerate(vehicle_ids):
        cap = vehicles_seed[idx]["tank_capacity_liters"]
        for row in telemetry_profiles[idx]:
            (
                lat, lng, loc_name, spd, hdg, ign, fuel_pct, temp, batt, oil, brake,
                tfl, tfr, trl, trr, cool, dtc, hrs_ago
            ) = row
            fuel_liters = round(cap * (fuel_pct / 100.0), 2)
            est_range = round(fuel_liters * (14.5 if vehicles_seed[idx]["fuel_type"] == "Petrol" else 16.0), 1)
            payload = {
                "engine_temp_c": temp,
                "battery_voltage": batt,
                "oil_life_pct": oil,
                "brake_health_pct": brake,
                "tire_fl_psi": tfl,
                "tire_fr_psi": tfr,
                "tire_rl_psi": trl,
                "tire_rr_psi": trr,
                "coolant_ok": cool,
                "dtc_code": dtc,
            }
            h_score, c_status = compute_health_metrics(payload)
            conn.execute(
                """
                INSERT INTO telemetry_logs (
                    vehicle_id, latitude, longitude, location_name, speed_kmh, heading_deg,
                    ignition_on, fuel_level_pct, fuel_liters, estimated_range_km,
                    engine_temp_c, battery_voltage, oil_life_pct, brake_health_pct,
                    tire_fl_psi, tire_fr_psi, tire_rl_psi, tire_rr_psi, coolant_ok,
                    dtc_code, health_score, condition_status, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    vid, lat, lng, loc_name, spd, hdg, ign, fuel_pct, fuel_liters, est_range,
                    temp, batt, oil, brake, tfl, tfr, trl, trr, cool, dtc, h_score, c_status,
                    _iso_ago(hours=hrs_ago),
                ),
            )

    # Fuel Logs
    fuel_seed = [
        (vehicle_ids[0], 34.5, 3346.50, 97.0, 24180, "IndianOil XP95, Janpath", 1, 14, "Highway top-up"),
        (vehicle_ids[0], 29.0, 2813.00, 97.0, 24610, "Shell Fuel Station, Ring Rd", 1, 4, "Weekly commute refill"),
        (vehicle_ids[1], 42.0, 3780.00, 90.0, 40590, "HPCL Club, Noida Sec-18", 1, 18, "Full tank before trip"),
        (vehicle_ids[1], 36.0, 3240.00, 90.0, 41020, "BPCL Highway Plaza", 1, 7, "Diesel refill"),
        (vehicle_ids[2], 48.0, 4320.00, 90.0, 67890, "IOCL Fleet Hub, Andheri", 1, 5, "Fleet card billing"),
        (vehicle_ids[3], 45.0, 4050.00, 90.0, 91640, "HPCL Commercial, Pune", 1, 3, "Delivery shift refill"),
    ]
    for f in fuel_seed:
        conn.execute(
            """
            INSERT INTO fuel_logs (
                vehicle_id, liters, cost, price_per_liter, odometer_km, station_name, full_tank, logged_at, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f[0], f[1], f[2], f[3], f[4], f[5], f[6], _iso_ago(days=f[7]), f[8]),
        )

    # Maintenance & Expenses Logs
    maint_seed = [
        (
            vehicle_ids[0], "2026-08-18", "Oil Change", "Synthetic Engine Oil & Filter Service",
            "Prime Honda Authorized Service", 20100, 3450.0, 1400.0, 4850.0,
            30000, "2027-02-18", "INV-HN-8821", "Completed", "0W-20 synthetic oil, oil filter, washer replacement",
        ),
        (
            vehicle_ids[0], "2026-10-05", "Tire Service", "4-Wheel Alignment, Balancing & Rotation",
            "MRF T&S Precision Care", 22950, 400.0, 1450.0, 1850.0,
            32000, "2027-04-05", "INV-MRF-304", "Completed", "Nitrogen fill + laser wheel alignment",
        ),
        (
            vehicle_ids[0], "2026-11-19", "Scheduled Inspection", "25,000 km Multi-Point Health Check & AC Cabin Filter",
            "Prime Honda Authorized Service", 24500, 1250.0, 950.0, 2200.0,
            35000, "2027-05-19", "INV-HN-9410", "Completed", "Battery load test passed, cabin HEPA filter changed",
        ),
        (
            vehicle_ids[1], "2026-07-12", "Brake Service", "Front Brake Pads & Rotor Skimming",
            "Hyundai Promise Workshop, Noida", 36200, 4600.0, 1800.0, 6400.0,
            55000, "2027-07-12", "INV-HY-4412", "Completed", "OEM brake pads replaced, brake fluid bleed",
        ),
        (
            vehicle_ids[1], "2026-10-28", "Battery & Electrical", "Amaron Pro AGM Battery Replacement",
            "AutoCare Battery Point", 40100, 6800.0, 400.0, 7200.0,
            None, "2029-10-28", "INV-AC-1190", "Completed", "36-month warranty registered",
        ),
        (
            vehicle_ids[1], "2026-12-15", "Tire Service", "Rear-Left Tire Puncture & Valve Check",
            "Sector 18 PitStop", 41350, 350.0, 450.0, 800.0,
            None, None, "EST-PS-09", "Scheduled", "Scheduled check for slow air leak on RL wheel",
        ),
        (
            vehicle_ids[2], "2026-11-02", "Oil Change", "Commercial Diesel 15W-40 Service & Fuel Filter",
            "Tata Motors Fleet Care, Andheri", 65000, 4900.0, 2100.0, 7000.0,
            75000, "2027-03-02", "INV-TM-7102", "Completed", "Primary + secondary fuel filters replaced",
        ),
        (
            vehicle_ids[3], "2026-11-25", "Engine & Transmission", "Coolant Hose & Thermostat Inspection",
            "Sahyadri Auto Works, Pune", 91200, 2800.0, 1600.0, 4400.0,
            95000, "2027-01-25", "INV-SW-5519", "In Progress", "Coolant sensor P0118 flagged for replacement",
        ),
    ]
    for m in maint_seed:
        conn.execute(
            """
            INSERT INTO maintenance_expenses (
                vehicle_id, service_date, category, title, workshop_name, odometer_km,
                parts_cost, labor_cost, total_cost, next_due_km, next_due_date,
                invoice_ref, status, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (*m, now),
        )

    # Smart Alerts
    alerts_seed = [
        (vehicle_ids[1], "LOW_FUEL", "warning", "Fuel level dropped to 16% (~128 km range remaining). Refill recommended soon.", 0, _iso_ago(hours=0.5)),
        (vehicle_ids[1], "TIRE_PRESSURE", "warning", "Rear-left tire pressure is low (26 PSI). Recommended: 32 PSI.", 0, _iso_ago(hours=0.5)),
        (vehicle_ids[3], "ENGINE_TEMP", "critical", "Engine temperature critical at 109°C! Pull over safely and inspect coolant.", 0, _iso_ago(hours=0.1)),
        (vehicle_ids[3], "DTC_FAULT", "critical", "Diagnostic Trouble Code P0118 (Engine Coolant Temp Circuit High) detected.", 0, _iso_ago(hours=0.1)),
        (vehicle_ids[3], "BATTERY_LOW", "warning", "Battery voltage low at 11.7V. Alternator/battery check advised.", 0, _iso_ago(hours=0.1)),
        (vehicle_ids[0], "MAINTENANCE_DUE", "info", "All systems nominal. Next scheduled service at 30,000 km (5,140 km left).", 1, _iso_ago(days=2)),
    ]
    for a in alerts_seed:
        conn.execute(
            """
            INSERT INTO alerts (vehicle_id, alert_type, severity, message, is_acknowledged, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            a,
        )

    conn.commit()
