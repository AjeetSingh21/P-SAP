import React, { useEffect, useRef, useState } from "react";

// 2D Emergency Response City Simulation
// Single-file React component (default export) using Tailwind CSS for styling.
// Features:
// - City rendered as a grid of regions (clickable)
// - Each region has a configurable number of emergency vehicles
// - You can send a "report" (message) from the front end; backend evaluates and assigns a vehicle from that region
// - Vehicles animate towards incidents, then become busy and return to idle
// - Optional auto incident generator

// Usage: Drop into a React + Tailwind project. This component is a self-contained demo.

const GRID_ROWS = 4;
const GRID_COLS = 4;
const SVG_SIZE = 680; // px

function makeInitialRegions() {
  const regions = [];
  let id = 1;
  for (let r = 0; r < GRID_ROWS; r++) {
    for (let c = 0; c < GRID_COLS; c++) {
      const vehicles = [];
      const num = 1 + Math.floor(Math.random() * 3); // 1-3 vehicles per region
      for (let v = 0; v < num; v++) {
        vehicles.push({
          id: `V${id}${v}`,
          status: "idle",
          // position relative inside region (we will compute absolute later)
          rx: 0.25 + 0.5 * Math.random(),
          ry: 0.25 + 0.5 * Math.random(),
        });
      }

      regions.push({
        id: `R${id}`,
        row: r,
        col: c,
        name: `Region ${id}`,
        vehicles,
      });
      id++;
    }
  }
  return regions;
}

