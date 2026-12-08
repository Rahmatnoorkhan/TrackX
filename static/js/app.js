/* TrackX Smart Vehicle Monitoring Frontend Controller */

const state = {
  user: null,
  vehicles: [],
  activeVehicleId: null,
  dashboard: null,
  activeView: "overview",
  autoSimTimer: null,
  maps: {
    overview: null,
    full: null,
  },
  mapLayers: {
    overview: [],
    full: [],
  },
};

// ---------------------------------------------------------------------------
// Utilities
// ---------------------------------------------------------------------------
function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtMoney(val) {
  const num = Number(val || 0);
  return "₹" + num.toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

function fmtTime(isoStr) {
  if (!isoStr) return "—";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return isoStr;
  return d.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function conditionBadgeClass(status) {
  if (status === "Critical") return "badge-critical";
  if (status === "Warning") return "badge-warning";
  return "badge-normal";
}

function statusDotClass(status) {
  if (status === "Critical") return "critical";
  if (status === "Warning") return "warning";
  return "normal";
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.remove("show"), 3200);
}

async function apiFetch(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (res.status === 401) {
    window.location.href = "/login";
    throw new Error("Unauthorized");
  }
  const contentType = res.headers.get("content-type") || "";
  const data = contentType.includes("application/json") ? await res.json() : await res.text();
  if (!res.ok) {
    throw new Error((data && data.error) || "Request failed");
  }
  return data;
}

// ---------------------------------------------------------------------------
// Modal & View Navigation
// ---------------------------------------------------------------------------
function openModal(id) {
  const modal = document.getElementById(id);
  if (!modal) return;
  if (id === "modal-maint" && state.dashboard) {
    document.getElementById("mt-date").value = new Date().toISOString().slice(0, 10);
    document.getElementById("mt-odo").value = state.dashboard.vehicle.odometer_km;
  }
  if (id === "modal-fuel" && state.dashboard) {
    document.getElementById("fl-in-odo").value = state.dashboard.vehicle.odometer_km;
  }
  if (id === "modal-sensor" && state.dashboard && state.dashboard.latest_telemetry) {
    const t = state.dashboard.latest_telemetry;
    document.getElementById("sn-fuel").value = t.fuel_level_pct;
    document.getElementById("sn-temp").value = t.engine_temp_c;
    document.getElementById("sn-batt").value = t.battery_voltage;
    document.getElementById("sn-oil").value = t.oil_life_pct;
    document.getElementById("sn-brake").value = t.brake_health_pct;
    document.getElementById("sn-dtc").value = t.dtc_code || "NONE";
    document.getElementById("sn-tfl").value = t.tire_fl_psi;
    document.getElementById("sn-tfr").value = t.tire_fr_psi;
    document.getElementById("sn-trl").value = t.tire_rl_psi;
    document.getElementById("sn-trr").value = t.tire_rr_psi;
  }
  modal.classList.add("open");
}

function closeModal(id) {
  const modal = document.getElementById(id);
  if (modal) modal.classList.remove("open");
}

function switchView(viewName) {
  state.activeView = viewName;
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === viewName);
  });
  document.querySelectorAll(".view-section").forEach((sec) => {
    sec.classList.toggle("active", sec.id === "view-" + viewName);
  });
  if (state.dashboard) {
    setTimeout(() => {
      renderMap("overview-map", "overview");
      renderMap("full-map", "full");
    }, 60);
  }
}

window.openModal = openModal;
window.closeModal = closeModal;
window.switchView = switchView;

// ---------------------------------------------------------------------------
// Initialization & Data Loading
// ---------------------------------------------------------------------------
async function initDashboard() {
  try {
    const me = await apiFetch("/api/auth/me");
    state.user = me.user;
    document.getElementById("user-name").textContent = me.user.name;
    document.getElementById("user-email").textContent = me.user.email;
    document.getElementById("user-role").textContent =
      me.user.account_type === "fleet" ? "Fleet Ops" : "Owner";
    document.getElementById("user-avatar").textContent = (me.user.name[0] || "U").toUpperCase();

    await loadVehicles();
  } catch (err) {
    console.error(err);
  }
}

async function loadVehicles(selectVehicleId = null) {
  const data = await apiFetch("/api/vehicles");
  state.vehicles = data.vehicles || [];
  renderVehicleSidebar();

  if (state.vehicles.length === 0) {
    state.activeVehicleId = null;
    state.dashboard = null;
    document.getElementById("no-vehicle-banner").style.display = "block";
    document.querySelectorAll(".view-section").forEach((s) => (s.style.display = "none"));
    document.getElementById("hdr-vehicle-name").textContent = "No Vehicles Registered";
    return;
  }

  document.getElementById("no-vehicle-banner").style.display = "none";
  document.querySelectorAll(".view-section").forEach((s) => (s.style.display = ""));

  const targetId =
    selectVehicleId && state.vehicles.some((v) => v.id === selectVehicleId)
      ? selectVehicleId
      : state.activeVehicleId && state.vehicles.some((v) => v.id === state.activeVehicleId)
      ? state.activeVehicleId
      : state.vehicles[0].id;

  await selectVehicle(targetId);
}

function renderVehicleSidebar() {
  const container = document.getElementById("vehicle-list");
  if (state.vehicles.length === 0) {
    container.innerHTML = `<div class="empty-state" style="padding:0.9rem;">No vehicles yet. Click + Add.</div>`;
    return;
  }

  container.innerHTML = state.vehicles
    .map((v) => {
      const cond = v.latest_telemetry ? v.latest_telemetry.condition_status : "Normal";
      const isActive = v.id === state.activeVehicleId;
      const badge =
        v.active_alerts_count > 0
          ? `<span class="badge badge-critical">${v.active_alerts_count}</span>`
          : `<span class="status-dot ${statusDotClass(cond)}"></span>`;
      return `
        <button type="button" class="vehicle-pill ${isActive ? "active" : ""}" onclick="selectVehicle(${v.id})">
          <div style="min-width:0;">
            <span class="vehicle-pill-title">${escapeHtml(v.name)}</span>
            <span class="vehicle-pill-sub">${escapeHtml(v.plate_number)} • ${escapeHtml(v.make)}</span>
          </div>
          ${badge}
        </button>
      `;
    })
    .join("");
}

