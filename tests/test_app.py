"""Automated test suite for TrackX Smart Vehicle Tracking & Monitoring System."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app


@pytest.fixture()
def client(tmp_path):
    db_file = tmp_path / "test_trackx.db"
    os.environ["TRACKX_DB_PATH"] = str(db_file)
    app = create_app(db_path=str(db_file), seed=True)
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


def login_demo(client, email: str, password: str):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_auth_required_for_protected_routes(client):
    res = client.get("/api/vehicles")
    assert res.status_code == 401

    page = client.get("/dashboard")
    assert page.status_code == 302


def test_register_with_vehicle_and_fetch_dashboard(client):
    res = client.post(
        "/api/auth/register",
        json={
            "name": "Priya Sharma",
            "email": "priya@example.com",
            "password": "securepassword",
            "account_type": "personal",
            "vehicle_name": "Priya City",
            "plate_number": "KA-01-TX-5501",
            "make": "Honda",
            "model": "City",
            "year": 2024,
        },
    )
    assert res.status_code == 201
    assert res.get_json()["user"]["email"] == "priya@example.com"

    vehicles = client.get("/api/vehicles").get_json()["vehicles"]
    assert len(vehicles) == 1
    vid = vehicles[0]["id"]
    assert vehicles[0]["plate_number"] == "KA-01-TX-5501"
    assert vehicles[0]["latest_telemetry"] is not None

    dash = client.get(f"/api/vehicles/{vid}/dashboard")
    assert dash.status_code == 200
    payload = dash.get_json()
    assert payload["vehicle"]["name"] == "Priya City"
    assert payload["latest_telemetry"]["health_score"] >= 80


def test_user_vehicle_isolation(client):
    # Login as owner@trackx.io and note their vehicle IDs
    assert login_demo(client, "owner@trackx.io", "trackx123").status_code == 200
    owner_vehicles = client.get("/api/vehicles").get_json()["vehicles"]
    owner_vid = owner_vehicles[0]["id"]

    # Logout and login as fleet@trackx.io
    client.post("/api/auth/logout")
    assert login_demo(client, "fleet@trackx.io", "fleet123").status_code == 200

    # Fleet user must NOT access owner's vehicle dashboard or maintenance logs
    forbidden_dash = client.get(f"/api/vehicles/{owner_vid}/dashboard")
    assert forbidden_dash.status_code == 404

    forbidden_maint = client.post(
        f"/api/vehicles/{owner_vid}/maintenance",
        json={"title": "Unauthorized", "category": "Other", "parts_cost": 100},
    )
    assert forbidden_maint.status_code == 404


def test_telemetry_simulation_and_alert_triggers(client):
    assert login_demo(client, "owner@trackx.io", "trackx123").status_code == 200
    vid = client.get("/api/vehicles").get_json()["vehicles"][0]["id"]

    # Simulate overheat + DTC
    sim = client.post(f"/api/vehicles/{vid}/simulate", json={"mode": "overheat"})
    assert sim.status_code == 200
    data = sim.get_json()
    assert data["telemetry"]["condition_status"] == "Critical"
    alert_types = {a["alert_type"] for a in data["generated_alerts"]}
    assert "ENGINE_TEMP" in alert_types
    assert "DTC_FAULT" in alert_types

    # Simulate geofence breach
    gf = client.post(f"/api/vehicles/{vid}/simulate", json={"mode": "geofence_exit"})
    assert gf.status_code == 200
    gf_types = {a["alert_type"] for a in gf.get_json()["generated_alerts"]}
    assert "GEOFENCE_BREACH" in gf_types


def test_fuel_refill_updates_gauge_and_totals(client):
    assert login_demo(client, "owner@trackx.io", "trackx123").status_code == 200
    vehicles = client.get("/api/vehicles").get_json()["vehicles"]
    # Vehicle 2 starts with 16% low fuel
    creta = vehicles[1]
    assert creta["latest_telemetry"]["fuel_level_pct"] < 20

    res = client.post(
        f"/api/vehicles/{creta['id']}/fuel",
        json={
            "liters": 38.0,
            "cost": 3420.0,
            "odometer_km": 41400,
            "station_name": "Shell Expressway",
            "full_tank": True,
        },
    )
    assert res.status_code == 201

    dash = client.get(f"/api/vehicles/{creta['id']}/dashboard").get_json()
    assert dash["latest_telemetry"]["fuel_level_pct"] >= 95.0
    assert dash["vehicle"]["odometer_km"] == 41400


def test_maintenance_expense_crud_and_csv_export(client):
    assert login_demo(client, "owner@trackx.io", "trackx123").status_code == 200
    vid = client.get("/api/vehicles").get_json()["vehicles"][0]["id"]

    before_dash = client.get(f"/api/vehicles/{vid}/dashboard").get_json()
    before_spend = before_dash["maintenance_summary"]["total_spend"]

    add_res = client.post(
        f"/api/vehicles/{vid}/maintenance",
        json={
            "service_date": "2026-12-01",
            "category": "Oil Change",
            "title": "30k Full Synthetic Service",
            "workshop_name": "TrackX Authorized Care",
            "odometer_km": 25200,
            "parts_cost": 2500.0,
            "labor_cost": 1000.0,
            "next_due_km": 35000,
            "status": "Completed",
            "invoice_ref": "INV-TX-300",
        },
    )
    assert add_res.status_code == 201
    expense = add_res.get_json()["expense"]
    assert expense["total_cost"] == 3500.0

    after_dash = client.get(f"/api/vehicles/{vid}/dashboard").get_json()
    assert after_dash["maintenance_summary"]["total_spend"] == pytest.approx(before_spend + 3500.0)
    assert after_dash["latest_telemetry"]["oil_life_pct"] == 100.0

    csv_res = client.get(f"/api/vehicles/{vid}/maintenance/export")
    assert csv_res.status_code == 200
    assert "30k Full Synthetic Service" in csv_res.get_data(as_text=True)

    del_res = client.delete(f"/api/maintenance/{expense['id']}")
    assert del_res.status_code == 200
