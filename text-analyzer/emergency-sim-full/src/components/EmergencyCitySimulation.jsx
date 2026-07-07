import React, { useEffect, useRef, useState } from "react";
import callSignGroups from "../Data/call_sign_groups.json";
import io from "socket.io-client";


const SVG_SIZE = 1200;
const REGION_COUNT = 8;
const JUNCTIONS_PER_REGION = 4;
const GRID_COLS = 4; // 4 columns, 2 rows

// Helper to interpolate between two points
function lerp(a, b, t) {
  return a + (b - a) * t;
}

// Generate junctions and roads for each region
function makeRegionsFromData() {
  const regions = [];
  let regionId = 1;
  let regionCount = 0;
  Object.entries(callSignGroups).forEach(([callSign, stations]) => {
    stations.forEach((station, idx) => {
      if (regionCount >= REGION_COUNT) return;
      const { "Police Station": name, "Incidents Number": incidents } = station;
      const numVehicles = Math.max(1, Math.round(incidents / 200));
      // Junctions: one is police station, others are road junctions
      const junctions = Array.from({ length: JUNCTIONS_PER_REGION }, (_, j) => ({
        id: `J${regionId}-${j + 1}`,
        rx: 0.2 + 0.6 * Math.random(),
        ry: 0.2 + 0.6 * Math.random(),
        isStation: j === 0, // first junction is police station
        cctvs: [
          { id: `CCTV${regionId}-${j + 1}-1` },
          { id: `CCTV${regionId}-${j + 1}-2` },
        ],
      }));
      // Connect junctions in a simple path (can be improved)
      const roads = [];
      for (let j = 0; j < JUNCTIONS_PER_REGION - 1; j++) {
        roads.push([junctions[j].id, junctions[j + 1].id]);
      }
      const vehicles = Array.from({ length: numVehicles }, (_, v) => ({
        id: `V${regionId}-${v + 1}`,
        status: "idle",
        atJunction: junctions[0].id, // start at station
        progress: 0, // for animation
        path: [],
      }));
      regions.push({
        id: `R${regionId}`,
        name,
        callSign,
        incidents,
        vehicles,
        junctions,
        roads,
        row: Math.floor((regionId - 1) / GRID_COLS),
        col: (regionId - 1) % GRID_COLS,
      });
      regionId++;
      regionCount++;
    });
  });
  return regions;
}

// Find junction by id
function findJunction(region, junctionId) {
  return region.junctions.find(j => j.id === junctionId);
}

// Simple path: station -> incident junction (can be improved with graph search)
function getPath(region, fromId, toId) {
  const idxFrom = region.junctions.findIndex(j => j.id === fromId);
  const idxTo = region.junctions.findIndex(j => j.id === toId);
  if (idxFrom === -1 || idxTo === -1) return [];
  if (idxFrom < idxTo) {
    return region.junctions.slice(idxFrom, idxTo + 1).map(j => j.id);
  } else {
    return region.junctions.slice(idxTo, idxFrom + 1).reverse().map(j => j.id);
  }
}