async function selectVehicle(vehicleId) {
  state.activeVehicleId = vehicleId;
  renderVehicleSidebar();
  const dash = await apiFetch(`/api/vehicles/${vehicleId}/dashboard`);
  state.dashboard = dash;
  renderAllViews();
}
window.selectVehicle = selectVehicle;

// ---------------------------------------------------------------------------
// Render All Views
// ---------------------------------------------------------------------------
function renderAllViews() {
  const d = state.dashboard;
  if (!d) return;

  const v = d.vehicle;
  const t = d.latest_telemetry;
  const cond = t ? t.condition_status : "Normal";

  // Topbar
  document.getElementById("hdr-vehicle-name").textContent = `${v.name} (${v.year} ${v.make} ${v.model})`;
  const condBadge = document.getElementById("hdr-condition-badge");
  condBadge.textContent = cond;
  condBadge.className = "badge " + conditionBadgeClass(cond);

  const ignBadge = document.getElementById("hdr-ignition-badge");
  const isDriving = t && Number(t.ignition_on) === 1;
  ignBadge.textContent = isDriving ? `ENGINE ON • ${t.speed_kmh} km/h` : "PARKED";
  ignBadge.className = "badge " + (isDriving ? "badge-normal" : "badge-info");

  document.getElementById("hdr-meta-line").innerHTML = `
    <span class="mono">Plate: ${escapeHtml(v.plate_number)}</span>
    <span>Fuel: ${escapeHtml(v.fuel_type)} (${v.tank_capacity_liters} L)</span>
    <span class="mono">Odometer: ${Number(v.odometer_km).toLocaleString("en-IN")} km</span>
    <span>Last Ping: ${t ? fmtTime(t.recorded_at) : "—"}</span>
  `;

  const unackCount = d.alerts.filter((a) => !a.is_acknowledged).length;
  const navAlertBadge = document.getElementById("nav-alert-badge");
  navAlertBadge.style.display = unackCount > 0 ? "inline-flex" : "none";
  navAlertBadge.textContent = unackCount;

  document.getElementById("iot-endpoint-preview").textContent = `POST /api/vehicles/${v.id}/telemetry`;

  renderOverview();
  renderLocationView();
  renderFuelView();
  renderHealthView();
  renderMaintenanceView();
  renderAlertsView();
}

// ---------------------------------------------------------------------------
// View 1: Overview
// ---------------------------------------------------------------------------
function renderOverview() {
  const d = state.dashboard;
  const v = d.vehicle;
  const t = d.latest_telemetry;
  const ms = d.maintenance_summary;
  const fs = d.fuel_summary;

  if (t) {
    document.getElementById("ov-speed-pill").textContent = `${t.speed_kmh} km/h`;
    document.getElementById("ov-loc-name").textContent = t.location_name;
    document.getElementById("ov-coords").textContent = `Lat ${Number(t.latitude).toFixed(4)}, Lng ${Number(t.longitude).toFixed(4)}`;

    const fuelPct = Number(t.fuel_level_pct);
    document.getElementById("ov-fuel-pct").textContent = fuelPct.toFixed(0);
    const fuelBar = document.getElementById("ov-fuel-bar");
    fuelBar.style.width = `${fuelPct}%`;
    fuelBar.style.background = fuelPct <= 12 ? "var(--rose)" : fuelPct <= 22 ? "var(--amber)" : "var(--emerald)";
    const fStatus = document.getElementById("ov-fuel-status");
    fStatus.textContent = fuelPct <= 12 ? "Critical" : fuelPct <= 22 ? "Low Fuel" : "Good";
    fStatus.className = "badge " + (fuelPct <= 12 ? "badge-critical" : fuelPct <= 22 ? "badge-warning" : "badge-normal");
    document.getElementById("ov-fuel-range").textContent = `${t.fuel_liters} L left • Est. ${t.estimated_range_km} km`;

    const hScore = Number(t.health_score);
    document.getElementById("ov-health-score").textContent = hScore;
    const hBar = document.getElementById("ov-health-bar");
    hBar.style.width = `${hScore}%`;
    hBar.style.background = hScore < 60 ? "var(--rose)" : hScore < 82 ? "var(--amber)" : "var(--emerald)";
    const hBadge = document.getElementById("ov-health-status");
    hBadge.textContent = t.condition_status;
    hBadge.className = "badge " + conditionBadgeClass(t.condition_status);
    document.getElementById("ov-health-sub").textContent = `Engine ${t.engine_temp_c}°C • Battery ${t.battery_voltage}V`;
    document.getElementById("ov-last-updated").textContent = `Updated: ${fmtTime(t.recorded_at)}`;
  }

  document.getElementById("ov-total-tco").textContent = fmtMoney(ms.combined_tco);
  document.getElementById("ov-spend-split").textContent = `Maint: ${fmtMoney(ms.total_spend)} • Fuel: ${fmtMoney(fs.total_spend)}`;
  document.getElementById("ov-cost-km").textContent = `${fmtMoney(ms.cost_per_km)}/km`;

  const gf = d.geofence_status;
  document.getElementById("ov-geofence-label").innerHTML = gf.configured
    ? gf.inside
      ? `<span class="badge badge-normal">Inside Safe Geofence</span> (${(gf.distance_m / 1000).toFixed(2)} km / ${(gf.radius_m / 1000).toFixed(1)} km)`
      : `<span class="badge badge-critical">Geofence Breached!</span> (${(gf.distance_m / 1000).toFixed(2)} km away)`
    : "Geofence not configured";

  renderMap("overview-map", "overview");

  // Overview Alerts (top 4)
  const alertsContainer = document.getElementById("ov-alerts-list");
  const topAlerts = d.alerts.slice(0, 4);
  alertsContainer.innerHTML = topAlerts.length ? topAlerts.map(renderAlertItemHtml).join("") : `<div class="empty-state">All systems nominal. No alerts.</div>`;

  // Overview Maintenance table (top 4)
  const maintBody = document.getElementById("ov-maint-tbody");
  const recentMaint = d.maintenance_expenses.slice(0, 4);
  maintBody.innerHTML = recentMaint.length
    ? recentMaint
        .map(
          (m) => `
      <tr>
        <td class="mono">${escapeHtml(m.service_date)}</td>
        <td><strong>${escapeHtml(m.title)}</strong><div style="font-size:0.74rem;color:var(--text-secondary);">${escapeHtml(m.category)}</div></td>
        <td>${escapeHtml(m.workshop_name)}</td>
        <td class="mono">${fmtMoney(m.total_cost)}</td>
        <td><span class="badge ${m.status === "Completed" ? "badge-normal" : "badge-warning"}">${escapeHtml(m.status)}</span></td>
      </tr>`
        )
        .join("")
    : `<tr><td colspan="5" class="empty-state">No maintenance records yet.</td></tr>`;

  renderMaintBarChart("ov-maint-chart", ms.by_category.slice(0, 4));

  // Overview Sensors
  if (t) {
    document.getElementById("ov-sensor-grid").innerHTML = [
      sensorTileHtml("Engine Temp", `${t.engine_temp_c}°C`, t.engine_temp_c >= 98 ? "warning" : "normal"),
      sensorTileHtml("Battery", `${t.battery_voltage} V`, t.battery_voltage < 12.2 ? "warning" : "normal"),
      sensorTileHtml("Oil Life", `${t.oil_life_pct}%`, t.oil_life_pct <= 25 ? "warning" : "normal"),
      sensorTileHtml("Brake Pads", `${t.brake_health_pct}%`, t.brake_health_pct <= 30 ? "warning" : "normal"),
    ].join("");
  }

  renderFuelSvgChart("ov-fuel-chart", d.telemetry_history, 130);
}

