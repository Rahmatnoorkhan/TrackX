"""Telemetry ingestion, threshold analysis, geofencing, and simulation helpers for TrackX."""

from __future__ import annotations

import math
import random
import sqlite3
from datetime import datetime, timezone

from db import compute_health_metrics


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance between two GPS coordinates in meters."""
    r = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def _insert_alert_if_recent_missing(
    conn: sqlite3.Connection,
    vehicle_id: int,
    alert_type: str,
    severity: str,
    message: str,
    now_iso: str,
) -> dict | None:
    """Insert an unacknowledged alert unless an identical unacknowledged alert already exists."""
    existing = conn.execute(
        """
        SELECT id FROM alerts
        WHERE vehicle_id = ? AND alert_type = ? AND is_acknowledged = 0
        LIMIT 1
        """,
        (vehicle_id, alert_type),
    ).fetchone()
    if existing:
        conn.execute(
            "UPDATE alerts SET severity = ?, message = ?, created_at = ? WHERE id = ?",
            (severity, message, now_iso, existing["id"]),
        )
        return {"id": existing["id"], "alert_type": alert_type, "severity": severity, "message": message}

    cur = conn.execute(
        """
        INSERT INTO alerts (vehicle_id, alert_type, severity, message, is_acknowledged, created_at)
        VALUES (?, ?, ?, ?, 0, ?)
        """,
        (vehicle_id, alert_type, severity, message, now_iso),
    )
    return {"id": cur.lastrowid, "alert_type": alert_type, "severity": severity, "message": message}


def evaluate_and_store_telemetry(
    conn: sqlite3.Connection,
    vehicle: sqlite3.Row,
    payload: dict,
    odometer_delta_km: float = 0.0,
) -> dict:
    """
    Execute the TrackX workflow:
    Collect -> Store -> Analyze thresholds -> Trigger Smart Alerts.
    """
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    tank_cap = float(vehicle["tank_capacity_liters"])
    fuel_pct = max(0.0, min(100.0, float(payload["fuel_level_pct"])))
    fuel_liters = round(tank_cap * (fuel_pct / 100.0), 2)
    efficiency = 14.5 if vehicle["fuel_type"] == "Petrol" else 16.0
    est_range = round(fuel_liters * efficiency, 1)

    health_score, condition_status = compute_health_metrics(payload)

    cur = conn.execute(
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
            vehicle["id"],
            float(payload["latitude"]),
            float(payload["longitude"]),
            str(payload.get("location_name", "Live GPS Fix")),
            float(payload.get("speed_kmh", 0.0)),
            int(payload.get("heading_deg", 0)),
            int(payload.get("ignition_on", 1)),
            round(fuel_pct, 1),
            fuel_liters,
            est_range,
            round(float(payload["engine_temp_c"]), 1),
            round(float(payload["battery_voltage"]), 2),
            round(float(payload["oil_life_pct"]), 1),
            round(float(payload["brake_health_pct"]), 1),
            round(float(payload["tire_fl_psi"]), 1),
            round(float(payload["tire_fr_psi"]), 1),
            round(float(payload["tire_rl_psi"]), 1),
            round(float(payload["tire_rr_psi"]), 1),
            int(payload.get("coolant_ok", 1)),
            str(payload.get("dtc_code", "NONE")).strip().upper() or "NONE",
            health_score,
            condition_status,
            now_iso,
        ),
    )
    telemetry_id = cur.lastrowid

    if odometer_delta_km > 0:
        conn.execute(
            "UPDATE vehicles SET odometer_km = ROUND(odometer_km + ?, 1) WHERE id = ?",
            (odometer_delta_km, vehicle["id"]),
        )

    generated_alerts: list[dict] = []

    if fuel_pct <= 10:
        a = _insert_alert_if_recent_missing(
            conn,
            vehicle["id"],
            "LOW_FUEL",
            "critical",
            f"Critical fuel level at {fuel_pct:.0f}% (~{est_range:.0f} km range). Refuel immediately.",
            now_iso,
        )
        if a:
            generated_alerts.append(a)
    elif fuel_pct <= 20:
        a = _insert_alert_if_recent_missing(
            conn,
            vehicle["id"],
            "LOW_FUEL",
            "warning",
            f"Fuel level is low at {fuel_pct:.0f}% (~{est_range:.0f} km range remaining).",
            now_iso,
        )
        if a:
            generated_alerts.append(a)

    temp = float(payload["engine_temp_c"])
    if temp >= 108:
        a = _insert_alert_if_recent_missing(
            conn,
            vehicle["id"],
            "ENGINE_TEMP",
            "critical",
            f"Engine overheating at {temp:.1f}°C! Stop safely and inspect coolant system.",
            now_iso,
        )
        if a:
            generated_alerts.append(a)
    elif temp >= 98:
        a = _insert_alert_if_recent_missing(
            conn,
            vehicle["id"],
            "ENGINE_TEMP",
            "warning",
            f"Engine temperature elevated at {temp:.1f}°C. Monitor cooling load.",
            now_iso,
        )
        if a:
            generated_alerts.append(a)

    batt = float(payload["battery_voltage"])
    if batt < 11.8:
        a = _insert_alert_if_recent_missing(
            conn,
            vehicle["id"],
            "BATTERY_LOW",
            "critical",
            f"Battery voltage critically low ({batt:.2f}V). Risk of ignition failure.",
            now_iso,
        )
        if a:
            generated_alerts.append(a)
    elif batt < 12.2:
        a = _insert_alert_if_recent_missing(
            conn,
            vehicle["id"],
            "BATTERY_LOW",
            "warning",
            f"Battery voltage below optimal ({batt:.2f}V). Schedule battery test.",
            now_iso,
        )
        if a:
            generated_alerts.append(a)

    tires = {
        "Front-Left": float(payload["tire_fl_psi"]),
        "Front-Right": float(payload["tire_fr_psi"]),
        "Rear-Left": float(payload["tire_rl_psi"]),
        "Rear-Right": float(payload["tire_rr_psi"]),
    }
    low_tires = [f"{name} ({psi:.0f} PSI)" for name, psi in tires.items() if psi < 28]
    if low_tires:
        a = _insert_alert_if_recent_missing(
            conn,
            vehicle["id"],
            "TIRE_PRESSURE",
            "warning",
            f"Low tire pressure detected on {', '.join(low_tires)}.",
            now_iso,
        )
        if a:
            generated_alerts.append(a)

    if float(payload["oil_life_pct"]) <= 20:
        a = _insert_alert_if_recent_missing(
            conn,
            vehicle["id"],
            "OIL_LOW",
            "warning",
            f"Engine oil life down to {float(payload['oil_life_pct']):.0f}%. Plan oil change.",
            now_iso,
        )
        if a:
            generated_alerts.append(a)

    dtc = str(payload.get("dtc_code", "NONE")).strip().upper()
    if dtc and dtc != "NONE":
        a = _insert_alert_if_recent_missing(
            conn,
            vehicle["id"],
            "DTC_FAULT",
            "critical",
            f"OBD-II diagnostic fault code {dtc} reported by vehicle ECU.",
            now_iso,
        )
        if a:
            generated_alerts.append(a)

    if vehicle["geofence_lat"] is not None and vehicle["geofence_lng"] is not None:
        dist_m = haversine_meters(
            float(payload["latitude"]),
            float(payload["longitude"]),
            float(vehicle["geofence_lat"]),
            float(vehicle["geofence_lng"]),
        )
        radius_m = float(vehicle["geofence_radius_m"] or 5000.0)
        if dist_m > radius_m:
            a = _insert_alert_if_recent_missing(
                conn,
                vehicle["id"],
                "GEOFENCE_BREACH",
                "warning",
                f"Vehicle exited safe geofence ({dist_m/1000:.2f} km from center, limit {radius_m/1000:.1f} km).",
                now_iso,
            )
            if a:
                generated_alerts.append(a)

    conn.commit()
    row = conn.execute("SELECT * FROM telemetry_logs WHERE id = ?", (telemetry_id,)).fetchone()
    return {
        "telemetry": dict(row),
        "generated_alerts": generated_alerts,
    }


def simulate_next_telemetry(
    conn: sqlite3.Connection,
    vehicle: sqlite3.Row,
    mode: str = "drive",
) -> dict:
    """
    Generate realistic simulated GPS/sensor telemetry from the vehicle's latest state.
    Modes: 'drive', 'low_fuel', 'overheat', 'geofence_exit', 'restore_healthy'.
    """
    latest = conn.execute(
        "SELECT * FROM telemetry_logs WHERE vehicle_id = ? ORDER BY id DESC LIMIT 1",
        (vehicle["id"],),
    ).fetchone()

    base_lat = float(latest["latitude"]) if latest else float(vehicle["geofence_lat"] or 28.6139)
    base_lng = float(latest["longitude"]) if latest else float(vehicle["geofence_lng"] or 77.2090)
    fuel_pct = float(latest["fuel_level_pct"]) if latest else 72.0
    temp = float(latest["engine_temp_c"]) if latest else 88.0
    batt = float(latest["battery_voltage"]) if latest else 12.6
    oil = float(latest["oil_life_pct"]) if latest else 75.0
    brake = float(latest["brake_health_pct"]) if latest else 80.0
    tfl = float(latest["tire_fl_psi"]) if latest else 33.0
    tfr = float(latest["tire_fr_psi"]) if latest else 33.0
    trl = float(latest["tire_rl_psi"]) if latest else 32.0
    trr = float(latest["tire_rr_psi"]) if latest else 32.0
    coolant = int(latest["coolant_ok"]) if latest else 1
    dtc = str(latest["dtc_code"]) if latest else "NONE"
    heading = int(latest["heading_deg"]) if latest else 90

    odometer_delta = 0.0
    location_name = "Simulated GPS Corridor"

    if mode == "drive":
        heading = (heading + random.randint(-25, 25)) % 360
        rad = math.radians(heading)
        step_deg = random.uniform(0.0025, 0.0065)
        new_lat = base_lat + math.cos(rad) * step_deg
        new_lng = base_lng + math.sin(rad) * step_deg
        speed = round(random.uniform(28.0, 64.0), 1)
        ignition = 1
        fuel_pct = max(4.0, fuel_pct - random.uniform(0.4, 1.3))
        temp = min(96.0, max(82.0, temp + random.uniform(-1.5, 2.0)))
        batt = round(min(13.2, max(12.2, batt + random.uniform(-0.05, 0.08))), 2)
        oil = max(5.0, oil - 0.1)
        odometer_delta = round(random.uniform(0.6, 2.1), 1)
        location_name = f"Live Route Segment ({new_lat:.4f}, {new_lng:.4f})"
    elif mode == "low_fuel":
        new_lat, new_lng = base_lat + 0.0018, base_lng + 0.0014
        speed, ignition = 41.0, 1
        fuel_pct = 9.0
        odometer_delta = 0.9
        location_name = "Highway Stretch - Low Fuel Alert Zone"
    elif mode == "overheat":
        new_lat, new_lng = base_lat + 0.0011, base_lng - 0.0012
        speed, ignition = 22.0, 1
        temp = 110.5
        coolant = 0
        dtc = "P0118"
        odometer_delta = 0.4
        location_name = "Traffic Congestion Zone - Thermal Spike"
    elif mode == "geofence_exit":
        center_lat = float(vehicle["geofence_lat"] or base_lat)
        center_lng = float(vehicle["geofence_lng"] or base_lng)
        radius_m = float(vehicle["geofence_radius_m"] or 5000.0)
        # Move ~1.35x radius north-east
        deg_offset = ((radius_m * 1.35) / 111000.0)
        new_lat = center_lat + deg_offset
        new_lng = center_lng + deg_offset * 0.4
        speed, ignition = 58.0, 1
        odometer_delta = 2.5
        location_name = "Outside Geofence Perimeter"
    elif mode == "restore_healthy":
        new_lat = float(vehicle["geofence_lat"] or base_lat)
        new_lng = float(vehicle["geofence_lng"] or base_lng)
        speed, ignition = 0.0, 0
        fuel_pct = 85.0
        temp = 86.0
        batt = 12.7
        oil = 88.0
        brake = 86.0
        tfl = tfr = trl = trr = 33.0
        coolant = 1
        dtc = "NONE"
        location_name = "Home / Base Station (Post-Service Check)"
    else:
        new_lat, new_lng = base_lat, base_lng
        speed, ignition = 0.0, 0

    payload = {
        "latitude": round(new_lat, 6),
        "longitude": round(new_lng, 6),
        "location_name": location_name,
        "speed_kmh": speed,
        "heading_deg": heading,
        "ignition_on": ignition,
        "fuel_level_pct": fuel_pct,
        "engine_temp_c": temp,
        "battery_voltage": batt,
        "oil_life_pct": oil,
        "brake_health_pct": brake,
        "tire_fl_psi": tfl,
        "tire_fr_psi": tfr,
        "tire_rl_psi": trl,
        "tire_rr_psi": trr,
        "coolant_ok": coolant,
        "dtc_code": dtc,
    }
    return evaluate_and_store_telemetry(conn, vehicle, payload, odometer_delta_km=odometer_delta)
