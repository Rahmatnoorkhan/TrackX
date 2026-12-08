# TrackX — Smart Vehicle Tracking & Monitoring System

TrackX is a centralized vehicle telemetry, health diagnostics, fuel monitoring, GPS location tracking, and maintenance expense management web platform built with **HTML/CSS/JavaScript**, **Python + Flask**, and **SQLite**.

## Features Implemented

1. **User Authentication & Multi-Vehicle Ownership**
   - Secure account registration and login (Werkzeug password hashing + Flask sessions).
   - Strict per-user data isolation: each logged-in owner or fleet operator sees only their registered vehicles and associated telemetry, fuel logs, maintenance records, and alerts.
   - One-click Demo Accounts on the login screen (`owner@trackx.io` / `trackx123` and `fleet@trackx.io` / `fleet123`).

2. **Live Vehicle Location & Geofencing**
   - Interactive Leaflet map with vehicle marker, historical GPS route trail, speed, heading, and ignition status.
   - Built-in offline SVG coordinate radar fallback when external map tiles are unavailable.
   - Configurable Geofence center & radius (meters) with automatic breach alerts.

3. **Fuel Monitoring & Refill Logs**
   - Continuous fuel tank percentage, liters remaining, estimated driving range, and 20% low-fuel threshold alerts.
   - Fuel refill logger (station, liters, cost, odometer) that automatically recalculates tank percentage and clears resolved low-fuel alerts.

4. **Vehicle Health & Diagnostics System**
   - Overall Health Score (0–100) and Condition Status (`Normal`, `Warning`, `Critical`).
   - Engine temperature, battery voltage, engine oil life, brake pad wear, coolant status, OBD-II DTC fault codes, and 4-wheel TPMS tire pressure schematic.

5. **Maintenance & Workshop Expense Tracker**
   - Full maintenance ledger tracking service date, category, workshop name, invoice reference, odometer, parts cost, labor cost, total cost, and status (`Completed`, `Scheduled`, `In Progress`).
   - Category expense breakdown charts, combined Total Cost of Ownership (Maintenance + Fuel), Cost per km, upcoming service reminders, and CSV export.
   - Completing a service (e.g., Oil Change, Brake Service, Battery, Tire Service) updates the corresponding vehicle health metric automatically.

6. **Smart Alerts & IoT/GPS Telemetry Simulator**
   - Implements the **Collect → Store → Analyze → Display → Alert** pipeline.
   - Built-in simulator for normal driving, critical low fuel, engine overheat + DTC fault, geofence breach, and manual sensor ingestion via `POST /api/vehicles/<id>/telemetry`.

## Running Locally

```powershell
# Using uv (recommended)
uv sync
uv run python app.py
```

Then open **http://127.0.0.1:5000** in your browser.

## Running Tests

```powershell
uv run pytest -v
```