function sensorTileHtml(label, val, level = "normal") {
  const color = level === "critical" ? "var(--rose)" : level === "warning" ? "var(--amber)" : "var(--emerald)";
  return `
    <div class="sensor-tile">
      <div class="sensor-tile-head"><span>${escapeHtml(label)}</span><span class="status-dot ${level}"></span></div>
      <div class="sensor-tile-val" style="color:${color};">${escapeHtml(val)}</div>
    </div>
  `;
}

// ---------------------------------------------------------------------------
// View 2: Live Location & Geofence
// ---------------------------------------------------------------------------
function renderLocationView() {
  const d = state.dashboard;
  const v = d.vehicle;
  const t = d.latest_telemetry;
  const gf = d.geofence_status;

  document.getElementById("gf-lat").value = v.geofence_lat ?? (t ? t.latitude : 28.6139);
  document.getElementById("gf-lng").value = v.geofence_lng ?? (t ? t.longitude : 77.209);
  document.getElementById("gf-radius").value = v.geofence_radius_m || 5000;

  if (t) {
    document.getElementById("loc-coords-full").textContent = `Lat: ${Number(t.latitude).toFixed(5)} | Lng: ${Number(t.longitude).toFixed(5)} | Heading: ${t.heading_deg}°`;
  }
  document.getElementById("loc-geofence-badge").innerHTML = gf.configured
    ? gf.inside
      ? `<span class="badge badge-normal">Inside Safe Perimeter</span> ${(gf.distance_m / 1000).toFixed(2)} km from center`
      : `<span class="badge badge-critical">Outside Perimeter!</span> ${(gf.distance_m / 1000).toFixed(2)} km from center`
    : "Geofence inactive";

  renderMap("full-map", "full");

  const tbody = document.getElementById("loc-history-tbody");
  const hist = [...d.telemetry_history].reverse();
  tbody.innerHTML = hist.length
    ? hist
        .map(
          (row) => `
      <tr>
        <td class="mono" style="font-size:0.76rem;">${fmtTime(row.recorded_at)}</td>
        <td>${escapeHtml(row.location_name)}</td>
        <td class="mono">${row.speed_kmh} km/h</td>
        <td class="mono" style="font-size:0.76rem;">${Number(row.latitude).toFixed(4)}, ${Number(row.longitude).toFixed(4)}</td>
      </tr>`
        )
        .join("")
    : `<tr><td colspan="4" class="empty-state">No GPS waypoints yet.</td></tr>`;
}

// ---------------------------------------------------------------------------
// View 3: Fuel & Refills
// ---------------------------------------------------------------------------
function renderFuelView() {
  const d = state.dashboard;
  const v = d.vehicle;
  const t = d.latest_telemetry;
  const fs = d.fuel_summary;

  if (t) {
    const pct = Number(t.fuel_level_pct);
    document.getElementById("fl-pct").textContent = `${pct.toFixed(0)}%`;
    document.getElementById("fl-liters").textContent = `${t.fuel_liters} L / ${v.tank_capacity_liters} L tank`;
    document.getElementById("fl-range").textContent = `${t.estimated_range_km} km`;
    const badge = document.getElementById("fl-badge");
    badge.textContent = pct <= 12 ? "Critical" : pct <= 22 ? "Low Fuel" : "Healthy";
    badge.className = "badge " + (pct <= 12 ? "badge-critical" : pct <= 22 ? "badge-warning" : "badge-normal");
  }
  document.getElementById("fl-type").textContent = `Fuel Type: ${v.fuel_type}`;
  document.getElementById("fl-total-liters").textContent = `${fs.total_liters} L`;
  document.getElementById("fl-entries").textContent = `${fs.entries_count} refill entries`;
  document.getElementById("fl-total-spend").textContent = fmtMoney(fs.total_spend);
  document.getElementById("fl-avg-price").textContent = `Avg ${fmtMoney(fs.avg_price_per_liter)}/L`;

  renderFuelSvgChart("fuel-detail-chart", d.telemetry_history, 220);

  const tbody = document.getElementById("fuel-logs-tbody");
  tbody.innerHTML = d.fuel_logs.length
    ? d.fuel_logs
        .map(
          (f) => `
      <tr>
        <td class="mono">${fmtTime(f.logged_at)}</td>
        <td><strong>${escapeHtml(f.station_name)}</strong>${f.notes ? `<div style="font-size:0.74rem;color:var(--text-secondary);">${escapeHtml(f.notes)}</div>` : ""}</td>
        <td class="mono">${f.liters} L</td>
        <td class="mono">${Number(f.odometer_km).toLocaleString("en-IN")} km</td>
        <td class="mono">${fmtMoney(f.cost)}</td>
        <td><button class="btn btn-ghost btn-sm" onclick="deleteFuelLog(${f.id})" type="button">✕</button></td>
      </tr>`
        )
        .join("")
    : `<tr><td colspan="6" class="empty-state">No fuel refills logged yet.</td></tr>`;
}

