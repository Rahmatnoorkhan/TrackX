"""TrackX - Smart Vehicle Tracking, Health, Fuel & Maintenance Expense Monitoring System."""

from __future__ import annotations

import csv
import io
import os
from collections import defaultdict
from datetime import datetime, timezone
from functools import wraps

from flask import (
    Flask,
    Response,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from db import get_connection, init_db
from telemetry import (
    evaluate_and_store_telemetry,
    haversine_meters,
    simulate_next_telemetry,
)


def create_app(db_path: str | None = None, seed: bool = True) -> Flask:
    """Create and configure the TrackX Flask application."""
    app = Flask(__name__)
    app.secret_key = os.environ.get("TRACKX_SECRET_KEY", "trackx-smart-vehicle-monitoring-dev-key")
    if db_path:
        os.environ["TRACKX_DB_PATH"] = db_path

    init_db(db_path=db_path, seed=seed)

    def login_required_api(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                return jsonify({"error": "Authentication required"}), 401
            return fn(*args, **kwargs)

        return wrapper

    def get_owned_vehicle(conn, vehicle_id: int, user_id: int):
        return conn.execute(
            "SELECT * FROM vehicles WHERE id = ? AND user_id = ?",
            (vehicle_id, user_id),
        ).fetchone()

    # ------------------------------------------------------------------
    # Page Routes
    # ------------------------------------------------------------------
    @app.route("/")
    def index():
        if "user_id" in session:
            return redirect(url_for("dashboard"))
        return render_template("auth.html")

    @app.route("/login")
    def login_page():
        if "user_id" in session:
            return redirect(url_for("dashboard"))
        return render_template("auth.html")

    @app.route("/dashboard")
    def dashboard():
        if "user_id" not in session:
            return redirect(url_for("login_page"))
        return render_template("dashboard.html")

    # ------------------------------------------------------------------
    # Authentication API
    # ------------------------------------------------------------------
    @app.route("/api/auth/register", methods=["POST"])
    def api_register():
        data = request.get_json(silent=True) or {}
        name = str(data.get("name", "")).strip()
        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))
        account_type = str(data.get("account_type", "personal")).strip().lower()
        if account_type not in {"personal", "fleet"}:
            account_type = "personal"

        if not name or not email or len(password) < 6:
            return jsonify({"error": "Name, valid email, and password (min 6 chars) are required."}), 400

        conn = get_connection()
        try:
            existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if existing:
                return jsonify({"error": "An account with this email already exists."}), 409

            now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            cur = conn.execute(
                """
                INSERT INTO users (name, email, password_hash, account_type, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (name, email, generate_password_hash(password), account_type, now_iso),
            )
            user_id = cur.lastrowid

            # Optional starter vehicle during signup
            plate = str(data.get("plate_number", "")).strip().upper()
            v_name = str(data.get("vehicle_name", "")).strip()
            if plate or v_name:
                make = str(data.get("make", "Generic")).strip() or "Generic"
                model = str(data.get("model", "Vehicle")).strip() or "Vehicle"
                year = int(data.get("year") or 2024)
                fuel_type = str(data.get("fuel_type", "Petrol")).strip() or "Petrol"
                tank_cap = float(data.get("tank_capacity_liters") or 48.0)
                odometer = float(data.get("odometer_km") or 1200.0)
                v_cur = conn.execute(
                    """
                    INSERT INTO vehicles (
                        user_id, name, plate_number, make, model, year, vin, fuel_type,
                        tank_capacity_liters, odometer_km, geofence_lat, geofence_lng, geofence_radius_m, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        v_name or f"{make} {model}",
                        plate or "NEW-TX-001",
                        make,
                        model,
                        year,
                        "",
                        fuel_type,
                        tank_cap,
                        odometer,
                        28.6139,
                        77.2090,
                        8000.0,
                        now_iso,
                    ),
                )
                vehicle_row = conn.execute("SELECT * FROM vehicles WHERE id = ?", (v_cur.lastrowid,)).fetchone()
                evaluate_and_store_telemetry(
                    conn,
                    vehicle_row,
                    {
                        "latitude": 28.6139,
                        "longitude": 77.2090,
                        "location_name": "Initial Registration Location",
                        "speed_kmh": 0,
                        "heading_deg": 0,
                        "ignition_on": 0,
                        "fuel_level_pct": 78.0,
                        "engine_temp_c": 85.0,
                        "battery_voltage": 12.7,
                        "oil_life_pct": 95.0,
                        "brake_health_pct": 95.0,
                        "tire_fl_psi": 33.0,
                        "tire_fr_psi": 33.0,
                        "tire_rl_psi": 33.0,
                        "tire_rr_psi": 33.0,
                        "coolant_ok": 1,
                        "dtc_code": "NONE",
                    },
                )

            conn.commit()
            session["user_id"] = user_id
            user = conn.execute(
                "SELECT id, name, email, account_type, created_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            return jsonify({"user": dict(user)}), 201
        finally:
            conn.close()

    @app.route("/api/auth/login", methods=["POST"])
    def api_login():
        data = request.get_json(silent=True) or {}
        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))

        conn = get_connection()
        try:
            user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if not user or not check_password_hash(user["password_hash"], password):
                return jsonify({"error": "Invalid email or password."}), 401

            session["user_id"] = user["id"]
            return jsonify(
                {
                    "user": {
                        "id": user["id"],
                        "name": user["name"],
                        "email": user["email"],
                        "account_type": user["account_type"],
                        "created_at": user["created_at"],
                    }
                }
            )
        finally:
            conn.close()

    @app.route("/api/auth/logout", methods=["POST"])
    def api_logout():
        session.clear()
        return jsonify({"ok": True})

    @app.route("/api/auth/me", methods=["GET"])
    @login_required_api
    def api_me():
        conn = get_connection()
        try:
            user = conn.execute(
                "SELECT id, name, email, account_type, created_at FROM users WHERE id = ?",
                (session["user_id"],),
            ).fetchone()
            if not user:
                session.clear()
                return jsonify({"error": "User not found"}), 401
            return jsonify({"user": dict(user)})
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Vehicles API
    # ------------------------------------------------------------------
    @app.route("/api/vehicles", methods=["GET"])
    @login_required_api
    def api_list_vehicles():
        conn = get_connection()
        try:
            rows = conn.execute(
                "SELECT * FROM vehicles WHERE user_id = ? ORDER BY id ASC",
                (session["user_id"],),
            ).fetchall()

            vehicles_out = []
            for v in rows:
                v_dict = dict(v)
                latest = conn.execute(
                    "SELECT * FROM telemetry_logs WHERE vehicle_id = ? ORDER BY id DESC LIMIT 1",
                    (v["id"],),
                ).fetchone()
                alert_count = conn.execute(
                    "SELECT COUNT(*) FROM alerts WHERE vehicle_id = ? AND is_acknowledged = 0",
                    (v["id"],),
                ).fetchone()[0]
                maint_total = conn.execute(
                    "SELECT COALESCE(SUM(total_cost), 0) FROM maintenance_expenses WHERE vehicle_id = ?",
                    (v["id"],),
                ).fetchone()[0]
                fuel_total = conn.execute(
                    "SELECT COALESCE(SUM(cost), 0) FROM fuel_logs WHERE vehicle_id = ?",
                    (v["id"],),
                ).fetchone()[0]

                v_dict["latest_telemetry"] = dict(latest) if latest else None
                v_dict["active_alerts_count"] = alert_count
                v_dict["total_maintenance_spend"] = round(float(maint_total), 2)
                v_dict["total_fuel_spend"] = round(float(fuel_total), 2)
                vehicles_out.append(v_dict)

            return jsonify({"vehicles": vehicles_out})
        finally:
            conn.close()

    @app.route("/api/vehicles", methods=["POST"])
    @login_required_api
    def api_create_vehicle():
        data = request.get_json(silent=True) or {}
        name = str(data.get("name", "")).strip()
        plate_number = str(data.get("plate_number", "")).strip().upper()
        make = str(data.get("make", "")).strip()
        model = str(data.get("model", "")).strip()

        if not name or not plate_number or not make or not model:
            return jsonify({"error": "Vehicle name, plate number, make, and model are required."}), 400

        year = int(data.get("year") or 2024)
        vin = str(data.get("vin", "")).strip().upper()
        fuel_type = str(data.get("fuel_type", "Petrol")).strip() or "Petrol"
        tank_cap = max(10.0, float(data.get("tank_capacity_liters") or 50.0))
        odometer = max(0.0, float(data.get("odometer_km") or 0.0))
        lat = float(data.get("latitude") or 28.6139)
        lng = float(data.get("longitude") or 77.2090)
        geofence_radius = max(500.0, float(data.get("geofence_radius_m") or 8000.0))
        initial_fuel = max(5.0, min(100.0, float(data.get("initial_fuel_pct") or 80.0)))
        now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

        conn = get_connection()
        try:
            cur = conn.execute(
                """
                INSERT INTO vehicles (
                    user_id, name, plate_number, make, model, year, vin, fuel_type,
                    tank_capacity_liters, odometer_km, geofence_lat, geofence_lng, geofence_radius_m, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session["user_id"],
                    name,
                    plate_number,
                    make,
                    model,
                    year,
                    vin,
                    fuel_type,
                    tank_cap,
                    odometer,
                    lat,
                    lng,
                    geofence_radius,
                    now_iso,
                ),
            )
            vehicle = conn.execute("SELECT * FROM vehicles WHERE id = ?", (cur.lastrowid,)).fetchone()
            evaluate_and_store_telemetry(
                conn,
                vehicle,
                {
                    "latitude": lat,
                    "longitude": lng,
                    "location_name": str(data.get("location_name") or "Registered Home Location"),
                    "speed_kmh": 0.0,
                    "heading_deg": 0,
                    "ignition_on": 0,
                    "fuel_level_pct": initial_fuel,
                    "engine_temp_c": 85.0,
                    "battery_voltage": 12.7,
                    "oil_life_pct": 92.0,
                    "brake_health_pct": 94.0,
                    "tire_fl_psi": 33.0,
                    "tire_fr_psi": 33.0,
                    "tire_rl_psi": 33.0,
                    "tire_rr_psi": 33.0,
                    "coolant_ok": 1,
                    "dtc_code": "NONE",
                },
            )
            conn.commit()
            return jsonify({"vehicle": dict(vehicle)}), 201
        finally:
            conn.close()

    @app.route("/api/vehicles/<int:vehicle_id>", methods=["DELETE"])
    @login_required_api
    def api_delete_vehicle(vehicle_id: int):
        conn = get_connection()
        try:
            vehicle = get_owned_vehicle(conn, vehicle_id, session["user_id"])
            if not vehicle:
                return jsonify({"error": "Vehicle not found"}), 404
            conn.execute("DELETE FROM vehicles WHERE id = ?", (vehicle_id,))
            conn.commit()
            return jsonify({"deleted": True, "vehicle_id": vehicle_id})
        finally:
            conn.close()

    @app.route("/api/vehicles/<int:vehicle_id>/geofence", methods=["PUT"])
    @login_required_api
    def api_update_geofence(vehicle_id: int):
        data = request.get_json(silent=True) or {}
        conn = get_connection()
        try:
            vehicle = get_owned_vehicle(conn, vehicle_id, session["user_id"])
            if not vehicle:
                return jsonify({"error": "Vehicle not found"}), 404

            lat = float(data.get("geofence_lat", vehicle["geofence_lat"] or 28.6139))
            lng = float(data.get("geofence_lng", vehicle["geofence_lng"] or 77.2090))
            radius_m = max(300.0, float(data.get("geofence_radius_m", vehicle["geofence_radius_m"] or 5000.0)))

            conn.execute(
                "UPDATE vehicles SET geofence_lat = ?, geofence_lng = ?, geofence_radius_m = ? WHERE id = ?",
                (lat, lng, radius_m, vehicle_id),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
            return jsonify({"vehicle": dict(updated)})
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Consolidated Vehicle Dashboard API
    # ------------------------------------------------------------------
    @app.route("/api/vehicles/<int:vehicle_id>/dashboard", methods=["GET"])
    @login_required_api
    def api_vehicle_dashboard(vehicle_id: int):
        conn = get_connection()
        try:
            vehicle = get_owned_vehicle(conn, vehicle_id, session["user_id"])
            if not vehicle:
                return jsonify({"error": "Vehicle not found"}), 404

            telemetry_rows = conn.execute(
                """
                SELECT * FROM telemetry_logs
                WHERE vehicle_id = ?
                ORDER BY id DESC LIMIT 30
                """,
                (vehicle_id,),
            ).fetchall()
            telemetry_history = [dict(r) for r in reversed(telemetry_rows)]
            latest_telemetry = telemetry_history[-1] if telemetry_history else None

            geofence_status = {"configured": False, "inside": True, "distance_m": 0.0, "radius_m": 0.0}
            if latest_telemetry and vehicle["geofence_lat"] is not None and vehicle["geofence_lng"] is not None:
                dist = haversine_meters(
                    float(latest_telemetry["latitude"]),
                    float(latest_telemetry["longitude"]),
                    float(vehicle["geofence_lat"]),
                    float(vehicle["geofence_lng"]),
                )
                radius = float(vehicle["geofence_radius_m"] or 5000.0)
                geofence_status = {
                    "configured": True,
                    "inside": dist <= radius,
                    "distance_m": round(dist, 1),
                    "radius_m": radius,
                    "center_lat": float(vehicle["geofence_lat"]),
                    "center_lng": float(vehicle["geofence_lng"]),
                }

            fuel_rows = conn.execute(
                "SELECT * FROM fuel_logs WHERE vehicle_id = ? ORDER BY logged_at DESC, id DESC",
                (vehicle_id,),
            ).fetchall()
            fuel_logs = [dict(r) for r in fuel_rows]
            total_fuel_spend = round(sum(float(f["cost"]) for f in fuel_logs), 2)
            total_fuel_liters = round(sum(float(f["liters"]) for f in fuel_logs), 2)
            avg_price_per_liter = round(total_fuel_spend / total_fuel_liters, 2) if total_fuel_liters > 0 else 0.0

            maint_rows = conn.execute(
                """
                SELECT * FROM maintenance_expenses
                WHERE vehicle_id = ?
                ORDER BY service_date DESC, id DESC
                """,
                (vehicle_id,),
            ).fetchall()
            maintenance_expenses = [dict(r) for r in maint_rows]

            total_maint_spend = round(sum(float(m["total_cost"]) for m in maintenance_expenses), 2)
            total_parts_cost = round(sum(float(m["parts_cost"]) for m in maintenance_expenses), 2)
            total_labor_cost = round(sum(float(m["labor_cost"]) for m in maintenance_expenses), 2)

            by_category: dict[str, float] = defaultdict(float)
            by_month: dict[str, float] = defaultdict(float)
            upcoming_services = []
            current_odo = float(vehicle["odometer_km"])

            for m in maintenance_expenses:
                by_category[m["category"]] += float(m["total_cost"])
                month_key = str(m["service_date"])[:7]
                by_month[month_key] += float(m["total_cost"])
                if m["status"] in ("Scheduled", "In Progress") or (
                    m["next_due_km"] and float(m["next_due_km"]) >= current_odo
                ):
                    upcoming_services.append(
                        {
                            "id": m["id"],
                            "title": m["title"],
                            "category": m["category"],
                            "status": m["status"],
                            "next_due_km": m["next_due_km"],
                            "km_remaining": round(float(m["next_due_km"]) - current_odo, 1)
                            if m["next_due_km"] is not None
                            else None,
                            "next_due_date": m["next_due_date"],
                            "estimated_cost": m["total_cost"],
                        }
                    )

            combined_tco = round(total_maint_spend + total_fuel_spend, 2)
            cost_per_km = round(combined_tco / current_odo, 2) if current_odo > 0 else 0.0

            alert_rows = conn.execute(
                """
                SELECT * FROM alerts
                WHERE vehicle_id = ?
                ORDER BY is_acknowledged ASC, id DESC LIMIT 30
                """,
                (vehicle_id,),
            ).fetchall()
            alerts = [dict(r) for r in alert_rows]

            return jsonify(
                {
                    "vehicle": dict(vehicle),
                    "latest_telemetry": latest_telemetry,
                    "telemetry_history": telemetry_history,
                    "geofence_status": geofence_status,
                    "fuel_logs": fuel_logs,
                    "fuel_summary": {
                        "total_spend": total_fuel_spend,
                        "total_liters": total_fuel_liters,
                        "avg_price_per_liter": avg_price_per_liter,
                        "entries_count": len(fuel_logs),
                    },
                    "maintenance_expenses": maintenance_expenses,
                    "maintenance_summary": {
                        "total_spend": total_maint_spend,
                        "parts_cost": total_parts_cost,
                        "labor_cost": total_labor_cost,
                        "entries_count": len(maintenance_expenses),
                        "combined_tco": combined_tco,
                        "cost_per_km": cost_per_km,
                        "by_category": [
                            {"category": k, "amount": round(v, 2)}
                            for k, v in sorted(by_category.items(), key=lambda x: x[1], reverse=True)
                        ],
                        "by_month": [
                            {"month": k, "amount": round(v, 2)} for k, v in sorted(by_month.items())
                        ],
                        "upcoming_services": upcoming_services[:5],
                    },
                    "alerts": alerts,
                }
            )
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Telemetry Simulation & Sensor Ingestion
    # ------------------------------------------------------------------
    @app.route("/api/vehicles/<int:vehicle_id>/simulate", methods=["POST"])
    @login_required_api
    def api_simulate(vehicle_id: int):
        data = request.get_json(silent=True) or {}
        mode = str(data.get("mode", "drive")).strip().lower()
        if mode not in {"drive", "low_fuel", "overheat", "geofence_exit", "restore_healthy"}:
            return jsonify({"error": "Invalid simulation mode."}), 400

        conn = get_connection()
        try:
            vehicle = get_owned_vehicle(conn, vehicle_id, session["user_id"])
            if not vehicle:
                return jsonify({"error": "Vehicle not found"}), 404
            result = simulate_next_telemetry(conn, vehicle, mode=mode)
            return jsonify(result)
        finally:
            conn.close()

    @app.route("/api/vehicles/<int:vehicle_id>/telemetry", methods=["POST"])
    @login_required_api
    def api_ingest_telemetry(vehicle_id: int):
        data = request.get_json(silent=True) or {}
        conn = get_connection()
        try:
            vehicle = get_owned_vehicle(conn, vehicle_id, session["user_id"])
            if not vehicle:
                return jsonify({"error": "Vehicle not found"}), 404

            latest = conn.execute(
                "SELECT * FROM telemetry_logs WHERE vehicle_id = ? ORDER BY id DESC LIMIT 1",
                (vehicle_id,),
            ).fetchone()
            defaults = dict(latest) if latest else {
                "latitude": float(vehicle["geofence_lat"] or 28.6139),
                "longitude": float(vehicle["geofence_lng"] or 77.2090),
                "location_name": "Sensor Telemetry Ping",
                "speed_kmh": 0.0,
                "heading_deg": 0,
                "ignition_on": 1,
                "fuel_level_pct": 70.0,
                "engine_temp_c": 88.0,
                "battery_voltage": 12.6,
                "oil_life_pct": 80.0,
                "brake_health_pct": 80.0,
                "tire_fl_psi": 33.0,
                "tire_fr_psi": 33.0,
                "tire_rl_psi": 33.0,
                "tire_rr_psi": 33.0,
                "coolant_ok": 1,
                "dtc_code": "NONE",
            }
            merged = {**defaults, **data}
            odometer_delta = max(0.0, float(data.get("odometer_delta_km", 0.0)))
            result = evaluate_and_store_telemetry(conn, vehicle, merged, odometer_delta_km=odometer_delta)
            return jsonify(result), 201
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Fuel Logs API
    # ------------------------------------------------------------------
    @app.route("/api/vehicles/<int:vehicle_id>/fuel", methods=["POST"])
    @login_required_api
    def api_add_fuel_log(vehicle_id: int):
        data = request.get_json(silent=True) or {}
        try:
            liters = float(data.get("liters", 0))
            cost = float(data.get("cost", 0))
            odometer_km = float(data.get("odometer_km", 0))
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid numeric values for liters, cost, or odometer."}), 400

        if liters <= 0 or cost < 0:
            return jsonify({"error": "Fuel liters must be greater than 0 and cost cannot be negative."}), 400

        station_name = str(data.get("station_name", "")).strip() or "Fuel Station"
        full_tank = 1 if data.get("full_tank", True) else 0
        notes = str(data.get("notes", "")).strip()
        logged_at = str(data.get("logged_at") or "").strip() or datetime.now(timezone.utc).replace(
            microsecond=0
        ).isoformat()
        price_per_liter = round(cost / liters, 2) if liters > 0 else 0.0

        conn = get_connection()
        try:
            vehicle = get_owned_vehicle(conn, vehicle_id, session["user_id"])
            if not vehicle:
                return jsonify({"error": "Vehicle not found"}), 404

            if odometer_km <= 0:
                odometer_km = float(vehicle["odometer_km"])

            cur = conn.execute(
                """
                INSERT INTO fuel_logs (
                    vehicle_id, liters, cost, price_per_liter, odometer_km,
                    station_name, full_tank, logged_at, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (vehicle_id, liters, cost, price_per_liter, odometer_km, station_name, full_tank, logged_at, notes),
            )

            if odometer_km > float(vehicle["odometer_km"]):
                conn.execute("UPDATE vehicles SET odometer_km = ? WHERE id = ?", (odometer_km, vehicle_id))

            # Update latest telemetry fuel gauge proportionally
            latest = conn.execute(
                "SELECT * FROM telemetry_logs WHERE vehicle_id = ? ORDER BY id DESC LIMIT 1",
                (vehicle_id,),
            ).fetchone()
            if latest:
                cap = float(vehicle["tank_capacity_liters"])
                added_pct = (liters / cap) * 100.0
                new_fuel_pct = 98.0 if full_tank else min(100.0, float(latest["fuel_level_pct"]) + added_pct)
                merged = dict(latest)
                merged["fuel_level_pct"] = round(new_fuel_pct, 1)
                merged["location_name"] = f"Refueled at {station_name}"
                # Acknowledge low-fuel alert automatically if tank is now > 25%
                if new_fuel_pct > 25.0:
                    conn.execute(
                        "UPDATE alerts SET is_acknowledged = 1 WHERE vehicle_id = ? AND alert_type = 'LOW_FUEL'",
                        (vehicle_id,),
                    )
                evaluate_and_store_telemetry(conn, vehicle, merged)

            conn.commit()
            created = conn.execute("SELECT * FROM fuel_logs WHERE id = ?", (cur.lastrowid,)).fetchone()
            return jsonify({"fuel_log": dict(created)}), 201
        finally:
            conn.close()

    @app.route("/api/fuel/<int:log_id>", methods=["DELETE"])
    @login_required_api
    def api_delete_fuel_log(log_id: int):
        conn = get_connection()
        try:
            row = conn.execute(
                """
                SELECT fl.id FROM fuel_logs fl
                JOIN vehicles v ON v.id = fl.vehicle_id
                WHERE fl.id = ? AND v.user_id = ?
                """,
                (log_id, session["user_id"]),
            ).fetchone()
            if not row:
                return jsonify({"error": "Fuel log not found"}), 404
            conn.execute("DELETE FROM fuel_logs WHERE id = ?", (log_id,))
            conn.commit()
            return jsonify({"deleted": True})
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Maintenance & Expenses API
    # ------------------------------------------------------------------
    @app.route("/api/vehicles/<int:vehicle_id>/maintenance", methods=["POST"])
    @login_required_api
    def api_add_maintenance(vehicle_id: int):
        data = request.get_json(silent=True) or {}
        title = str(data.get("title", "")).strip()
        category = str(data.get("category", "General Service")).strip()
        workshop_name = str(data.get("workshop_name", "")).strip() or "Authorized Service Center"
        service_date = str(data.get("service_date", "")).strip() or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        status = str(data.get("status", "Completed")).strip()
        if status not in {"Completed", "Scheduled", "In Progress"}:
            status = "Completed"

        if not title:
            return jsonify({"error": "Maintenance title/description is required."}), 400

        try:
            parts_cost = max(0.0, float(data.get("parts_cost") or 0.0))
            labor_cost = max(0.0, float(data.get("labor_cost") or 0.0))
            explicit_total = data.get("total_cost")
            total_cost = (
                max(0.0, float(explicit_total))
                if explicit_total not in (None, "")
                else round(parts_cost + labor_cost, 2)
            )
            odometer_km = float(data.get("odometer_km") or 0.0)
            next_due_km = float(data["next_due_km"]) if data.get("next_due_km") not in (None, "") else None
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid numeric fields in maintenance expense."}), 400

        next_due_date = str(data.get("next_due_date", "")).strip() or None
        invoice_ref = str(data.get("invoice_ref", "")).strip()
        notes = str(data.get("notes", "")).strip()
        now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

        conn = get_connection()
        try:
            vehicle = get_owned_vehicle(conn, vehicle_id, session["user_id"])
            if not vehicle:
                return jsonify({"error": "Vehicle not found"}), 404

            if odometer_km <= 0:
                odometer_km = float(vehicle["odometer_km"])

            cur = conn.execute(
                """
                INSERT INTO maintenance_expenses (
                    vehicle_id, service_date, category, title, workshop_name, odometer_km,
                    parts_cost, labor_cost, total_cost, next_due_km, next_due_date,
                    invoice_ref, status, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    vehicle_id,
                    service_date,
                    category,
                    title,
                    workshop_name,
                    odometer_km,
                    parts_cost,
                    labor_cost,
                    total_cost,
                    next_due_km,
                    next_due_date,
                    invoice_ref,
                    status,
                    notes,
                    now_iso,
                ),
            )

            if odometer_km > float(vehicle["odometer_km"]):
                conn.execute("UPDATE vehicles SET odometer_km = ? WHERE id = ?", (odometer_km, vehicle_id))

            # If a completed maintenance service directly restores a health subsystem, reflect it
            if status == "Completed":
                latest = conn.execute(
                    "SELECT * FROM telemetry_logs WHERE vehicle_id = ? ORDER BY id DESC LIMIT 1",
                    (vehicle_id,),
                ).fetchone()
                if latest:
                    merged = dict(latest)
                    changed = False
                    if category == "Oil Change":
                        merged["oil_life_pct"] = 100.0
                        conn.execute(
                            "UPDATE alerts SET is_acknowledged = 1 WHERE vehicle_id = ? AND alert_type = 'OIL_LOW'",
                            (vehicle_id,),
                        )
                        changed = True
                    elif category == "Brake Service":
                        merged["brake_health_pct"] = 100.0
                        changed = True
                    elif category == "Battery & Electrical":
                        merged["battery_voltage"] = 12.8
                        conn.execute(
                            "UPDATE alerts SET is_acknowledged = 1 WHERE vehicle_id = ? AND alert_type = 'BATTERY_LOW'",
                            (vehicle_id,),
                        )
                        changed = True
                    elif category == "Tire Service":
                        merged["tire_fl_psi"] = 33.0
                        merged["tire_fr_psi"] = 33.0
                        merged["tire_rl_psi"] = 33.0
                        merged["tire_rr_psi"] = 33.0
                        conn.execute(
                            "UPDATE alerts SET is_acknowledged = 1 WHERE vehicle_id = ? AND alert_type = 'TIRE_PRESSURE'",
                            (vehicle_id,),
                        )
                        changed = True
                    elif category == "Engine & Transmission":
                        merged["engine_temp_c"] = 87.0
                        merged["coolant_ok"] = 1
                        merged["dtc_code"] = "NONE"
                        conn.execute(
                            "UPDATE alerts SET is_acknowledged = 1 WHERE vehicle_id = ? AND alert_type IN ('ENGINE_TEMP', 'DTC_FAULT')",
                            (vehicle_id,),
                        )
                        changed = True
                    if changed:
                        merged["location_name"] = f"Serviced at {workshop_name}"
                        evaluate_and_store_telemetry(conn, vehicle, merged)

            conn.commit()
            created = conn.execute("SELECT * FROM maintenance_expenses WHERE id = ?", (cur.lastrowid,)).fetchone()
            return jsonify({"expense": dict(created)}), 201
        finally:
            conn.close()

    @app.route("/api/maintenance/<int:expense_id>", methods=["PATCH"])
    @login_required_api
    def api_update_maintenance(expense_id: int):
        data = request.get_json(silent=True) or {}
        conn = get_connection()
        try:
            row = conn.execute(
                """
                SELECT me.* FROM maintenance_expenses me
                JOIN vehicles v ON v.id = me.vehicle_id
                WHERE me.id = ? AND v.user_id = ?
                """,
                (expense_id, session["user_id"]),
            ).fetchone()
            if not row:
                return jsonify({"error": "Maintenance record not found"}), 404

            new_status = str(data.get("status", row["status"])).strip()
            if new_status not in {"Completed", "Scheduled", "In Progress"}:
                return jsonify({"error": "Invalid status"}), 400

            conn.execute(
                "UPDATE maintenance_expenses SET status = ?, notes = ? WHERE id = ?",
                (new_status, str(data.get("notes", row["notes"])), expense_id),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM maintenance_expenses WHERE id = ?", (expense_id,)).fetchone()
            return jsonify({"expense": dict(updated)})
        finally:
            conn.close()

    @app.route("/api/maintenance/<int:expense_id>", methods=["DELETE"])
    @login_required_api
    def api_delete_maintenance(expense_id: int):
        conn = get_connection()
        try:
            row = conn.execute(
                """
                SELECT me.id FROM maintenance_expenses me
                JOIN vehicles v ON v.id = me.vehicle_id
                WHERE me.id = ? AND v.user_id = ?
                """,
                (expense_id, session["user_id"]),
            ).fetchone()
            if not row:
                return jsonify({"error": "Maintenance record not found"}), 404
            conn.execute("DELETE FROM maintenance_expenses WHERE id = ?", (expense_id,))
            conn.commit()
            return jsonify({"deleted": True})
        finally:
            conn.close()

    @app.route("/api/vehicles/<int:vehicle_id>/maintenance/export", methods=["GET"])
    @login_required_api
    def api_export_maintenance_csv(vehicle_id: int):
        conn = get_connection()
        try:
            vehicle = get_owned_vehicle(conn, vehicle_id, session["user_id"])
            if not vehicle:
                return jsonify({"error": "Vehicle not found"}), 404

            rows = conn.execute(
                """
                SELECT service_date, category, title, workshop_name, odometer_km,
                       parts_cost, labor_cost, total_cost, status, invoice_ref, next_due_km, next_due_date, notes
                FROM maintenance_expenses
                WHERE vehicle_id = ?
                ORDER BY service_date DESC
                """,
                (vehicle_id,),
            ).fetchall()

            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(
                [
                    "Service Date",
                    "Category",
                    "Title",
                    "Workshop",
                    "Odometer (km)",
                    "Parts Cost",
                    "Labor Cost",
                    "Total Cost",
                    "Status",
                    "Invoice Ref",
                    "Next Due (km)",
                    "Next Due Date",
                    "Notes",
                ]
            )
            for r in rows:
                writer.writerow(list(r))

            filename = f"trackx_maintenance_{vehicle['plate_number']}.csv".replace(" ", "_")
            return Response(
                output.getvalue(),
                mimetype="text/csv",
                headers={"Content-Disposition": f"attachment; filename={filename}"},
            )
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Alerts API
    # ------------------------------------------------------------------
    @app.route("/api/alerts/<int:alert_id>/acknowledge", methods=["POST"])
    @login_required_api
    def api_acknowledge_alert(alert_id: int):
        conn = get_connection()
        try:
            row = conn.execute(
                """
                SELECT a.id FROM alerts a
                JOIN vehicles v ON v.id = a.vehicle_id
                WHERE a.id = ? AND v.user_id = ?
                """,
                (alert_id, session["user_id"]),
            ).fetchone()
            if not row:
                return jsonify({"error": "Alert not found"}), 404
            conn.execute("UPDATE alerts SET is_acknowledged = 1 WHERE id = ?", (alert_id,))
            conn.commit()
            return jsonify({"acknowledged": True, "alert_id": alert_id})
        finally:
            conn.close()

    @app.route("/api/vehicles/<int:vehicle_id>/alerts/acknowledge-all", methods=["POST"])
    @login_required_api
    def api_acknowledge_all_alerts(vehicle_id: int):
        conn = get_connection()
        try:
            vehicle = get_owned_vehicle(conn, vehicle_id, session["user_id"])
            if not vehicle:
                return jsonify({"error": "Vehicle not found"}), 404
            conn.execute("UPDATE alerts SET is_acknowledged = 1 WHERE vehicle_id = ?", (vehicle_id,))
            conn.commit()
            return jsonify({"acknowledged_all": True})
        finally:
            conn.close()

    return app


if __name__ == "__main__":
    application = create_app()
    port = int(os.environ.get("PORT", 5000))
    application.run(host="127.0.0.1", port=port, debug=False)