export default function EmergencyCitySimulation() {
  const [regions, setRegions] = useState(makeRegionsFromData);
  const [incidents, setIncidents] = useState([]);
  const [logs, setLogs] = useState([]);
  const [incomingMsg, setIncomingMsg] = useState("");
  const nextIncidentId = useRef(1);

  // Animation loop
  useEffect(() => {
    const interval = setInterval(() => {
      setRegions(regs => regs.map(region => ({
        ...region,
        vehicles: region.vehicles.map(vehicle => {
          if (vehicle.status !== "moving" || vehicle.path.length < 2) return vehicle;
          let { progress } = vehicle;
          progress += 0.03; // speed
          if (progress >= 1) {
            // Arrived at destination
            return { ...vehicle, status: "idle", atJunction: vehicle.path[vehicle.path.length - 1], progress: 0, path: [] };
          }
          return { ...vehicle, progress };
        }),
      })));
    }, 50);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
  const socket = io("http://localhost:4000");

  socket.on("incident:new", (data) => {
    console.log("Incident from backend:", data);
    const { station, coordinates } = data;

    // Pick matching region by name (fallback to first region)
    const region = regions.find((r) => r.name === station) || regions[0];
    reportIncident(region.id, coordinates, `Backend: ${station}`);
  });

  return () => socket.disconnect();
}, [regions]);


  // compute region rectangle size
  const gridCols = GRID_COLS;
  const gridRows = Math.ceil(REGION_COUNT / GRID_COLS);
  const cellW = SVG_SIZE / gridCols;
  const cellH = SVG_SIZE / gridRows;

  function pushLog(text) {
    setLogs((l) => [{ t: new Date().toLocaleTimeString(), text }, ...l].slice(0, 200));
  }

  function junctionAbsolutePos(region, junction) {
    const x = region.col * cellW + junction.rx * cellW;
    const y = region.row * cellH + junction.ry * cellH;
    return { x, y };
  }

  // Add incident (API call simulation)
  function reportIncident(regionId, coords = null, msg = "") {
    const id = `I${nextIncidentId.current++}`;
    const region = regions.find((r) => r.id === regionId);
    if (!region) return;

    // Pick random junction for incident
    const junction = region.junctions[Math.floor(1 + Math.random() * (region.junctions.length - 1))];
    const cctv = junction.cctvs[Math.floor(Math.random() * junction.cctvs.length)];
    const { x, y } = junctionAbsolutePos(region, junction);

    const incident = {
      id,
      regionId,
      regionName: region.name,
      x,
      y,
      status: "reported",
      msg,
      junctionId: junction.id,
      cctvId: cctv.id,
      snapshot: "No image available",
    };
    setIncidents((s) => [incident, ...s]);
    pushLog(`Incident ${id} reported in ${region.name} at junction ${junction.id}.`);

    // Assign vehicle
    setTimeout(() => assignVehicleToIncident(incident), 800 + Math.random() * 1200);
  }

  function assignVehicleToIncident(incident) {
    setIncidents((incs) => incs.map((i) => (i.id === incident.id ? { ...i, status: "evaluated" } : i)));
    pushLog(`Assigning vehicle for ${incident.id} in ${incident.regionName}...`);

    setRegions((rs) => {
      const newRegions = rs.map((r) => {
        if (r.id !== incident.regionId) return r;
        const vIndex = r.vehicles.findIndex((v) => v.status === "idle");
        if (vIndex === -1) return r;
        const vehicle = r.vehicles[vIndex];
        const path = getPath(r, vehicle.atJunction, incident.junctionId);
        const newVehicles = r.vehicles.map((v, idx) =>
          idx === vIndex
            ? { ...v, status: "moving", path, progress: 0 }
            : v
        );
        pushLog(`Vehicle ${vehicle.id} assigned to ${incident.id} (from ${r.name}), moving via road.`);
        return { ...r, vehicles: newVehicles };
      });
      return newRegions;
    });

    setIncidents((incs) => incs.map((i) => (i.id === incident.id ? { ...i, status: "assigned" } : i)));
    pushLog(`CCTV ${incident.cctvId} at junction ${incident.junctionId} sent snapshot for incident ${incident.id}: ${incident.snapshot}`);
  }

  // UI handlers
  function handleRegionClick(region) {
    reportIncident(region.id, null, `UI report: Incident at ${region.name}`);
  }

  function handleSendMessage() {
    const match = incomingMsg.match(/R(\d+)/i);
    let region = regions[Math.floor(Math.random() * regions.length)];
    if (match) {
      const id = `R${match[1]}`;
      const found = regions.find((r) => r.id === id);
      if (found) region = found;
    }
    reportIncident(region.id, null, incomingMsg || `Manual report to ${region.name}`);
    setIncomingMsg("");
  }

  function resetSimulation() {
    setRegions(makeRegionsFromData());
    setIncidents([]);
    setLogs([]);
    nextIncidentId.current = 1;
    pushLog("Simulation reset.");
  }

  // Vehicle position along path
  function vehiclePos(region, vehicle) {
    if (vehicle.status !== "moving" || vehicle.path.length < 2) {
      const junc = findJunction(region, vehicle.atJunction);
      return junctionAbsolutePos(region, junc);
    }
    // interpolate along path
    const fromJunc = findJunction(region, vehicle.path[0]);
    const toJunc = findJunction(region, vehicle.path[vehicle.path.length - 1]);
    const { x: x1, y: y1 } = junctionAbsolutePos(region, fromJunc);
    const { x: x2, y: y2 } = junctionAbsolutePos(region, toJunc);
    const t = vehicle.progress;
    return { x: lerp(x1, x2, t), y: lerp(y1, y2, t) };
  }

  return (
    <div className="p-4 flex gap-4 flex-col lg:flex-row">
      <div className="bg-white shadow rounded-xl p-4 w-full lg:w-3/4">
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-lg font-semibold">Delhi City — Emergency Response Simulation</h2>
          <div className="flex gap-2 items-center">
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
                {/* Draw roads */}
                {region.roads.map(([fromId, toId], idx) => {
                  const from = findJunction(region, fromId);
                  const to = findJunction(region, toId);
                  const pos1 = junctionAbsolutePos(region, from);
                  const pos2 = junctionAbsolutePos(region, to);
                  return (
                    <line
                      key={idx}
                      x1={pos1.x}
                      y1={pos1.y}
                      x2={pos2.x}
                      y2={pos2.y}
                      stroke="#64748b"
                      strokeWidth={4}
                    />
                  );
                })}
                {/* Draw junctions */}
                {region.junctions.map((junc) => {
                  const pos = junctionAbsolutePos(region, junc);
                  return (
                    <g key={junc.id}>
                      <circle
                        cx={pos.x}
                        cy={pos.y}
                        r={junc.isStation ? 18 : 12}
                        fill={junc.isStation ? "#fbbf24" : "#e0e7ef"}
                        stroke="#64748b"
                        onClick={() => handleRegionClick(region)}
                        style={{ cursor: "pointer" }}
                      />
                      <text x={pos.x + 10} y={pos.y + 4} fontSize={12} fill="#475569">
                        {junc.id}
                      </text>
                      {/* CCTV cameras */}
                      {junc.cctvs.map((cctv, idx) => (
                        <circle
                          key={cctv.id}
                          cx={pos.x + (idx === 0 ? -10 : 10)}
                          cy={pos.y - 16}
                          r={4}
                          fill="#6366f1"
                          stroke="#312e81"
                        />
                      ))}
                    </g>
                  );
                })}
                {/* Draw vehicles */}
                {region.vehicles.map((v) => {
                  const pos = vehiclePos(region, v);
                  const color = v.status === "idle" ? "green" : "orange";
                  return (
                    <g key={v.id}>
                      <rect
                        x={pos.x - 10}
                        y={pos.y - 10}
                        width={20}
                        height={20}
                        fill={color}
                        stroke="#0b1220"
                      />
                      <text x={pos.x + 12} y={pos.y + 6} fontSize={12} fill="#021024">
                        {v.id}
                      </text>
                    </g>
                  );
                })}
                {/* Region label */}
                <text x={x + 8} y={y + 24} fontSize={16} fill="#0f172a">
                  {region.name} ({region.callSign})
                </text>
                <text x={x + 8} y={y + 44} fontSize={12} fill="#334155">
                  Incidents: {region.incidents} | Vehicles: {region.vehicles.length}
                </text>
              </g>
            );
          })}

          {/* incidents */}
          {incidents.map((inc) => (
            <g key={inc.id}>
              <circle cx={inc.x} cy={inc.y} r={16} fill="rgba(220,38,38,0.85)" stroke="#7f1d1d" />
              <text x={inc.x + 20} y={inc.y + 8} fontSize={14} fill="#7f1d1d">
                {inc.id} ({inc.status})
              </text>
              <text x={inc.x + 20} y={inc.y + 24} fontSize={12} fill="#7f1d1d">
                Junction: {inc.junctionId}, CCTV: {inc.cctvId}
              </text>
              <text x={inc.x + 20} y={inc.y + 38} fontSize={12} fill="#7f1d1d">
                Snapshot: {inc.snapshot}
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
                  const r = regions[Math.floor(Math.random() * regions.length)];
                  reportIncident(r.id, null, `Quick UI click: incident in ${r.name}`);
                }}
              >
                Quick random report
              </button>
            </div>
          </div>

          <div className="p-2 border rounded">
            <h3 className="font-semibold">State / Controls</h3>
            <div className="text-sm mt-2">
              <div>Police Stations: {regions.length}</div>
              <div>Active incidents: {incidents.filter((i) => i.status !== "closed").length}</div>
              <div>Vehicles total: {regions.reduce((s, r) => s + r.vehicles.length, 0)}</div>
            </div>

            <div className="mt-3">
              <h4 className="font-medium">Region Summary</h4>
              <div className="max-h-40 overflow-auto mt-2 text-sm">
                {regions.map((r) => (
                  <div key={r.id} className="flex items-center gap-3 py-1 border-b">
                    <div className="flex-1">
                      <div className="font-medium">{r.name} ({r.callSign})</div>
                      <div className="text-xs">Incidents: {r.incidents}, Vehicles: {r.vehicles.length}</div>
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
            <li>Incident is assigned to a police station region and nearest junction.</li>
            <li>Vehicle is dispatched from the region, moves along the road to the incident.</li>
            <li>CCTV snapshot is simulated.</li>
          </ol>
        </div>
      </div>
    </div>
  );
}