// ---------------------------------------------------------------------------
// View 4: Vehicle Health & Diagnostics
// ---------------------------------------------------------------------------
function renderHealthView() {
  const d = state.dashboard;
  const t = d.latest_telemetry;
  if (!t) return;

  renderRadialHealthGauge("health-radial-gauge", Number(t.health_score));
  const pill = document.getElementById("health-status-pill");
  pill.textContent = t.condition_status;
  pill.className = "badge " + conditionBadgeClass(t.condition_status);
  document.getElementById("health-dtc-line").textContent =
    t.dtc_code && t.dtc_code !== "NONE"
      ? `⚠️ Active ECU Fault Code: ${t.dtc_code}`
      : "✅ ECU Fault Code: NONE (All clear)";

  document.getElementById("health-subsystems").innerHTML = [
    sensorTileHtml("Engine Temp", `${t.engine_temp_c}°C`, t.engine_temp_c >= 108 ? "critical" : t.engine_temp_c >= 98 ? "warning" : "normal"),
    sensorTileHtml("Battery Voltage", `${t.battery_voltage} V`, t.battery_voltage < 11.8 ? "critical" : t.battery_voltage < 12.2 ? "warning" : "normal"),
    sensorTileHtml("Engine Oil Life", `${t.oil_life_pct}%`, t.oil_life_pct <= 15 ? "critical" : t.oil_life_pct <= 30 ? "warning" : "normal"),
    sensorTileHtml("Brake Pads", `${t.brake_health_pct}%`, t.brake_health_pct <= 20 ? "critical" : t.brake_health_pct <= 35 ? "warning" : "normal"),
    sensorTileHtml("Coolant Level", Number(t.coolant_ok) ? "Optimal" : "Low / Check", Number(t.coolant_ok) ? "normal" : "critical"),
    sensorTileHtml("OBD-II ECU", t.dtc_code || "NONE", t.dtc_code && t.dtc_code !== "NONE" ? "critical" : "normal"),
  ].join("");

  const tireBox = (label, psi) => `
    <div class="tire-box ${Number(psi) < 29 || Number(psi) > 39 ? "low" : ""}">
      <div style="font-size:0.72rem;color:var(--text-secondary);font-weight:700;">${label}</div>
      <div class="mono" style="font-size:1.15rem;font-weight:800;margin-top:0.2rem;">${psi} PSI</div>
    </div>
  `;

  document.getElementById("tire-schematic").innerHTML = `
    ${tireBox("Front-Left", t.tire_fl_psi)}
    <div class="chassis-center">CHASSIS<br/>TPMS<br/>LIVE</div>
    ${tireBox("Front-Right", t.tire_fr_psi)}
    ${tireBox("Rear-Left", t.tire_rl_psi)}
    ${tireBox("Rear-Right", t.tire_rr_psi)}
  `;

  renderHealthTrendSvg("health-trend-chart", d.telemetry_history, 210);
}