export default function EmergencyCitySimulation() {
  const [regions, setRegions] = useState(makeInitialRegions);
  const [incidents, setIncidents] = useState([]); // {id, regionId, x,y,status}
  const [logs, setLogs] = useState([]);
  const [autoMode, setAutoMode] = useState(false);
  const [incomingMsg, setIncomingMsg] = useState("");
  const [tick, setTick] = useState(0);
  const nextIncidentId = useRef(1);
  const intervalRef = useRef(null);

  // compute region rectangle size
  const cellW = SVG_SIZE / GRID_COLS;
  const cellH = SVG_SIZE / GRID_ROWS;

  // helper to log
  function pushLog(text) {
    setLogs((l) => [{ t: new Date().toLocaleTimeString(), text }, ...l].slice(0, 200));
  }

  // convert region-relative vehicle coords to absolute SVG coords
  function vehicleAbsolutePos(region, vehicle) {
    const x = region.col * cellW + vehicle.rx * cellW;
    const y = region.row * cellH + vehicle.ry * cellH;
    return { x, y };
  }

  // Add incident (report) in region by id, simulated front-end message content
  function reportIncident(regionId, msg = "") {
    const id = `I${nextIncidentId.current++}`;
    const region = regions.find((r) => r.id === regionId);
    if (!region) return;
    // place incident at random location inside region
    const ix = region.col * cellW + (0.15 + Math.random() * 0.7) * cellW;
    const iy = region.row * cellH + (0.15 + Math.random() * 0.7) * cellH;
    const incident = { id, regionId, x: ix, y: iy, status: "reported", msg };
    setIncidents((s) => [incident, ...s]);
    pushLog(`Front-end: Received report ${id} for ${region.name} - "${msg}"`);

    // simulate backend evaluation then assignment
    pushLog(`Backend: Evaluating message ${id}...`);
    setTimeout(() => assignVehicleToIncident(incident), 800 + Math.random() * 1200);
  }

  function assignVehicleToIncident(incident) {
    setIncidents((incs) => incs.map((i) => (i.id === incident.id ? { ...i, status: "evaluated" } : i)));
    pushLog(`Backend: Assigning vehicle for ${incident.id} in ${incident.regionId}...`);

    // find region and an idle vehicle
    setRegions((rs) => {
      const newRegions = rs.map((r) => {
        if (r.id !== incident.regionId) return r;
        // find first idle vehicle
        const vIndex = r.vehicles.findIndex((v) => v.status === "idle");
        if (vIndex === -1) return r; // no vehicle available

        // mark vehicle as dispatched
        const newVehicles = r.vehicles.map((v, idx) =>
          idx === vIndex ? { ...v, status: "dispatched", targetIncidentId: incident.id } : v
        );
        pushLog(`Dispatcher: Vehicle ${r.vehicles[vIndex].id} assigned to ${incident.id} (from ${r.name}).`);
        return { ...r, vehicles: newVehicles };
      });

      // if no idle vehicle found in region, push log and attempt mutual aid from nearest region
      const region = newRegions.find((nr) => nr.id === incident.regionId);
      if (region && !region.vehicles.some((v) => v.status === "dispatched" && v.targetIncidentId === incident.id)) {
        pushLog(`Dispatcher: No idle vehicles in ${region.name}. Requesting mutual aid...`);
        // find any idle vehicle anywhere (simple fallback)
        const fallback = newRegions.flatMap((r) => (
          r.vehicles.map((v) => ({ region: r, vehicle: v }))
        )).find((item) => item.vehicle.status === "idle");
        if (fallback) {
          // mark that vehicle
          const updated = newRegions.map((r) => {
            if (r.id !== fallback.region.id) return r;
            const vs = r.vehicles.map((v) =>
              v.id === fallback.vehicle.id ? { ...v, status: "dispatched", targetIncidentId: incident.id } : v
            );
            pushLog(`Mutual aid: Vehicle ${fallback.vehicle.id} from ${r.name} assigned to ${incident.id}.`);
            return { ...r, vehicles: vs };
          });
          return updated;
        } else {
          pushLog(`No vehicles available anywhere. ${incident.id} queued.`);
        }
      }

      return newRegions;
    });

    // set incident status to assigned if we found
    setIncidents((incs) => incs.map((i) => (i.id === incident.id ? { ...i, status: "assigned" } : i)));
  }

  // tick to update vehicle movements
  useEffect(() => {
    let raf = null;
    let last = performance.now();

    function step(now) {
      const dt = now - last;
      last = now;
      // move dispatched vehicles toward their incident
      setRegions((rs) => {
        let changed = false;
        const nextRegions = rs.map((r) => {
          const newVehicles = r.vehicles.map((v) => {
            if (v.status !== "dispatched" && v.status !== "enroute") return v;
            const targetIncident = incidents.find((inc) => inc.id === v.targetIncidentId);
            if (!targetIncident) return v;
            const abs = vehicleAbsolutePos(r, v);
            const dx = targetIncident.x - abs.x;
            const dy = targetIncident.y - abs.y;
            const dist = Math.sqrt(dx * dx + dy * dy);
            if (dist < 4) {
              // arrived
              changed = true;
              pushLog(`Vehicle ${v.id} arrived at ${targetIncident.id}.`);
              // mark incident as responded
              setIncidents((incs) => incs.map((inc) => (inc.id === targetIncident.id ? { ...inc, status: "responded" } : inc)));

              // mark vehicle busy for some time then return to idle
              setTimeout(() => {
                setRegions((rrs) =>
                  rrs.map((rr) => ({
                    ...rr,
                    vehicles: rr.vehicles.map((vv) =>
                      vv.id === v.id ? { ...vv, status: "idle", targetIncidentId: undefined } : vv
                    ),
                  }))
                );
                pushLog(`Vehicle ${v.id} finished at ${targetIncident.id} and is now idle.`);
                // close the incident after completion
                setIncidents((incs) => incs.map((inc) => (inc.id === targetIncident.id ? { ...inc, status: "closed" } : inc)));
              }, 4000 + Math.random() * 4000);

              return { ...v, status: "busy" };
            }

            // move proportionally to dt
            const speed = 0.12 + Math.random() * 0.12; // pixels per ms
            const tmove = Math.min(1, (speed * dt) / dist);
            const newAbsX = abs.x + dx * tmove;
            const newAbsY = abs.y + dy * tmove;
            // convert back to region relative
            const newRx = (newAbsX - r.col * cellW) / cellW;
            const newRy = (newAbsY - r.row * cellH) / cellH;
            changed = changed || Math.abs(newRx - v.rx) > 1e-4 || Math.abs(newRy - v.ry) > 1e-4;
            return { ...v, status: "enroute", rx: Math.max(0.02, Math.min(0.98, newRx)), ry: Math.max(0.02, Math.min(0.98, newRy)) };
          });
          return { ...r, vehicles: newVehicles };
        });
        return changed ? nextRegions : rs;
      });

      raf = requestAnimationFrame(step);
    }

    raf = requestAnimationFrame(step);

    return () => cancelAnimationFrame(raf);
  }, [incidents]);

  // Auto incident generator
  useEffect(() => {
    if (!autoMode) {
      if (intervalRef.current) {
        clearInterval(intervalRef.current);
        intervalRef.current = null;
      }
      return;
    }
    intervalRef.current = setInterval(() => {
      const r = regions[Math.floor(Math.random() * regions.length)];
      reportIncident(r.id, `Auto-generated: accident reported in ${r.name}`);
    }, 3000 + Math.random() * 4000);

    return () => clearInterval(intervalRef.current);
  }, [autoMode, regions]);

  // UI handlers
  function handleRegionClick(region) {
    // open quick dialog: report incident in this region
    const msg = `Report from UI: Incident at ${region.name}`;
    reportIncident(region.id, msg);
  }

  function handleSendMessage() {
    // parse region mention if present, otherwise random region
    const match = incomingMsg.match(/R(\d+)/i);
    let region = regions[Math.floor(Math.random() * regions.length)];
    if (match) {
      const id = `R${match[1]}`;
      const found = regions.find((r) => r.id === id);
      if (found) region = found;
    }
    reportIncident(region.id, incomingMsg || `Manual report to ${region.name}`);
    setIncomingMsg("");
  }

  function resetSimulation() {
    setRegions(makeInitialRegions());
    setIncidents([]);
    setLogs([]);
    nextIncidentId.current = 1;
    pushLog("Simulation reset.");
  }

  return (
    <div className="p-4 flex gap-4 flex-col lg:flex-row">
      <div className="bg-white shadow rounded-xl p-4 w-full lg:w-3/4">
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-lg font-semibold">2D City — Emergency Response Simulation</h2>
          <div className="flex gap-2 items-center">
            <button
              className="px-3 py-1 rounded bg-indigo-600 text-white text-sm"
              onClick={() => setAutoMode((s) => !s)}
            >
              {autoMode ? "Stop Auto Incidents" : "Start Auto Incidents"}
            </button>
            <button className="px-3 py-1 rounded border" onClick={resetSimulation}>
              Reset
            </button>
          </div>
        </div>

        <svg viewBox={`0 0 ${SVG_SIZE} ${SVG_SIZE}`} className="w-full border rounded">
          {/* regions grid */}
          {regions.map((region) => {
            const x = region.col * cellW;
            const y = region.row * cellH;
            return (
              <g key={region.id}>
                <rect
                  x={x}
                  y={y}
                  width={cellW}
                  height={cellH}
                  fill="#f8fafc"
                  stroke="#e2e8f0"
                  strokeWidth={1}
                  onClick={() => handleRegionClick(region)}
                  style={{ cursor: "pointer" }}
                />
                <text x={x + 8} y={y + 16} fontSize={12} fill="#0f172a">
                  {region.name}
                </text>

                {/* vehicles */}
                {region.vehicles.map((v) => {
                  const pos = vehicleAbsolutePos(region, v);
                  const color = v.status === "idle" ? "green" : v.status === "enroute" ? "orange" : "red";
                  return (
                    <g key={v.id}>
                      <circle cx={pos.x} cy={pos.y} r={8} fill={color} stroke="#0b1220" />
                      <text x={pos.x + 10} y={pos.y + 4} fontSize={10} fill="#021024">
                        {v.id}
                      </text>
                    </g>
                  );
                })}
              </g>
            );
          })}

          {/* incidents */}
          {incidents.map((inc) => (
            <g key={inc.id}>
              <circle cx={inc.x} cy={inc.y} r={12} fill="rgba(220,38,38,0.85)" stroke="#7f1d1d" />
              <text x={inc.x + 16} y={inc.y + 6} fontSize={12} fill="#7f1d1d">
                {inc.id} ({inc.status})
              </text>
            </g>
          ))}
        </svg>

        <div className="mt-3 grid grid-cols-1 md:grid-cols-2 gap-3">
          <div className="p-2 border rounded">
            <h3 className="font-semibold">Send Report (front-end)</h3>
            <textarea
              className="w-full h-20 mt-2 p-2 border rounded"
              placeholder={`Type message here. To target a specific region include its id e.g. R3`}
              value={incomingMsg}
              onChange={(e) => setIncomingMsg(e.target.value)}
            />
            <div className="flex gap-2 mt-2">
              <button className="px-3 py-1 bg-emerald-600 text-white rounded" onClick={handleSendMessage}>
                Send Report
              </button>
              <button
                className="px-3 py-1 border rounded"
                onClick={() => {
                  // quick: send to a random region
                  const r = regions[Math.floor(Math.random() * regions.length)];
                  reportIncident(r.id, `Quick UI click: incident in ${r.name}`);
                }}
              >
                Quick random report
              </button>
            </div>
          </div>

          <div className="p-2 border rounded">
            <h3 className="font-semibold">State / Controls</h3>
            <div className="text-sm mt-2">
              <div>Regions: {regions.length}</div>
              <div>Active incidents: {incidents.filter((i) => i.status !== "closed").length}</div>
              <div>Vehicles total: {regions.reduce((s, r) => s + r.vehicles.length, 0)}</div>
            </div>

            <div className="mt-3">
              <h4 className="font-medium">Region Summary</h4>
              <div className="max-h-40 overflow-auto mt-2 text-sm">
                {regions.map((r) => (
                  <div key={r.id} className="flex items-center gap-3 py-1 border-b">
                    <div className="flex-1">
                      <div className="font-medium">{r.name}</div>
                      <div className="text-xs">Vehicles: {r.vehicles.length}</div>
                    </div>
                    <div className="text-xs">
                      {r.vehicles.map((v) => (
                        <div key={v.id}>{v.id}: {v.status}</div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>

      <div className="w-full lg:w-1/4 flex flex-col gap-3">
        <div className="p-3 bg-white shadow rounded">
          <h3 className="font-semibold">Activity Log</h3>
          <div className="max-h-72 overflow-auto mt-2 text-sm">
            {logs.length === 0 && <div className="text-xs text-gray-500">No activity yet.</div>}
            {logs.map((l, idx) => (
              <div key={idx} className="py-1 border-b">
                <div className="text-xs text-gray-500">{l.t}</div>
                <div className="text-sm">{l.text}</div>
              </div>
            ))}
          </div>
        </div>

        <div className="p-3 bg-white shadow rounded text-sm">
          <h3 className="font-semibold">How it works</h3>
          <ol className="list-decimal list-inside mt-2">
            <li>Front-end receives a report (you can type a message or click a region).</li>
            <li>Backend evaluates the message (simulated delay) and assigns a vehicle in the same region if available.</li>
            <li>If none are available, the dispatcher requests mutual aid from other regions.</li>
            <li>Assigned vehicle moves to the incident, stays busy, then returns to idle.</li>
          </ol>
        </div>

        <div className="p-3 bg-white shadow rounded text-sm">
          <h3 className="font-semibold">Tips</h3>
          <ul className="list-disc ml-5 mt-2">
            <li>Click on map regions to generate a report in that region.</li>
            <li>Include a region id (e.g. R5) in your typed message to target a region.</li>
            <li>Toggle "Start Auto Incidents" to test load and mutual aid logic.</li>
          </ul>
        </div>
      </div>
    </div>
  );
}