// ---------------------------------------------------------------------------
// View 5: Maintenance & Expenses
// ---------------------------------------------------------------------------
function renderMaintenanceView() {
  const d = state.dashboard;
  const ms = d.maintenance_summary;

  document.getElementById("mt-total-spend").textContent = fmtMoney(ms.total_spend);
  document.getElementById("mt-count").textContent = `${ms.entries_count} maintenance records`;
  document.getElementById("mt-parts-spend").textContent = fmtMoney(ms.parts_cost);
  document.getElementById("mt-labor-spend").textContent = `Labor: ${fmtMoney(ms.labor_cost)}`;
  document.getElementById("mt-cost-km").textContent = `${fmtMoney(ms.cost_per_km)}/km`;
  document.getElementById("mt-tco").textContent = `Maint + Fuel: ${fmtMoney(ms.combined_tco)}`;
  document.getElementById("mt-upcoming-count").textContent = ms.upcoming_services.length;

  const firstUp = ms.upcoming_services[0];
  document.getElementById("mt-next-due").textContent = firstUp
    ? `${firstUp.title}${firstUp.km_remaining !== null ? ` (${firstUp.km_remaining} km left)` : ""}`
    : "No pending services";

  renderMaintBarChart("maint-category-chart", ms.by_category);

  const upList = document.getElementById("maint-upcoming-list");
  upList.innerHTML = ms.upcoming_services.length
    ? ms.upcoming_services
        .map(
          (u) => `
      <div class="alert-item info">
        <div>
          <strong>${escapeHtml(u.title)}</strong>
          <div style="font-size:0.78rem;color:var(--text-secondary);">
            ${escapeHtml(u.category)} • Status: <strong>${escapeHtml(u.status)}</strong>
            ${u.next_due_km ? ` • Due at ${Number(u.next_due_km).toLocaleString("en-IN")} km (${u.km_remaining} km left)` : ""}
            ${u.next_due_date ? ` • Target: ${escapeHtml(u.next_due_date)}` : ""}
          </div>
        </div>
        <span class="badge badge-indigo">${fmtMoney(u.estimated_cost)}</span>
      </div>`
        )
        .join("")
    : `<div class="empty-state">No upcoming maintenance reminders.</div>`;

  const catFilter = document.getElementById("maint-filter-cat").value;
  const filtered = catFilter
    ? d.maintenance_expenses.filter((m) => m.category === catFilter)
    : d.maintenance_expenses;

  const tbody = document.getElementById("maint-ledger-tbody");
  tbody.innerHTML = filtered.length
    ? filtered
        .map(
          (m) => `
      <tr>
        <td class="mono">${escapeHtml(m.service_date)}</td>
        <td><span class="badge badge-info">${escapeHtml(m.category)}</span></td>
        <td>
          <strong>${escapeHtml(m.title)}</strong>
          ${m.notes ? `<div style="font-size:0.75rem;color:var(--text-secondary);">${escapeHtml(m.notes)}</div>` : ""}
        </td>
        <td>
          ${escapeHtml(m.workshop_name)}
          ${m.invoice_ref ? `<div class="mono" style="font-size:0.73rem;color:var(--text-muted);">${escapeHtml(m.invoice_ref)}</div>` : ""}
        </td>
        <td class="mono">${Number(m.odometer_km).toLocaleString("en-IN")} km</td>
        <td class="mono">${fmtMoney(m.parts_cost)}</td>
        <td class="mono">${fmtMoney(m.labor_cost)}</td>
        <td class="mono"><strong>${fmtMoney(m.total_cost)}</strong></td>
        <td>
          <span class="badge ${m.status === "Completed" ? "badge-normal" : m.status === "In Progress" ? "badge-warning" : "badge-indigo"}">
            ${escapeHtml(m.status)}
          </span>
        </td>
        <td style="white-space:nowrap;">
          ${
            m.status !== "Completed"
              ? `<button class="btn btn-emerald btn-sm" onclick="markMaintComplete(${m.id})" type="button">Done</button>`
              : ""
          }
          <button class="btn btn-ghost btn-sm" onclick="deleteMaint(${m.id})" type="button">✕</button>
        </td>
      </tr>`
        )
        .join("")
    : `<tr><td colspan="10" class="empty-state">No maintenance expenses recorded for this filter.</td></tr>`;
}

// ---------------------------------------------------------------------------
// View 6: Alerts & Simulator
// ---------------------------------------------------------------------------
function renderAlertItemHtml(a) {
  return `
    <div class="alert-item ${escapeHtml(a.severity)} ${a.is_acknowledged ? "ack" : ""}">
      <div>
        <div style="display:flex;align-items:center;gap:0.45rem;margin-bottom:0.2rem;">
          <span class="badge ${a.severity === "critical" ? "badge-critical" : a.severity === "warning" ? "badge-warning" : "badge-info"}">${escapeHtml(a.alert_type)}</span>
          <span style="font-size:0.74rem;color:var(--text-muted);">${fmtTime(a.created_at)}</span>
        </div>
        <div style="font-size:0.86rem;">${escapeHtml(a.message)}</div>
      </div>
      ${
        a.is_acknowledged
          ? `<span class="badge badge-normal">Ack</span>`
          : `<button class="btn btn-ghost btn-sm" onclick="ackAlert(${a.id})" type="button">Acknowledge</button>`
      }
    </div>
  `;
}

function renderAlertsView() {
  const alerts = state.dashboard.alerts;
  const container = document.getElementById("full-alerts-list");
  container.innerHTML = alerts.length
    ? alerts.map(renderAlertItemHtml).join("")
    : `<div class="empty-state">No alerts triggered for this vehicle.</div>`;
}

// ---------------------------------------------------------------------------
// Interactive Maps (Leaflet + Offline SVG Radar Fallback)
// ---------------------------------------------------------------------------
function renderMap(elementId, key) {
  const container = document.getElementById(elementId);
  const d = state.dashboard;
  if (!container || !d || !d.latest_telemetry) return;

  const t = d.latest_telemetry;
  const history = d.telemetry_history || [];
  const gf = d.geofence_status;

  if (typeof window.L === "undefined") {
    renderOfflineRadarMap(container, history, t, gf);
    return;
  }

  if (!state.maps[key]) {
    const map = L.map(elementId, { zoomControl: true }).setView([t.latitude, t.longitude], 13);
    const tileLayer = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap",
      maxZoom: 19,
    });
    tileLayer.on("tileerror", () => {
      // If browser has no internet for OSM tiles, keep vector overlays visible on dark canvas
      container.style.background = "radial-gradient(circle at center, #132138, #080e1a)";
    });
    tileLayer.addTo(map);
    state.maps[key] = map;
  }

  const map = state.maps[key];
  map.invalidateSize();
  state.mapLayers[key].forEach((layer) => map.removeLayer(layer));
  state.mapLayers[key] = [];

  if (gf.configured) {
    const circle = L.circle([gf.center_lat, gf.center_lng], {
      radius: gf.radius_m,
      color: gf.inside ? "#10b981" : "#ef4444",
      fillColor: gf.inside ? "#10b981" : "#ef4444",
      fillOpacity: 0.09,
      weight: 2,
      dashArray: "6 6",
    }).addTo(map);
    state.mapLayers[key].push(circle);
  }

  if (history.length > 1) {
    const pts = history.map((p) => [p.latitude, p.longitude]);
    const poly = L.polyline(pts, { color: "#38bdf8", weight: 3.5, opacity: 0.85 }).addTo(map);
    state.mapLayers[key].push(poly);
  }

  const marker = L.circleMarker([t.latitude, t.longitude], {
    radius: 9,
    color: "#ffffff",
    weight: 2.5,
    fillColor: t.condition_status === "Critical" ? "#ef4444" : "#0ea5e9",
    fillOpacity: 1,
  })
    .bindPopup(
      `<strong>${escapeHtml(d.vehicle.name)}</strong><br/>${escapeHtml(t.location_name)}<br/>Speed: ${t.speed_kmh} km/h • Fuel: ${t.fuel_level_pct}%`
    )
    .addTo(map);
  state.mapLayers[key].push(marker);
  map.setView([t.latitude, t.longitude], 13);
}

function renderOfflineRadarMap(container, history, latest, gf) {
  const pts = history.length ? history : [latest];
  const lats = pts.map((p) => Number(p.latitude));
  const lngs = pts.map((p) => Number(p.longitude));
  const minLat = Math.min(...lats) - 0.008;
  const maxLat = Math.max(...lats) + 0.008;
  const minLng = Math.min(...lngs) - 0.008;
  const maxLng = Math.max(...lngs) + 0.008;
  const w = 600;
  const h = 320;
  const toX = (lng) => 40 + ((lng - minLng) / (maxLng - minLng || 0.01)) * (w - 80);
  const toY = (lat) => h - 40 - ((lat - minLat) / (maxLat - minLat || 0.01)) * (h - 80);

  const pathD = pts.map((p, i) => `${i === 0 ? "M" : "L"}${toX(p.longitude).toFixed(1)},${toY(p.latitude).toFixed(1)}`).join(" ");
  const cx = toX(latest.longitude);
  const cy = toY(latest.latitude);

  container.innerHTML = `
    <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:100%;display:block;background:radial-gradient(circle at center,#12223a,#070c16);">
      <defs>
        <pattern id="grid-${container.id}" width="30" height="30" patternUnits="userSpaceOnUse">
          <path d="M 30 0 L 0 0 0 30" fill="none" stroke="rgba(148,163,184,0.09)" stroke-width="1"/>
        </pattern>
      </defs>
      <rect width="${w}" height="${h}" fill="url(#grid-${container.id})" />
      ${gf.configured ? `<circle cx="${toX(gf.center_lng)}" cy="${toY(gf.center_lat)}" r="75" fill="rgba(16,185,129,0.08)" stroke="${gf.inside ? "#10b981" : "#ef4444"}" stroke-dasharray="5 5" stroke-width="2" />` : ""}
      <path d="${pathD}" fill="none" stroke="#38bdf8" stroke-width="3" stroke-linecap="round" />
      <circle cx="${cx}" cy="${cy}" r="14" fill="rgba(56,189,248,0.22)" />
      <circle cx="${cx}" cy="${cy}" r="7" fill="#38bdf8" stroke="#fff" stroke-width="2" />
      <text x="16" y="24" fill="#94a3b8" font-size="12" font-family="monospace">GPS Coordinate Radar (${Number(latest.latitude).toFixed(4)}, ${Number(latest.longitude).toFixed(4)})</text>
    </svg>
  `;
}

// ---------------------------------------------------------------------------
// Custom SVG Charts & Gauges (Zero external dependency, 100% offline safe)
// ---------------------------------------------------------------------------
function renderFuelSvgChart(containerId, history, height = 160) {
  const el = document.getElementById(containerId);
  if (!el) return;
  if (!history || history.length === 0) {
    el.innerHTML = `<div class="empty-state">No telemetry data yet.</div>`;
    return;
  }
  const w = 520;
  const pad = 26;
  const pts = history.slice(-16);
  const stepX = pts.length > 1 ? (w - pad * 2) / (pts.length - 1) : 0;
  const coords = pts.map((p, i) => {
    const x = pad + i * stepX;
    const y = height - pad - (Number(p.fuel_level_pct) / 100) * (height - pad * 2);
    return { x, y, val: Number(p.fuel_level_pct) };
  });
  const lineD = coords.map((c, i) => `${i === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
  const areaD = `${lineD} L${coords[coords.length - 1].x.toFixed(1)},${height - pad} L${coords[0].x.toFixed(1)},${height - pad} Z`;
  const y20 = height - pad - 0.2 * (height - pad * 2);

  el.innerHTML = `
    <svg viewBox="0 0 ${w} ${height}" style="width:100%;height:${height}px;display:block;">
      <line x1="${pad}" y1="${y20}" x2="${w - pad}" y2="${y20}" stroke="rgba(245,158,11,0.5)" stroke-dasharray="4 4" />
      <text x="${w - pad - 58}" y="${y20 - 5}" fill="#f59e0b" font-size="10" font-family="sans-serif">20% Low Fuel</text>
      <path d="${areaD}" fill="rgba(16,185,129,0.16)" />
      <path d="${lineD}" fill="none" stroke="#10b981" stroke-width="2.5" stroke-linejoin="round" />
      ${coords.map((c) => `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="3.2" fill="#10b981"><title>${c.val}%</title></circle>`).join("")}
    </svg>
  `;
}

function renderRadialHealthGauge(containerId, score) {
  const el = document.getElementById(containerId);
  if (!el) return;
  const r = 56;
  const c = 2 * Math.PI * r;
  const offset = c * (1 - Math.max(0, Math.min(100, score)) / 100);
  const color = score < 60 ? "#ef4444" : score < 82 ? "#f59e0b" : "#10b981";
  el.innerHTML = `
    <svg width="150" height="150" viewBox="0 0 150 150">
      <circle cx="75" cy="75" r="${r}" fill="none" stroke="rgba(148,163,184,0.16)" stroke-width="12" />
      <circle cx="75" cy="75" r="${r}" fill="none" stroke="${color}" stroke-width="12" stroke-linecap="round"
        stroke-dasharray="${c}" stroke-dashoffset="${offset}" transform="rotate(-90 75 75)" />
      <text x="75" y="79" text-anchor="middle" fill="currentColor" font-size="28" font-weight="800">${score}</text>
      <text x="75" y="99" text-anchor="middle" fill="#94a3b8" font-size="11">/ 100 HEALTH</text>
    </svg>
  `;
}

function renderHealthTrendSvg(containerId, history, height = 200) {
  const el = document.getElementById(containerId);
  if (!el || !history || history.length === 0) return;
  const w = 820;
  const pad = 28;
  const pts = history.slice(-20);
  const stepX = pts.length > 1 ? (w - pad * 2) / (pts.length - 1) : 0;

  const healthCoords = pts.map((p, i) => ({
    x: pad + i * stepX,
    y: height - pad - (Number(p.health_score) / 100) * (height - pad * 2),
    v: p.health_score,
  }));
  const tempCoords = pts.map((p, i) => ({
    x: pad + i * stepX,
    y: height - pad - (Math.min(130, Math.max(50, Number(p.engine_temp_c))) - 50) / 80 * (height - pad * 2),
    v: p.engine_temp_c,
  }));
  const hD = healthCoords.map((c, i) => `${i === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
  const tD = tempCoords.map((c, i) => `${i === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");

  el.innerHTML = `
    <div style="display:flex;gap:1rem;font-size:0.78rem;margin-bottom:0.4rem;">
      <span style="color:#38bdf8;">● Health Score (0–100)</span>
      <span style="color:#f59e0b;">● Engine Temp (50–130°C)</span>
    </div>
    <svg viewBox="0 0 ${w} ${height}" style="width:100%;height:${height}px;display:block;">
      <path d="${hD}" fill="none" stroke="#38bdf8" stroke-width="2.5" />
      <path d="${tD}" fill="none" stroke="#f59e0b" stroke-width="2" stroke-dasharray="5 3" />
      ${healthCoords.map((c) => `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="3" fill="#38bdf8"><title>Health: ${c.v}</title></circle>`).join("")}
      ${tempCoords.map((c) => `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="3" fill="#f59e0b"><title>Temp: ${c.v}°C</title></circle>`).join("")}
    </svg>
  `;
}

function renderMaintBarChart(containerId, items) {
  const el = document.getElementById(containerId);
  if (!el) return;
  if (!items || items.length === 0) {
    el.innerHTML = `<div class="empty-state" style="padding:1rem;">No expense categories yet.</div>`;
    return;
  }
  const maxVal = Math.max(...items.map((x) => Number(x.amount)), 1);
  el.innerHTML = items
    .map((item) => {
      const pct = Math.max(4, (Number(item.amount) / maxVal) * 100);
      return `
        <div style="margin-bottom:0.65rem;">
          <div style="display:flex;justify-content:space-between;font-size:0.8rem;margin-bottom:0.25rem;">
            <span>${escapeHtml(item.category)}</span>
            <strong class="mono">${fmtMoney(item.amount)}</strong>
          </div>
          <div class="progress-track">
            <div class="progress-fill" style="width:${pct.toFixed(1)}%;background:linear-gradient(90deg,#38bdf8,#818cf8);"></div>
          </div>
        </div>
      `;
    })
    .join("");
}

// ---------------------------------------------------------------------------
// Actions & Event Handlers
// ---------------------------------------------------------------------------
async function runSim(mode) {
  if (!state.activeVehicleId) return;
  const res = await apiFetch(`/api/vehicles/${state.activeVehicleId}/simulate`, {
    method: "POST",
    body: JSON.stringify({ mode }),
  });
  await loadVehicles(state.activeVehicleId);
  if (res.generated_alerts && res.generated_alerts.length > 0) {
    showToast(`Telemetry updated • ${res.generated_alerts.length} alert(s) triggered!`);
  } else {
    showToast(`Simulated telemetry ping (${mode}) recorded.`);
  }
}
window.runSim = runSim;

async function ackAlert(alertId) {
  await apiFetch(`/api/alerts/${alertId}/acknowledge`, { method: "POST" });
  await loadVehicles(state.activeVehicleId);
  showToast("Alert acknowledged.");
}
window.ackAlert = ackAlert;

async function markMaintComplete(expenseId) {
  await apiFetch(`/api/maintenance/${expenseId}`, {
    method: "PATCH",
    body: JSON.stringify({ status: "Completed" }),
  });
  await loadVehicles(state.activeVehicleId);
  showToast("Maintenance marked as completed.");
}
window.markMaintComplete = markMaintComplete;

async function deleteMaint(expenseId) {
  await apiFetch(`/api/maintenance/${expenseId}`, { method: "DELETE" });
  await loadVehicles(state.activeVehicleId);
  showToast("Maintenance record removed.");
}
window.deleteMaint = deleteMaint;

async function deleteFuelLog(logId) {
  await apiFetch(`/api/fuel/${logId}`, { method: "DELETE" });
  await loadVehicles(state.activeVehicleId);
  showToast("Fuel entry deleted.");
}
window.deleteFuelLog = deleteFuelLog;

document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.view));
});

document.getElementById("btn-open-add-vehicle").addEventListener("click", () => openModal("modal-add-vehicle"));
document.getElementById("btn-open-maint").addEventListener("click", () => openModal("modal-maint"));
document.getElementById("btn-open-fuel").addEventListener("click", () => openModal("modal-fuel"));
document.getElementById("btn-sim-drive").addEventListener("click", () => runSim("drive"));
document.getElementById("btn-loc-drive").addEventListener("click", () => runSim("drive"));
document.getElementById("btn-loc-breach").addEventListener("click", () => runSim("geofence_exit"));

document.getElementById("btn-auto-sim").addEventListener("click", (e) => {
  if (state.autoSimTimer) {
    clearInterval(state.autoSimTimer);
    state.autoSimTimer = null;
    e.currentTarget.textContent = "▶ Auto Live GPS: OFF";
    showToast("Auto live telemetry paused.");
  } else {
    state.autoSimTimer = setInterval(() => runSim("drive"), 4000);
    e.currentTarget.textContent = "⏸ Auto Live GPS: ON";
    showToast("Live GPS telemetry simulation started (every 4s).");
  }
});

document.getElementById("btn-theme-toggle").addEventListener("click", (e) => {
  document.body.classList.toggle("light-theme");
  const isLight = document.body.classList.contains("light-theme");
  e.currentTarget.textContent = isLight ? "🌙 Dark Mode" : "☀️ Light Mode";
});

document.getElementById("btn-logout").addEventListener("click", async () => {
  await apiFetch("/api/auth/logout", { method: "POST" });
  window.location.href = "/login";
});

document.getElementById("maint-filter-cat").addEventListener("change", () => {
  if (state.dashboard) renderMaintenanceView();
});

document.getElementById("btn-export-csv").addEventListener("click", () => {
  if (!state.activeVehicleId) return;
  window.location.href = `/api/vehicles/${state.activeVehicleId}/maintenance/export`;
});

document.getElementById("btn-ack-all").addEventListener("click", async () => {
  if (!state.activeVehicleId) return;
  await apiFetch(`/api/vehicles/${state.activeVehicleId}/alerts/acknowledge-all`, { method: "POST" });
  await loadVehicles(state.activeVehicleId);
  showToast("All alerts acknowledged.");
});

document.getElementById("btn-gf-current").addEventListener("click", () => {
  if (!state.dashboard || !state.dashboard.latest_telemetry) return;
  document.getElementById("gf-lat").value = state.dashboard.latest_telemetry.latitude;
  document.getElementById("gf-lng").value = state.dashboard.latest_telemetry.longitude;
});

document.getElementById("geofence-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!state.activeVehicleId) return;
  await apiFetch(`/api/vehicles/${state.activeVehicleId}/geofence`, {
    method: "PUT",
    body: JSON.stringify({
      geofence_lat: Number(document.getElementById("gf-lat").value),
      geofence_lng: Number(document.getElementById("gf-lng").value),
      geofence_radius_m: Number(document.getElementById("gf-radius").value),
    }),
  });
  await selectVehicle(state.activeVehicleId);
  showToast("Geofence boundary updated.");
});

document.getElementById("form-add-vehicle").addEventListener("submit", async (e) => {
  e.preventDefault();
  const res = await apiFetch("/api/vehicles", {
    method: "POST",
    body: JSON.stringify({
      name: document.getElementById("av-name").value.trim(),
      plate_number: document.getElementById("av-plate").value.trim(),
      make: document.getElementById("av-make").value.trim(),
      model: document.getElementById("av-model").value.trim(),
      year: Number(document.getElementById("av-year").value),
      fuel_type: document.getElementById("av-fuel").value,
      tank_capacity_liters: Number(document.getElementById("av-tank").value),
      odometer_km: Number(document.getElementById("av-odo").value),
      latitude: Number(document.getElementById("av-lat").value),
      longitude: Number(document.getElementById("av-lng").value),
    }),
  });
  closeModal("modal-add-vehicle");
  e.target.reset();
  await loadVehicles(res.vehicle.id);
  showToast(`Vehicle ${res.vehicle.name} registered!`);
});

document.getElementById("form-maint").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!state.activeVehicleId) return;
  await apiFetch(`/api/vehicles/${state.activeVehicleId}/maintenance`, {
    method: "POST",
    body: JSON.stringify({
      service_date: document.getElementById("mt-date").value,
      category: document.getElementById("mt-category").value,
      title: document.getElementById("mt-title").value.trim(),
      workshop_name: document.getElementById("mt-workshop").value.trim(),
      status: document.getElementById("mt-status").value,
      odometer_km: Number(document.getElementById("mt-odo").value),
      invoice_ref: document.getElementById("mt-inv").value.trim(),
      parts_cost: Number(document.getElementById("mt-parts").value),
      labor_cost: Number(document.getElementById("mt-labor").value),
      next_due_km: document.getElementById("mt-next-km").value || null,
      next_due_date: document.getElementById("mt-next-date").value || null,
      notes: document.getElementById("mt-notes").value.trim(),
    }),
  });
  closeModal("modal-maint");
  e.target.reset();
  await loadVehicles(state.activeVehicleId);
  showToast("Maintenance expense logged & vehicle health synced.");
});

document.getElementById("form-fuel").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!state.activeVehicleId) return;
  await apiFetch(`/api/vehicles/${state.activeVehicleId}/fuel`, {
    method: "POST",
    body: JSON.stringify({
      liters: Number(document.getElementById("fl-in-liters").value),
      cost: Number(document.getElementById("fl-in-cost").value),
      odometer_km: Number(document.getElementById("fl-in-odo").value),
      station_name: document.getElementById("fl-in-station").value.trim(),
      full_tank: document.getElementById("fl-in-full").checked,
      notes: document.getElementById("fl-in-notes").value.trim(),
    }),
  });
  closeModal("modal-fuel");
  e.target.reset();
  await loadVehicles(state.activeVehicleId);
  showToast("Fuel refill logged & tank gauge updated.");
});

document.getElementById("form-sensor").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!state.activeVehicleId) return;
  const res = await apiFetch(`/api/vehicles/${state.activeVehicleId}/telemetry`, {
    method: "POST",
    body: JSON.stringify({
      fuel_level_pct: Number(document.getElementById("sn-fuel").value),
      engine_temp_c: Number(document.getElementById("sn-temp").value),
      battery_voltage: Number(document.getElementById("sn-batt").value),
      oil_life_pct: Number(document.getElementById("sn-oil").value),
      brake_health_pct: Number(document.getElementById("sn-brake").value),
      dtc_code: document.getElementById("sn-dtc").value.trim() || "NONE",
      tire_fl_psi: Number(document.getElementById("sn-tfl").value),
      tire_fr_psi: Number(document.getElementById("sn-tfr").value),
      tire_rl_psi: Number(document.getElementById("sn-trl").value),
      tire_rr_psi: Number(document.getElementById("sn-trr").value),
      location_name: "Manual Telemetry Diagnostic Ping",
    }),
  });
  closeModal("modal-sensor");
  await loadVehicles(state.activeVehicleId);
  const alertCount = (res.generated_alerts || []).length;
  showToast(alertCount ? `Telemetry ingested • ${alertCount} alert(s) triggered.` : "Telemetry ingested • All thresholds normal.");
});

// Close modals on backdrop click
document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
  backdrop.addEventListener("click", (e) => {
    if (e.target === backdrop) backdrop.classList.remove("open");
  });
});

initDashboard();
