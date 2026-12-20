"use strict";
const $ = (selector) => document.querySelector(selector);
const state = {offset: 0, limit: 25, signature: null, detailRequest: 0, search: null, cursor: null, shown: [], listRequest: 0, photoUrls: new Map()};
function el(tag, text, className) { const node = document.createElement(tag); if (text != null) node.textContent = text; if (className) node.className = className; return node; }
function notice(text, error = false) { $("#notice").textContent = text; $("#notice").className = error ? "error" : ""; }
function authHeader() { const token = localStorage.getItem("skritaToken"); return token ? {Authorization: `Bearer ${token}`} : {}; }
async function api(path, options = {}, retried = false) { const response = await fetch(path, {...options, headers: {"X-Skrita-Client": "local", ...authHeader(), ...(options.headers || {})}}); if (response.status === 401 && !retried) { const token = window.prompt("This Skrita server needs its access token. Paste it once; this browser remembers it."); if (token && token.trim()) { localStorage.setItem("skritaToken", token.trim()); return api(path, options, true); } } const body = await response.json(); if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Request could not be completed"); return body; }
function safe(action) { return async (...args) => { try { return await action(...args); } catch (error) { notice(error.message, true); } }; }
function number(value, digits = 1) { return value == null || Number.isNaN(value) ? "—" : value.toLocaleString(undefined, {maximumFractionDigits: digits}); }
// units:begin (the server API stays metric; these helpers convert for display only)
const M_PER_MILE = 1609.344, M_PER_FOOT = 0.3048;
function unitSystem() { try { return localStorage.getItem("skritaUnits") === "metric" ? "metric" : "imperial"; } catch (error) { return "imperial"; } }
function finite(value) { return value != null && Number.isFinite(value); }
function distance(meters, digits = 1, system = unitSystem()) { return finite(meters) ? `${number(meters / (system === "metric" ? 1000 : M_PER_MILE), digits)} ${system === "metric" ? "km" : "mi"}` : "—"; }
function elevation(meters, digits = 1) { const metric = unitSystem() === "metric"; return finite(meters) ? `${number(metric ? meters : meters / M_PER_FOOT, digits)} ${metric ? "m" : "ft"}` : "—"; }
function elevationUnit() { return unitSystem() === "metric" ? "m" : "ft"; }
function speed(mps, digits = 1) { const metric = unitSystem() === "metric"; return finite(mps) ? `${number(mps * (metric ? 3.6 : 3600 / M_PER_MILE), digits)} ${metric ? "km/h" : "mph"}` : "—"; }
function pace(secondsPerKm, system = unitSystem()) {
  if (!finite(secondsPerKm)) return "—";
  const miles = system !== "metric", seconds = Math.round(secondsPerKm * (miles ? M_PER_MILE / 1000 : 1));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")} /${miles ? "mi" : "km"}`;
}
function paceUnit() { return unitSystem() === "metric" ? "/km" : "/mi"; }
// Named distances stay named in both systems; anything else is converted.
function targetName(meters, digits = 3) {
  if (!finite(meters)) return "—";
  if (Math.abs(meters - 21097.5) <= 1) return "Half marathon";
  if (Math.abs(meters - 42195) <= 1) return "Marathon";
  if (Math.abs(meters - 400) <= 1) return "400 m";
  const km = Math.round(meters / 1000), miles = Math.round(meters / M_PER_MILE);
  if (km >= 1 && Math.abs(meters - km * 1000) < 0.001) return `${km} km`;
  if (miles >= 1 && Math.abs(meters - miles * M_PER_MILE) <= 1) return `${miles} mi`;
  return distance(meters, digits);
}
// units:end
function duration(seconds) { if (seconds == null) return "—"; seconds = Math.round(seconds); const h = Math.floor(seconds / 3600), m = Math.floor(seconds % 3600 / 60), s = seconds % 60; return h ? `${h}h ${m}m` : `${m}m ${s}s`; }
function metric(activity, name) { return activity.analysis?.metrics?.[name]?.value ?? null; }
function table(headers, rows) { const wrap = el("div", null, "table-wrap"), table = el("table"), head = el("thead"), tr = el("tr"); headers.forEach(h => tr.append(el("th", h))); head.append(tr); table.append(head); const body = el("tbody"); rows.forEach(row => { const line = el("tr"); row.forEach(value => {const cell = el("td"); cell.append(value instanceof Node ? value : document.createTextNode(value)); line.append(cell);}); body.append(line);}); table.append(body); wrap.append(table); return wrap; }
function link(text, action) { const node = el("button", text, "link"); node.addEventListener("click", safe(action)); return node; }
function show(view) { document.querySelectorAll(".view").forEach(node => node.hidden = node.id !== view); document.querySelectorAll("nav button").forEach(node => node.classList.toggle("active", node.dataset.view === view)); }
document.querySelectorAll("nav button").forEach(node => node.addEventListener("click", () => show(node.dataset.view)));
function renderLibrary() {
  const {summary, records, routes, segments} = state.library;
  const totals = [[number(summary.activity_count, 0), "Activities"], [distance(summary.days.reduce((s,d) => s+d.distance_m,0)), "Known distance"], [duration(summary.days.reduce((s,d) => s+d.elapsed_s,0)), "Known elapsed time"], [String(segments.length), "Personal segments"]];
  $("#totals").replaceChildren(...totals.map(([value,label]) => {const card = el("div", null,"card");card.append(el("strong",value),el("span",label));return card;}));
  $("#records").replaceChildren(records.length ? table(["Sport", "Effort", "Best"], records.map(r => [r.sport, r.kind === "distance" ? targetName(r.target) : `${duration(r.target)} power`, r.kind === "distance" ? duration(r.value) : `${number(r.value)} W`])) : el("p", "Import a timed activity to start your record history.", "empty"));
  $("#routes").replaceChildren(routes.length ? table(["Route", "Distance", "Activities"], routes.map(r=>[r.name, distance(r.distance_m), String(r.activity_count)])) : el("p", "Repeated GPS routes will appear here.", "empty"));
  $("#segment-list").replaceChildren(segments.length ? table(["Segment", "Sport", "Distance"], segments.map(s=>[link(s.name,()=>openSegment(s)),s.sport,distance(s.distance_m)])) : el("p", "Open an activity to define your first segment.", "empty"));
}
// Garmin edits and deletions found after import. Nothing changes until the owner chooses.
function sportLabel(value) { return value ? String(value).replace(/_/g, " ") : "unknown sport"; }
function changeText(change) {
  const a = change.activity, d = change.detail, day = a.start ? new Date(a.start).toLocaleDateString(undefined, {month: "short", day: "numeric"}) : "an unknown date", what = `${sportLabel(a.sport).replace(/^./, c => c.toUpperCase())} on ${day}`;
  if (change.kind === "deleted") return `${what}: no longer in Garmin Connect.`;
  if (change.kind === "sport") return `${what}: Garmin now lists it as ${sportLabel(d.garmin_type)}.`;
  const parts = [], b = d.before || {}, n = d.after || {};
  if (b.start_ms != null && n.start_ms != null && Math.abs(b.start_ms - n.start_ms) > 1000) parts.push(`start ${new Date(b.start_ms).toLocaleTimeString([], {hour: "numeric", minute: "2-digit"})} to ${new Date(n.start_ms).toLocaleTimeString([], {hour: "numeric", minute: "2-digit"})}`);
  if (b.distance_m != null && n.distance_m != null && Math.abs(b.distance_m - n.distance_m) > Math.max(10, 0.005 * b.distance_m)) parts.push(`distance ${distance(b.distance_m)} to ${distance(n.distance_m)}`);
  if (b.duration_s != null && n.duration_s != null && Math.abs(b.duration_s - n.duration_s) > Math.max(5, 0.005 * b.duration_s)) parts.push(`time ${duration(b.duration_s)} to ${duration(n.duration_s)}`);
  return `${what}: edited in Garmin (${parts.join(", ") || "details changed"}).`;
}
function changeButtons(change) {
  const act = (action, done) => async () => { await api(`/api/garmin/changes/${encodeURIComponent(change.external_id)}/${change.kind}`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({action})}); notice(done); await refresh(); };
  if (change.kind === "deleted") return [link("Remove from Skrita", act("accept", "Removed from Skrita. The original file is kept.")), link("Keep as is", act("ignore", "Kept as is."))];
  if (change.kind === "sport") return [...(change.detail.suggested_sport ? [link("Use Garmin's", act("accept", `Sport changed to ${sportLabel(change.detail.suggested_sport)}.`))] : []), link("Keep as is", act("ignore", "Kept as is."))];
  return [link("Got it", act("accept", "Noted. Your activity was not changed.")), link("Keep as is", act("ignore", "Kept as is."))];
}
async function renderGarminChanges(open) {
  const box = $("#garmin-changes"), changes = open ? await api("/api/garmin/changes").catch(() => []) : [];
  box.hidden = !changes.length;
  box.replaceChildren(...(changes.length ? [el("h4", "Differences found in Garmin Connect"), el("p", "Skrita has not changed anything. Choose what to do with each one.", "muted"), ...changes.map(change => { const row = el("p"); row.append(el("span", changeText(change) + " "), ...changeButtons(change).flatMap(b => [b, document.createTextNode(" ")])); return row; })] : []));
}
async function refresh() {
  const [status, summary, records, routes, segments, jobs] = await Promise.all([api("/api/status"), api(`/api/summary?timezone=${encodeURIComponent(Intl.DateTimeFormat().resolvedOptions().timeZone)}`), api("/api/records"), api("/api/routes"), api("/api/segments"), api("/api/jobs")]);
  const outstanding = (status.jobs.queued || 0) + (status.jobs.running || 0);
  $("#connection").textContent = outstanding ? `${outstanding} jobs pending` : `${status.activities} activities in your library`;
  state.signature = JSON.stringify(status.jobs);
  const g = status.garmin || {}; $("#garmin-sync").hidden = g.state === "not_connected"; const when = (v) => v ? new Date(v).toLocaleString() : "never";
  $("#garmin-status").textContent = g.state === "not_connected" ? "Not connected." : `${g.state === "error" ? "Needs attention: " + g.last_error + ". " : "Connected. "}Last successful check: ${when(g.last_success)}. Newest activity: ${when(g.newest_activity_start)}.`;
  await renderGarminChanges(g.open_changes > 0);
  state.library = {summary, records, routes, segments}; renderLibrary();
  $("#jobs").replaceChildren(jobs.length ? table(["Job", "Status", "Details"], jobs.slice(0,20).map(j=>[j.kind,j.status,j.status==="failed" ? link(j.error || "Retry",async()=>{await api(`/api/jobs/${j.id}/retry`,{method:"POST"});notice("Retry queued.");await refresh();}) : `${j.attempts} attempt(s)`])) : el("p", "No imports yet.", "empty"));
  await loadActivities();
}
function activityTitle(a) { return !a.name_overridden && a.automatic_title ? a.automatic_title : a.name; }
function activitySport(a) { return (a.display_sport || a.sport).replaceAll("_"," "); }
function activityRows(activities) { return activities.map(a=>[link(activityTitle(a),()=>openActivity(a.id)),activitySport(a),a.start ? new Date(a.start).toLocaleDateString() : "Unknown", distance(metric(a,"distance_m")),duration(metric(a,"elapsed_s")),a.analysis ? String(a.pr_count ?? "—") : "pending"]); }
function renderActivities(activities) { state.listed = activities; $("#activity-list").replaceChildren(activities.length ? table(["Activity", "Sport", "Date", "Distance", "Elapsed", "PRs (current)"], activityRows(activities)) : el("p", $("#keyword").value.trim() ? "No activities match this search." : "No activities in this view. Import FIT, GPX, or TCX files to begin.", "empty")); }
function sportOptions(sports) { const select=$("#sport"), current=select.value, names=[...new Set([...sports.map(s=>s.sport), ...(current ? [current] : [])])]; select.replaceChildren(el("option","All sports"),...names.map(name=>{const count=sports.find(s=>s.sport===name)?.count; const option=el("option",count==null ? name : `${name} (${count})`); option.value=name; return option;})); select.firstChild.value=""; select.value=current; }
// Servers with activity_search use keyset pages ("Load more"); older servers keep offset pages.
async function loadActivities(append = false) {
  if (state.search == null) { const features = (await api("/api/capabilities").catch(() => ({features: []}))).features || []; state.search = features.includes("activity_search"); $("#power-tab").hidden = !features.includes("power_analysis"); $("#pace-tab").hidden = !features.includes("pace_analysis"); }
  const request = ++state.listRequest, sport = $("#sport").value, q = $("#keyword").value.trim();
  if (!state.search) { const activities = await api(`/api/activities?limit=${state.limit}&offset=${state.offset}&sport=${encodeURIComponent(sport)}`); if (request !== state.listRequest) return; renderActivities(q ? activities.filter(a => q.toLowerCase().split(/\s+/).every(t => a.name.toLowerCase().includes(t))) : activities); $("#previous").disabled = state.offset === 0; $("#next").disabled = activities.length < state.limit; $("#page-label").textContent = `Page ${state.offset/state.limit+1}${q ? " (keyword filters this page only)" : ""}`; return; }
  const params = new URLSearchParams({limit: String(state.limit)}); if (q) params.set("q", q); if (sport) params.set("sport", sport); if (append && state.cursor) params.set("cursor", state.cursor);
  const page = await api(`/api/activities/search?${params}`); if (request !== state.listRequest) return;
  const seen = new Set(append ? state.shown.map(a => a.id) : []); state.shown = [...(append ? state.shown : []), ...page.items.filter(a => !seen.has(a.id))]; state.cursor = page.next_cursor;
  sportOptions(page.sports || []); renderActivities(state.shown);
  for (const id of ["previous", "next", "page-label"]) $(`#${id}`).hidden = true;
  $("#more").hidden = !page.next_cursor; $("#activity-count").textContent = `Showing ${state.shown.length} of ${page.total} matching activities`;
}
// track:begin (same rules as the iPhone's TrackSections: chart blocks also change with any sensor, so they are not GPS gaps)
function trackGapLimit(points) { const times = points.map(p => p.elapsed_s).filter(Number.isFinite), steps = times.slice(1).map((t, i) => t - times[i]).sort((a, b) => a - b); return Math.max(30, 4 * (steps[Math.floor(steps.length / 2)] || 0)); }
function trackGap(a, b, limit) { if (!a) return false; if (!Number.isFinite(a.elapsed_s) || !Number.isFinite(b.elapsed_s)) return a.block !== b.block; const y = (b.latitude - a.latitude) * 111195, x = (b.longitude - a.longitude) * 111195 * Math.cos((a.latitude + b.latitude) / 2 * Math.PI / 180); return b.elapsed_s - a.elapsed_s > limit && Math.hypot(x, y) > 50; }
// track:end
function trackOutline(samples, sampled = false) { const svg = document.createElementNS("http://www.w3.org/2000/svg","svg"); svg.setAttribute("viewBox","0 0 800 300");svg.setAttribute("role","img");svg.setAttribute("aria-label","Track outline without map tiles");svg.classList.add("track");const points = samples.filter(p=>p.latitude!=null&&p.longitude!=null);if(points.length<2){svg.highlight=()=>{};return svg;}const minLat=Math.min(...points.map(p=>p.latitude)),maxLat=Math.max(...points.map(p=>p.latitude)),minLon=Math.min(...points.map(p=>p.longitude)),maxLon=Math.max(...points.map(p=>p.longitude));const cos=Math.cos((minLat+maxLat)/2*Math.PI/180),width=(maxLon-minLon)*cos,height=maxLat-minLat,scale=Math.min(740/Math.max(width,1e-8),240/Math.max(height,1e-8));let pathData="",previous=null;const gapLimit=sampled?trackGapLimit(samples):0;for(const p of samples){if(p.latitude==null||p.longitude==null){previous=null;continue;}const x=400+((p.longitude-minLon)*cos-width/2)*scale,y=150-((p.latitude-minLat)-height/2)*scale;const gap=sampled?trackGap(previous,p,gapLimit):previous&&(p.part!==previous.part||(p.time&&previous.time&&(new Date(p.time)-new Date(previous.time)>30000)));pathData+=`${!previous||gap?"M":"L"}${x.toFixed(2)},${y.toFixed(2)} `;previous=p;}const path=document.createElementNS(svg.namespaceURI,"path");path.setAttribute("d",pathData);svg.append(path);const marker=document.createElementNS(svg.namespaceURI,"circle");marker.setAttribute("r","6");marker.classList.add("track-marker");marker.setAttribute("visibility","hidden");svg.append(marker);svg.highlight=(p)=>{if(!Number.isFinite(p.latitude)||!Number.isFinite(p.longitude)){marker.setAttribute("visibility","hidden");return;}marker.setAttribute("visibility","visible");marker.setAttribute("cx",400+((p.longitude-minLon)*cos-width/2)*scale);marker.setAttribute("cy",150-((p.latitude-minLat)-height/2)*scale);};return svg; }
async function download(path, fallbackName) { const response = await fetch(path, {headers: {"X-Skrita-Client": "local", ...authHeader()}}); if (response.status === 401) throw new Error("Access token required. Reload and enter the token."); if (!response.ok) { let detail = "Export failed"; try { const body = await response.json(); if (typeof body.detail === "string") detail = body.detail; } catch (error) { /* non-JSON error body */ } throw new Error(detail); } const disposition = response.headers.get("Content-Disposition") || "", match = /filename="([^"]+)"/.exec(disposition), blob = await response.blob(), url = URL.createObjectURL(blob), a = document.createElement("a"); a.href = url; a.download = match ? match[1] : fallbackName; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 10000); }
function exportMenu(id, name) { const select = el("select"); select.setAttribute("aria-label", "Export track format"); for (const [value, label] of [["", "Export…"], ["gpx", "GPX (default)"], ["tcx", "TCX"], ["original", "Original file"], ["kml", "KML"], ["geojson", "GeoJSON"], ["csv", "CSV of samples"]]) { const option = el("option", label); option.value = value; select.append(option); } select.addEventListener("change", safe(async () => { const format = select.value; select.value = ""; if (!format) return; await download(`/api/activities/${encodeURIComponent(id)}/export/${format}`, `${id}.${format}`); notice(`${name} exported as ${format.toUpperCase()}.`); })); return select; }
function quantity(value, unit, scale = 1) { return finite(value) ? `${number(value * scale)} ${unit}` : "—"; }
function detailSection(title) { const section = el("section", null, "detail-section"); section.append(el("h3", title)); return section; }
function detailStats(activity) {
  const foot = ["running", "trail_running", "walking", "hiking", "indoor_running"].includes(activity.sport);
  const specs = [["Distance", distance(metric(activity,"distance_m"))], ["Moving time",duration(metric(activity,"moving_time_s"))], ["Elevation gain (filtered)",elevation(metric(activity,"elevation_gain_m"))], ["Device elevation gain",elevation(metric(activity,"device_ascent_m"))], ["Elevation loss (filtered)",elevation(metric(activity,"elevation_loss_m"))], ["Device elevation loss",elevation(metric(activity,"device_descent_m"))], [foot ? "Moving pace" : "Moving speed",foot ? pace(metric(activity,"average_moving_pace_s_per_km")) : speed(metric(activity,"average_moving_speed_mps"))], ...(foot ? [["Minetti GAP",pace(metric(activity,"average_gap_pace_s_per_km"))]] : []), ["Calories",quantity(activity.source_summary?.calories_kcal,"kcal")], ["Elapsed",duration(metric(activity,"elapsed_s"))], ["Timer",duration(metric(activity,"timer_s"))], ["Heart rate",quantity(metric(activity,"average_heart_rate_bpm"),"bpm")], ["Cadence",quantity(metric(activity,"average_cadence_rpm"),"rpm")], ["Power",quantity(metric(activity,"average_power_w"),"W")]];
  const grid = el("div",null,"detail-metrics");
  specs.forEach(([label,value]) => { const item=el("div"); item.append(el("strong",value),el("span",label)); grid.append(item); });
  const section=detailSection("Activity"); section.append(grid);
  for (const [key,label] of [["moving_time_s","Moving time"],["elevation_gain_m","Elevation"],["average_gap_pace_s_per_km","GAP"]]) { if (key==="average_gap_pace_s_per_km" && !foot) continue; const coverage=activity.analysis?.metrics?.[key]?.coverage; if (coverage != null && coverage < .99) section.append(el("p",`${label}: ${Math.round(coverage*100)}% data coverage.`,"muted")); }
  if (foot) section.append(el("p","Minetti GAP is an independent running-cost estimate; terrain and technical difficulty are not modeled.","muted"));
  return section;
}
function splitSection(splits) {
  const section=detailSection("Splits"), select=el("select"), content=el("div"); select.setAttribute("aria-label","Split distance");
  for (const [value,label] of [["km","Kilometers"],["mile","Miles"]]) { const option=el("option",label); option.value=value; select.append(option); }
  select.value=unitSystem()==="metric" ? "km" : "mile";
  function render() { const rows=splits[select.value] || [], system=select.value==="mile" ? "imperial" : "metric"; content.replaceChildren(rows.length ? table(["Split","Distance","Moving pace","Minetti GAP","Elevation change","Heart rate"],rows.map(s=>[`${s.ordinal}${s.partial ? "*" : ""}`,distance(s.distance_m,1,system),pace(s.moving_pace_s_per_km,system),pace(s.gap_pace_s_per_km,system),elevation(s.elevation_change_m),quantity(s.average_heart_rate_bpm,"bpm")])) : el("p","No splits available.","empty")); }
  select.addEventListener("change",render); render(); section.append(select,content,el("p","Splits restart after recording gaps or timer pauses. * marks a partial split.","muted")); return section;
}
function lapSection(laps, lapStats, supportsLapStats) {
  const section=detailSection("Device laps");
  section.append(el("p","Original device totals", "muted"),table(["Lap","Distance","Timer","Elapsed"],laps.map((lap,i)=>[String(i+1),distance(lap.distance_m),duration(lap.timer_s),duration(lap.elapsed_s)])));
  if (lapStats) {
    const value=(lap,key,format)=>{ const m=lap.metrics?.[key]; return `${format(m?.value)}${m?.coverage != null ? ` (${Math.round(m.coverage*100)}% coverage)` : ""}`; };
    if (lapStats.laps?.length) section.append(el("h4","Calculated lap statistics"),table(["Lap","Distance","Moving time","Moving pace","Minetti GAP","Heart rate","Cadence","Power"],lapStats.laps.map(lap=>[String(lap.ordinal),value(lap,"distance_m",v=>distance(v)),value(lap,"moving_time_s",duration),value(lap,"average_moving_pace_s_per_km",pace),value(lap,"average_gap_pace_s_per_km",pace),value(lap,"average_heart_rate_bpm",v=>quantity(v,"bpm")),value(lap,"average_cadence_rpm",v=>quantity(v,"rpm")),value(lap,"average_power_w",v=>quantity(v,"W"))])));
    for (const warning of lapStats.warnings || []) section.append(el("p",warning.replaceAll("_"," "),"muted"));
    for (const lap of lapStats.laps || []) for (const warning of lap.warnings || []) section.append(el("p",`Lap ${lap.ordinal}: ${warning.replaceAll("_"," ")}`,"muted"));
    section.append(el("p","Calculated values use recorded samples and can differ from device totals. Minetti GAP is an independent estimate.","muted"));
  } else if (supportsLapStats) section.append(el("p","Calculated lap statistics are unavailable.","muted"));
  return section;
}
function trainingSection(training) {
  const section=detailSection("Heart-rate zones"), result=training?.result;
  if (!result) { section.append(el("p","Training calculation pending or unavailable.","muted")); return section; }
  section.append(el("p",`Heart-rate load: ${number(result.load)}${result.coverage == null ? "" : ` · ${Math.round(result.coverage*100)}% coverage`}`));
  if (result.coverage > 0 && Array.isArray(result.zone_seconds)) section.append(table(["Zone","Time"],[["Below zone 1",duration(result.below_zone_seconds)],...result.zone_seconds.map((s,i)=>[`Zone ${i+1}`,duration(s)])]));
  else section.append(el("p","No usable heart-rate zones. Configure a dated heart-rate profile and check the recording.","muted"));
  (result.warnings || []).forEach(w => section.append(el("p",w.replaceAll("_"," "),"muted"))); return section;
}
function chartSection(charts, track) {
  const allPoints=charts?.points || [], points=allPoints.filter(p => Number.isFinite(p.distance_m)); if (!points.length) return null;
  const section=detailSection("Charts"), controls=el("div",null,"chart-controls"), container=el("div",null,"charts"), readout=el("p","Select a distance to inspect the charts and track.","muted"), slider=el("input");
  const min=Math.min(...points.map(p=>p.distance_m)), max=Math.max(...points.map(p=>p.distance_m));
  slider.type="range"; slider.min=String(min); slider.max=String(max); slider.step="any"; slider.value=String(state.chartAt>=min && state.chartAt<=max ? state.chartAt : min); slider.setAttribute("aria-label","Selected distance");
  const kinds=[["altitude_m","Elevation",elevationUnit()],["pace_s_per_km","Pace",paceUnit()],["gap_pace_s_per_km","Minetti GAP",paceUnit()],["heart_rate_bpm","Heart rate","bpm"],["cadence_rpm","Cadence","rpm"],["power_w","Power","W"]];
  const markers=[];
  for (const [key,label,unit] of kinds) {
    const values=points.map(p=>p[key]).filter(Number.isFinite); if (!values.length) continue;
    const wrapper=el("div",null,"chart"), heading=el("strong",`${label} (${unit})`), svg=document.createElementNS("http://www.w3.org/2000/svg","svg"); svg.setAttribute("viewBox","0 0 800 120"); svg.setAttribute("role","img"); svg.setAttribute("aria-label",`${label} by distance`);
    const low=Math.min(...values), high=Math.max(...values), span=high-low || 1; let path="", previous=null;
    for (const p of allPoints) { if (!Number.isFinite(p.distance_m) || !Number.isFinite(p[key])) { previous=null; continue; } const x=max===min ? 0 : (p.distance_m-min)/(max-min)*800, y=110-(p[key]-low)/span*100; path+=`${previous && previous.block===p.block ? "L" : "M"}${x.toFixed(2)},${y.toFixed(2)} `; previous=p; }
    const line=document.createElementNS(svg.namespaceURI,"path"); line.setAttribute("d",path); svg.append(line);
    const marker=document.createElementNS(svg.namespaceURI,"line"); marker.setAttribute("y1","0"); marker.setAttribute("y2","120"); marker.classList.add("chart-marker"); svg.append(marker); markers.push(marker);
    svg.addEventListener("click",event=>{ const rect=svg.getBoundingClientRect(); slider.value=String(min+Math.max(0,Math.min(1,(event.clientX-rect.left)/rect.width))*(max-min)); update(); });
    wrapper.append(heading,svg); container.append(wrapper);
    const labelNode=el("label"), checkbox=el("input"); checkbox.type="checkbox"; checkbox.checked=["altitude_m","pace_s_per_km","heart_rate_bpm"].includes(key); wrapper.hidden=!checkbox.checked; checkbox.addEventListener("change",()=>{wrapper.hidden=!checkbox.checked;}); labelNode.append(checkbox,document.createTextNode(label)); controls.append(labelNode);
  }
  function update() {
    const selected=points.reduce((best,p)=>Math.abs(p.distance_m-Number(slider.value)) < Math.abs(best.distance_m-Number(slider.value)) ? p : best,points[0]);
    const x=max===min ? 0 : (selected.distance_m-min)/(max-min)*800; markers.forEach(m=>{m.setAttribute("x1",x);m.setAttribute("x2",x);});
    state.chartAt=Number(slider.value); const reading=(key)=>key==="altitude_m" ? elevation(selected[key]) : key.includes("pace") ? pace(selected[key]) : `${number(selected[key])} ${kinds.find(k=>k[0]===key)[2]}`;
    readout.textContent=`${distance(selected.distance_m,2)} · ${kinds.filter(([key])=>Number.isFinite(selected[key])).map(([key,label])=>`${label}: ${reading(key)}`).join(" · ")}`;
    track.highlight(selected);
  }
  slider.addEventListener("input",update); update(); section.append(controls,slider,readout,container,el("p","Select a distance on a chart or use the slider. Charts use up to 2,000 aligned samples; lines break at missing data and recording gaps.","muted")); return section;
}
function contextSection(context) {
  const section=detailSection("Routes and efforts");
  section.append(el("p","Ranks compare current eligible library efforts; route and segment matching remains provisional.","muted"));
  if (context.route) { const route=context.route; section.append(el("p",`${route.name} · ${route.activity_count} activities${route.truncated ? " (showing up to 10)" : ""}`)); for (const a of route.activities || []) section.append(link(a.name,()=>openActivity(a.id)),document.createTextNode(" ")); }
  const status=e=>e.excluded ? "Excluded" : !e.eligible ? "Needs review" : e.rank != null ? `#${e.rank} of ${e.ranked_count}` : "Eligible";
  if (context.segment_efforts?.length) { section.append(el("h4",`Segment efforts (${context.segment_effort_total})`),table(["Segment","Elapsed","Distance","Timing bound","Status"],context.segment_efforts.map(e=>[e.segment_name,duration(e.elapsed_s),distance(e.distance_m),`± ${number(e.uncertainty_s)} s`,status(e)]))); }
  if (context.best_efforts?.length) { section.append(el("h4",`Best efforts (${context.best_effort_total})`),table(["Effort","Result","Status"],context.best_efforts.map(e=>[e.kind==="distance" ? targetName(e.target) : `${duration(e.target)} power`,e.kind==="distance" ? duration(e.value) : quantity(e.value,"W"),status(e)]))); }
  if (!context.route && !context.segment_efforts?.length && !context.best_efforts?.length) section.append(el("p","No matched routes or efforts yet.","muted"));
  return section;
}
function segmentForm(activity) {
  const section=detailSection("Define a segment"), form=el("form"), values={};
  for (const [key,label,type,value] of [["name","Name","text",""],["start_index","Start sample","number","0"],["end_index","Finish sample","number",String(Math.min(100,activity.sample_count-1))]]) { const l=el("label",label), input=el("input"); input.type=type; input.value=value; input.required=true; input.name=key; if (type==="number") {input.min="0";input.max=String(activity.sample_count-1);} l.append(input);form.append(l);values[key]=input; }
  const save=el("button","Save segment","primary");save.type="submit";form.append(save);
  form.addEventListener("submit",safe(async event=>{event.preventDefault();await api("/api/segments",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({activity_id:activity.id,name:values.name.value,start_index:Number(values.start_index.value),end_index:Number(values.end_index.value)})});notice("Segment saved. Matching the activity history is queued.");await refresh();}));
  section.append(el("p","Use original zero-based sample indices from the recording.","muted"),form); return section;
}
function renderDetail() {
  const detail=$("#activity-detail");
    const {id,activity,stream,charts,training,context,lapStats,power,features}=state.detail, track=trackOutline(charts ? charts.points : stream.samples, Boolean(charts)), exports=el("p"); exports.append(exportMenu(id,activity.name));
    const trackLabel=charts ? `Track outline · ${charts.points.length.toLocaleString()} sampled points across the activity. No map tiles requested.` : `Track outline · showing the first ${stream.samples.length.toLocaleString()} of ${stream.total.toLocaleString()} original samples. No map tiles requested.`;
    detail.replaceChildren(el("h2",activityTitle(activity)),el("p",`${activitySport(activity)} · ${activity.start ? new Date(activity.start).toLocaleString() : "Unknown date"}`,"muted"),exports,track,el("p",trackLabel,"muted"),detailStats(activity));
    if (activity.analysis?.splits) detail.append(splitSection(activity.analysis.splits));
    if (charts) { const chart=chartSection(charts,track); if (chart) detail.append(chart); }
    if (activity.laps?.length) detail.append(lapSection(activity.laps,lapStats,features.includes("activity_lap_stats")));
    if (features.includes("hr_zone_load")) detail.append(trainingSection(training));
    if (features.includes("pace_analysis")) { const section=paceSection(state.detail.pace); if (section) detail.append(section); }
    if (features.includes("power_analysis")) { const section=powerSection(power); if (section) detail.append(section); }
    if (context) detail.append(contextSection(context)); else if (features.includes("activity_context")) { const section=detailSection("Routes and efforts");section.append(el("p","Context is temporarily unavailable.","muted"));detail.append(section); }
    if (activity.analysis?.warnings?.length) detail.append(el("p",`Quality notes: ${activity.analysis.warnings.join(", ")}`,"muted"));
    if (state.detail.photos) detail.append(state.detail.photos);
    detail.append(state.detail.form);
}
async function openActivity(id) {
  const request=++state.detailRequest, encoded=encodeURIComponent(id), detail=$("#activity-detail"); state.detail=null; revokePhotoUrls(); show("activities"); detail.hidden=false; detail.replaceChildren(el("p","Loading activity…","muted"));
  const optional=async (feature,path,features)=>features.includes(feature) ? api(path).catch(()=>null) : null;
  try {
    const [activity,stream,caps]=await Promise.all([api(`/api/activities/${encoded}`),api(`/api/activities/${encoded}/stream?limit=10000`),api("/api/capabilities").catch(()=>({features:[]}))]);
    if (request!==state.detailRequest) return;
    const features=caps.features || [], [charts,training,context,lapStats,power,pace]=await Promise.all([optional("activity_charts",`/api/activities/${encoded}/charts?axis=distance&max_points=2000`,features),optional("hr_zone_load",`/api/activities/${encoded}/training`,features),optional("activity_context",`/api/activities/${encoded}/context?limit=50`,features),optional("activity_lap_stats",`/api/activities/${encoded}/lap-stats`,features),optional("power_analysis",`/api/activities/${encoded}/power`,features),optional("pace_analysis",`/api/activities/${encoded}/pace`,features)]);
    if (request!==state.detailRequest) return;
    state.detail={id,activity,stream,charts,training,context,lapStats,power,pace,features,photos:features.includes("activity_photos") ? photoSection(id,request) : null,form:segmentForm(activity)}; state.chartAt=null;
    renderDetail(); detail.scrollIntoView({behavior:"smooth",block:"start"});
  } catch(error) { if (request===state.detailRequest) { detail.replaceChildren(el("p","Activity could not be loaded.","error")); throw error; } }
}
async function openSegment(segment) { const efforts=await api(`/api/segments/${segment.id}/efforts`);const detail=$("#segment-detail");detail.hidden=false;detail.replaceChildren(el("h2",segment.name),el("p",`Definition version ${segment.current_version}. Times include stops. Timing bounds reflect recording intervals.`,"muted"),efforts.length?table(["Activity","Elapsed","Timing bound","Record status"],efforts.map(e=>[link(e.activity_name,()=>openActivity(e.activity_id)),duration(e.elapsed_s),`± ${number(e.uncertainty_s)} s`,e.excluded?"Excluded":e.eligible?"Eligible":"Needs review"])):el("p","No matched efforts yet. Processing may still be queued.","empty")); }
$("#refresh").addEventListener("click",safe(refresh));$("#garmin-sync").addEventListener("click",safe(async()=>{await api("/api/garmin/sync",{method:"POST"});notice("Checking Garmin for new activities. New ones appear here within a minute or two.");}));$("#sport").addEventListener("change",safe(async()=>{state.offset=0;await loadActivities();}));let keywordTimer;$("#keyword").addEventListener("input",()=>{clearTimeout(keywordTimer);keywordTimer=setTimeout(safe(async()=>{state.offset=0;await loadActivities();}),300);});$("#activity-filter").addEventListener("submit",event=>event.preventDefault());$("#more").addEventListener("click",safe(async()=>{await loadActivities(true);}));$("#previous").addEventListener("click",safe(async()=>{state.offset=Math.max(0,state.offset-state.limit);await loadActivities();}));$("#next").addEventListener("click",safe(async()=>{state.offset+=state.limit;await loadActivities();}));
$("#files").addEventListener("change",safe(async event=>{const files=[...event.target.files];for(const file of files){notice(`Importing ${file.name}…`);await api(`/api/imports?filename=${encodeURIComponent(file.name)}`,{method:"POST",headers:{"Content-Type":"application/octet-stream"},body:file});}event.target.value="";notice(`${files.length} file(s) archived and queued for processing.`);await refresh();}));
$("#rebuild").addEventListener("click",safe(async()=>{const result=await api("/api/rebuild",{method:"POST"});notice(`${result.queued} activities queued for recalculation.`);await refresh();}));
safe(refresh)();setInterval(safe(async()=>{const status=await api("/api/status");if(JSON.stringify(status.jobs)!==state.signature)await refresh();}),5000);

// Pace analysis (docs/ALGORITHMS.md § Pace zones and race predictions). The server owns every calculation.
const PACE_WARNINGS = {missing_threshold_pace: "No threshold pace yet: no steady run of about 15 minutes or more in the 90 days before this one.", no_elevation_data: "This run has no altitude, so hills are not adjusted for.", partial_pace_coverage: "Part of this run has no usable pace.", implausible_pace: "This recording contains impossible speeds and is left out of predictions.", invalid_time: "This recording's timestamps are out of order, so pace zones are not calculated.", no_distance_data: "This run has no usable distance."};
function raceClock(s) { s=Math.round(s); const h=Math.floor(s/3600), m=Math.floor(s%3600/60), rest=String(s%60).padStart(2,"0"); return h ? `${h}:${String(m).padStart(2,"0")}:${rest}` : `${m}:${rest}`; }
function paceRange(z) { return z.slowest_s_per_km==null ? `Slower than ${pace(z.fastest_s_per_km)}` : z.fastest_s_per_km==null ? `Faster than ${pace(z.slowest_s_per_km)}` : `${pace(z.slowest_s_per_km)} to ${pace(z.fastest_s_per_km)}`; }
function thresholdText(t) { return t.method==="estimated" ? `Threshold pace ${pace(t.threshold_s_per_km)}, estimated from ${targetName(t.source.distance_m)} on ${t.source.date}.` : `Threshold pace ${pace(t.threshold_s_per_km)}, set from ${t.effective_from}.`; }
function paceSection(result) {
  if (!result || result.state==="not_applicable") return null;
  const section=detailSection("Pace zones"), r=result.result;
  if (!r) { section.append(el("p",result.state==="failed" ? "Pace analysis failed for this run." : "Pace analysis is pending.","muted")); return section; }
  const total=r.zones.reduce((sum,z)=>sum+z.seconds,0)+r.steep_s, share=s=>`${number(s/total*100,0)}%`;
  if (r.zones.length && total) section.append(table(["Zone","Pace, adjusted for hills","Time","Share"],[...r.zones.map(z=>[`Zone ${z.zone}`,paceRange(z),duration(z.seconds),share(z.seconds)]),...(r.steep_s ? [["Steep climbing","Steeper than about 8%",duration(r.steep_s),share(r.steep_s)]] : [])]));
  if (r.threshold) section.append(el("p",thresholdText(r.threshold),"muted"));
  for (const warning of r.warnings) section.append(el("p",PACE_WARNINGS[warning] || warning.replaceAll("_"," "),"muted"));
  return section;
}
async function loadPace() {
  const data=await api(`/api/pace/predictions?${new URLSearchParams({tz:Intl.DateTimeFormat().resolvedOptions().timeZone})}`), panel=$("#pace-predictions");
  panel.replaceChildren(el("h3","Race predictions"),el("p",`Flat-road times supported by your last ${data.days} days (${data.activity_count} runs). Training runs are rarely all-out, so you may be faster over short distances. A marathon also needs long-run endurance, which this does not measure.`,"muted"),table(["Race","Time","Pace","Based on"],data.predictions.map(p=>[targetName(p.distance_m),p.seconds==null ? "Not enough runs" : raceClock(p.seconds),pace(p.pace_s_per_km),p.source ? link(`${targetName(p.source.distance_m)} in ${raceClock(p.source.seconds)}, ${p.source.date}`,()=>openActivity(p.source.activity_id)) : "—"])));
  if (data.excluded_activity_count) panel.append(el("p",`${data.excluded_activity_count} runs are left out because they were excluded or contain impossible speeds.`,"muted"));
  if (data.pending_activity_count) panel.append(el("p",`${data.pending_activity_count} runs still need processing.`,"muted"));
  $("#pace-zones").replaceChildren(...(data.zones.length ? [table(["Zone","Pace, adjusted for hills"],data.zones.map(z=>[`Zone ${z.zone}`,paceRange(z)])),el("p",thresholdText(data.threshold),"muted")] : [el("p","No threshold pace yet.","muted")]));
  $("#pace-form-unit").textContent=unitSystem()==="metric" ? "km" : "mile";
}
$("#pace-tab").addEventListener("click",safe(loadPace));
$("#pace-form").addEventListener("submit",safe(async event=>{
  event.preventDefault(); const form=event.target, [minutes,seconds]=form.elements.pace.value.split(":").map(Number), from=form.elements.from.value, current=await api("/api/pace/settings");
  const entry={effective_from:from,threshold_s_per_km:(minutes*60+seconds)*(unitSystem()==="metric" ? 1 : 1000/M_PER_MILE)};
  await api("/api/pace/settings",{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({expected_revision:current.revision,plan:{...current.plan,thresholds:[...current.plan.thresholds.filter(t=>t.effective_from!==from),entry]}})});
  form.reset(); notice("Threshold pace saved."); await loadPace();
}));
// Power analysis (docs/ALGORITHMS.md § Power analysis). The server owns every calculation.
const POWER_WARNINGS = {missing_ftp_profile: "Add an FTP in the Power tab to see intensity, load and zones.", no_power_zones_for_sport: "Power zones are available for cycling and running only.", partial_power_coverage: "Part of this recording has no usable power. Missing power is not counted as zero.", insufficient_power_coverage: "Too little usable power to calculate load.", unlocated_timer_pauses: "Pauses could not be located, so load is not calculated.", short_weighted_power: "Weighted power is less meaningful under 20 minutes.", implausible_power: "An implausibly high reading was found. This recording is left out of the library power curve."};
function shortDuration(s) { return s < 60 ? `${s} s` : s < 3600 ? `${number(s/60)} min` : `${number(s/3600)} h`; }
function powerCurveChart(points, describe) {
  const wrapper=el("div",null,"power-chart"), ns="http://www.w3.org/2000/svg", svg=document.createElementNS(ns,"svg"), readout=el("p","Point at the curve to read a duration.","muted");
  const node=(tag,attributes,text)=>{ const n=document.createElementNS(ns,tag); for (const [k,v] of Object.entries(attributes)) n.setAttribute(k,v); if (text!=null) n.textContent=text; svg.append(n); return n; };
  svg.setAttribute("viewBox","0 0 800 300"); svg.setAttribute("role","img"); svg.setAttribute("aria-label","Best average power by duration; the same values are in the table below");
  const first=points[0].duration_s, last=points.at(-1).duration_s, top=Math.max(...points.map(p=>p.power_w),1), step=[10,20,25,50,100,200,250,500,1000,2500,5000].find(v=>top/v<=5) || 10000, high=Math.ceil(top/step)*step;
  const x=d=>last===first ? 420 : 55+Math.log(d/first)/Math.log(last/first)*725, y=w=>262-w/high*240;
  for (let w=0; w<=high; w+=step) { node("line",{x1:55,x2:780,y1:y(w),y2:y(w),class:"grid"}); node("text",{x:47,y:y(w)+4,"text-anchor":"end"},w ? `${w} W` : "0"); }
  for (const d of [1,5,30,60,300,1200,3600,10800,21600]) if (d>=first && d<=last) node("text",{x:x(d),y:284,"text-anchor":"middle"},shortDuration(d));
  node("path",{d:points.map((p,i)=>`${i ? "L" : "M"}${x(p.duration_s).toFixed(1)},${y(p.power_w).toFixed(1)}`).join(" "),class:"curve"});
  const guide=node("line",{y1:22,y2:262,class:"chart-marker",visibility:"hidden"}), dot=node("circle",{r:5,class:"curve-dot",visibility:"hidden"});
  svg.addEventListener("pointermove",event=>{ const box=svg.getBoundingClientRect(), at=(event.clientX-box.left)/box.width*800, p=points.reduce((a,b)=>Math.abs(x(b.duration_s)-at)<Math.abs(x(a.duration_s)-at) ? b : a); for (const n of [guide,dot]) n.setAttribute("visibility","visible"); guide.setAttribute("x1",x(p.duration_s)); guide.setAttribute("x2",x(p.duration_s)); dot.setAttribute("cx",x(p.duration_s)); dot.setAttribute("cy",y(p.power_w)); readout.textContent=describe(p); });
  wrapper.append(svg,readout); return wrapper;
}
function powerSection(power) {
  const section=detailSection("Power analysis"), r=power?.result;
  if (!r) { section.append(el("p",power?.state==="failed" ? "Power analysis failed for this activity." : "Power analysis is pending or unavailable.","muted")); return section; }
  if (r.warnings.includes("no_power_data")) return null;
  const grid=el("div",null,"detail-metrics");
  for (const [label,value] of [["Weighted power",quantity(r.weighted_power_w,"W")],["Average power",quantity(r.average_power_w,"W")],["Maximum power",quantity(r.maximum_power_w,"W")],["Work",quantity(r.work_j,"kJ",.001)],["Intensity",r.intensity==null ? "—" : `${number(r.intensity*100,0)}% of FTP`],["Power load",number(r.load,0)],["Variability",number(r.variability_index,2)],["FTP used",r.ftp_w==null ? "Not set" : `${number(r.ftp_w,0)} W from ${r.ftp_effective_from}`]]) { const item=el("div"); item.append(el("strong",value),el("span",label)); grid.append(item); }
  section.append(grid);
  if (r.coverage!=null && r.coverage<.99) section.append(el("p",`Power recorded for ${Math.round(r.coverage*100)}% of timer time.`,"muted"));
  const total=r.zones.reduce((sum,z)=>sum+z.seconds,0);
  if (total) section.append(el("h4","Power zones"),table(["Zone","Range","Time","Share"],r.zones.map(z=>[`Zone ${z.zone}`,z.upper_w==null ? `${number(z.lower_w,0)} W and above` : `${number(z.lower_w,0)} to ${number(z.upper_w,0)} W`,duration(z.seconds),`${number(z.seconds/total*100,0)}%`])));
  if (r.curve.length) section.append(el("h4","Power curve"),powerCurveChart(r.curve,p=>`${shortDuration(p.duration_s)}: ${number(p.power_w,0)} W`),table(["Duration","Best average"],r.curve.filter(p=>[5,30,60,300,1200,3600,7200].includes(p.duration_s)).map(p=>[shortDuration(p.duration_s),quantity(p.power_w,"W")])));
  for (const warning of r.warnings) section.append(el("p",POWER_WARNINGS[warning] || warning.replaceAll("_"," "),"muted"));
  return section;
}
function localDate(daysAgo = 0) { const d=new Date(); d.setDate(d.getDate()-daysAgo); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`; }
async function loadPower() {
  const request=state.powerRequest=(state.powerRequest || 0)+1, params=new URLSearchParams({tz:Intl.DateTimeFormat().resolvedOptions().timeZone}), select=$("#power-sport"), days=$("#power-range").value;
  if (select.value) params.set("sport",select.value);
  const history=`/api/power/ftp?${params}`; if (days) params.set("start",localDate(Number(days)-1));
  const [curve,ftp]=await Promise.all([api(`/api/power/curve?${params}`),api(history)]); if (request!==state.powerRequest) return;
  state.powerGroup=curve.group; $("#ftp-form").hidden=!curve.group;
  select.replaceChildren(...curve.sports.map(s=>{ const o=el("option",`${s.sport.replaceAll("_"," ")} (${s.count})`); o.value=s.sport; return o; })); select.value=curve.sport || ""; select.hidden=!curve.sports.length;
  const panel=$("#power-curve"); panel.replaceChildren(el("h3","Power curve"));
  if (curve.points.length) panel.append(el("p",`Best average power for each duration across ${curve.activity_count} activities. Windows never cross a pause or recording gap.`,"muted"),powerCurveChart(curve.points,p=>`${shortDuration(p.duration_s)}: ${number(p.power_w,0)} W · ${p.activity_name}${p.date ? `, ${p.date}` : ""}`),table(["Duration","Best average","Activity","Date"],curve.points.filter(p=>[1,5,15,30,60,120,300,600,1200,1800,3600,7200,10800].includes(p.duration_s)).map(p=>[shortDuration(p.duration_s),quantity(p.power_w,"W"),link(p.activity_name,()=>openActivity(p.activity_id)),p.date || "Unknown"])));
  else panel.append(el("p",curve.sports.length ? "No power recordings in this range." : "No power recordings yet.","empty"));
  if (curve.excluded_activity_count) panel.append(el("p",`${curve.excluded_activity_count} activities are left out because their power was excluded or looks wrong.`,"muted"));
  if (curve.pending_activity_count) panel.append(el("p",`${curve.pending_activity_count} activities still need power processing.`,"muted"));
  $("#ftp-history").replaceChildren(el("h4",`Your ${ftp.group || "power"} FTP history`),ftp.configured.length ? table(["Effective from","FTP"],ftp.configured.map(p=>[p.effective_from,quantity(p.ftp_w,"W")])) : el("p","No FTP entered yet.","muted"),el("h4","Monthly estimates"),el("p","95% of the best uninterrupted 20 minutes in each month. A month without a hard effort reads low.","muted"),ftp.estimates.length ? table(["Month","Estimate","Best 20 min","Activity"],[...ftp.estimates].reverse().map(e=>[e.month,quantity(e.estimated_ftp_w,"W"),quantity(e.best_power_w,"W"),link(e.activity_name,()=>openActivity(e.activity_id))])) : el("p","No uninterrupted 20-minute efforts yet.","muted"));
}
$("#power-tab").addEventListener("click",safe(loadPower)); $("#power-sport").addEventListener("change",safe(loadPower)); $("#power-range").addEventListener("change",safe(loadPower));
$("#ftp-form").addEventListener("submit",safe(async event=>{
  event.preventDefault(); const form=event.target, group=state.powerGroup, entry={group,ftp_w:Number(form.elements.ftp.value),effective_from:form.elements.from.value}, current=await api("/api/power/settings");
  const profiles=current.plan.profiles.filter(p=>p.group!==group || p.effective_from!==entry.effective_from);
  await api("/api/power/settings",{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({expected_revision:current.revision,plan:{...current.plan,profiles:[...profiles,entry]}})});
  form.reset(); notice(`${group==="running" ? "Running" : "Cycling"} FTP saved.`); await loadPower();
}));
// Activity photos (docs/ARCHITECTURE.md § Activity photos). Originals are uploaded untouched; display and
// thumbnail JPEGs are re-encoded from pixels in the browser, so EXIF/GPS never reaches them.
const PHOTO_LIMITS = {originalBytes: 25 * 1024 * 1024, displayBytes: 8 * 1024 * 1024, displayEdge: 2048, thumbnailBytes: 1 * 1024 * 1024, thumbnailEdge: 400};
function revokePhotoUrls() { for (const url of state.photoUrls.values()) URL.revokeObjectURL(url); state.photoUrls.clear(); }
async function photoImageUrl(id, photo, variant, request) {
  const meta = photo[variant]; if (!meta) return null;
  const key = `${photo.id}:${variant}:${meta.sha256}`; if (state.photoUrls.has(key)) return state.photoUrls.get(key);
  const response = await fetch(`/api/activities/${encodeURIComponent(id)}/photos/${encodeURIComponent(photo.id)}/${variant}`, {headers: {"X-Skrita-Client": "local", ...authHeader()}});
  if (!response.ok) return null;
  const blob = await response.blob(); if (request !== state.detailRequest) return null;
  if (state.photoUrls.has(key)) return state.photoUrls.get(key);
  const url = URL.createObjectURL(blob); state.photoUrls.set(key, url); return url;
}
function photoMediaType(bytes) {
  const at = (i, text) => [...text].every((c, k) => bytes[i + k] === c.charCodeAt(0));
  if (bytes[0] === 0xFF && bytes[1] === 0xD8 && bytes[2] === 0xFF) return "image/jpeg";
  if (bytes[0] === 0x89 && at(1, "PNG\r\n") && bytes[6] === 0x1A && bytes[7] === 0x0A) return "image/png";
  if (at(4, "ftyp") && ["heic", "heix", "heim", "heis", "hevc", "hevx", "mif1", "msf1"].some(brand => at(8, brand))) return "image/heic";
  return null;
}
async function decodePhoto(file, mediaType) {
  try { return await createImageBitmap(file, {imageOrientation: "from-image"}); } catch (error) { /* fall back to an image element */ }
  const url = URL.createObjectURL(file);
  try {
    const image = new Image(); image.src = url; await image.decode();
    return image;
  } catch (error) {
    const hint = mediaType === "image/heic" ? " HEIC photos can only be decoded in Safari; convert it to JPEG first, or add it from the iPhone app." : "";
    throw new Error(`This browser cannot decode ${file.name}.${hint}`);
  } finally { URL.revokeObjectURL(url); }
}
// Keep only APP0 (JFIF), APP2 ICC_PROFILE, APP14 (Adobe) and structural segments, as the iPhone pipeline does.
function stripJpegMetadata(bytes) {
  const text = (at, label) => [...label].every((c, k) => bytes[at + k] === c.charCodeAt(0));
  const out = [bytes.subarray(0, 2)]; let i = 2;
  while (i < bytes.length) {
    if (bytes[i] !== 0xFF) throw new Error("malformed");
    while (bytes[i] === 0xFF) i++;
    const marker = bytes[i++];
    if (marker === 0xD9) { out.push(Uint8Array.of(0xFF, 0xD9)); if (i !== bytes.length) throw new Error("trailing data"); return new Blob(out, {type: "image/jpeg"}); }
    if (marker === 0x01 || (marker >= 0xD0 && marker <= 0xD8)) throw new Error("malformed");
    const length = bytes[i] << 8 | bytes[i + 1]; if (length < 2 || i + length > bytes.length) throw new Error("truncated");
    const start = i - 2, end = i + length, body = i + 2;
    const keep = marker === 0xE0 ? text(body, "JFIF\0") || text(body, "JFXX\0") : marker === 0xE2 ? text(body, "ICC_PROFILE\0") : marker === 0xEE ? text(body, "Adobe") : !(marker >= 0xE0 && marker <= 0xEF) && marker !== 0xFE;
    if (keep) out.push(bytes.subarray(start, end));
    i = end;
    if (marker === 0xDA) {
      let scanStart = i;
      for (;;) {
        const next = bytes.indexOf(0xFF, i); if (next < 0 || next + 1 >= bytes.length) throw new Error("truncated scan");
        const following = bytes[next + 1]; if (following === 0 || (following >= 0xD0 && following <= 0xD7)) { i = next + 2; continue; }
        i = next; break;
      }
      out.push(bytes.subarray(scanStart, i));
    }
  }
  throw new Error("missing end marker");
}
async function photoDerivative(source, longEdge, maxBytes, label) {
  const width = source.width || source.naturalWidth, height = source.height || source.naturalHeight;
  if (!width || !height) throw new Error("The photo has no readable pixels.");
  const scale = Math.min(1, longEdge / Math.max(width, height)), canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(width * scale)); canvas.height = Math.max(1, Math.round(height * scale));
  const context = canvas.getContext("2d"); context.fillStyle = "#fff"; context.fillRect(0, 0, canvas.width, canvas.height); context.imageSmoothingQuality = "high"; context.drawImage(source, 0, 0, canvas.width, canvas.height);
  for (const quality of [0.85, 0.7, 0.5, 0.3]) {
    const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/jpeg", quality));
    if (!blob || blob.type !== "image/jpeg") throw new Error("This browser cannot encode JPEG previews.");
    let clean; try { clean = stripJpegMetadata(new Uint8Array(await blob.arrayBuffer())); } catch (error) { throw new Error(`The ${label} preview could not be checked for metadata and was not uploaded.`); }
    if (clean.size <= maxBytes) return clean;
  }
  throw new Error(`The ${label} preview is too large to upload.`);
}
// Everything that can fail on the client happens here, before any byte is uploaded.
async function preparePhoto(file) {
  if (file.size > PHOTO_LIMITS.originalBytes) throw new Error(`${file.name} is larger than 25 MB.`);
  const mediaType = photoMediaType(new Uint8Array(await file.slice(0, 12).arrayBuffer()));
  if (!mediaType) throw new Error(`${file.name}: only JPEG, HEIC and PNG photos can be added.`);
  const source = await decodePhoto(file, mediaType);
  try { return {original: file, display: await photoDerivative(source, PHOTO_LIMITS.displayEdge, PHOTO_LIMITS.displayBytes, "display"), thumbnail: await photoDerivative(source, PHOTO_LIMITS.thumbnailEdge, PHOTO_LIMITS.thumbnailBytes, "thumbnail")}; }
  finally { source.close?.(); }
}
async function uploadPhoto(id, prepared, request) {
  const base = `/api/activities/${encodeURIComponent(id)}/photos`, octet = {"Content-Type": "application/octet-stream"};
  // A repeated upload returns the already attached photo; a failure must never delete that one.
  const attached = new Set((await api(base)).photos.map(p => p.id));
  let photo = await api(base, {method: "POST", headers: octet, body: prepared.original});
  try {
    if (photo.display?.byte_count !== prepared.display.size || !photo.display) photo = await api(`${base}/${photo.id}/display`, {method: "PUT", headers: octet, body: prepared.display});
    if (!photo.thumbnail || photo.thumbnail.byte_count !== prepared.thumbnail.size) photo = await api(`${base}/${photo.id}/thumbnail`, {method: "PUT", headers: octet, body: prepared.thumbnail});
  } catch (error) {
    // Leave no preview-less photo behind: remove it unless it was already attached before this upload.
    if (!attached.has(photo.id) && !photo.display && !photo.thumbnail) await api(`${base}/${photo.id}`, {method: "DELETE"}).catch(() => null);
    throw error;
  }
  return photo;
}
function photoSection(id, request) {
  const section = detailSection("Photos"), status = el("p", "Loading photos…", "muted"), grid = el("ul", null, "photo-grid"), actions = el("div", null, "actions");
  const picker = el("input"), pick = el("label", "Add photos", "button"), encoded = encodeURIComponent(id), base = `/api/activities/${encoded}/photos`;
  const input = picker; input.type = "file"; input.multiple = true; input.accept = "image/jpeg,image/png,image/heic,image/heif,.jpg,.jpeg,.png,.heic,.heif"; input.id = `photo-input-${request}`; input.hidden = true; pick.setAttribute("for", input.id);
  const dialog = el("dialog", null, "photo-viewer"), figure = el("figure"), viewerImage = el("img"), viewerNote = el("p", null, "muted"), caption = el("figcaption"), closeButton = el("button", "Close"), previous = el("button", "Previous"), next = el("button", "Next"), controls = el("div", null, "actions");
  dialog.setAttribute("aria-label", "Photo viewer"); viewerImage.alt = ""; controls.append(previous, next, closeButton); figure.append(viewerImage, viewerNote, caption); dialog.append(figure, controls);
  actions.append(pick, input); section.append(status, grid, actions, dialog);
  let photos = [], viewing = 0, busy = false, shown = 0;
  const current = () => request === state.detailRequest;
  const setBusy = (value) => { busy = value; for (const control of [...grid.querySelectorAll("button"), input]) control.disabled = value; if (!value) updateButtons(); };
  const label = (index) => `photo ${index + 1} of ${photos.length}`;
  function updateButtons() { if (busy) return; for (const button of grid.querySelectorAll("[data-move]")) { const index = Number(button.dataset.index), dir = Number(button.dataset.move); button.disabled = index + dir < 0 || index + dir >= photos.length; } for (const button of grid.querySelectorAll("[data-cover]")) button.disabled = Number(button.dataset.index) === 0; }
  async function show(index) {
    viewing = (index + photos.length) % photos.length; const photo = photos[viewing], token = ++shown;
    caption.textContent = `${label(viewing)}${photo.cover ? " · cover" : ""}${photo.captured_at ? ` · ${new Date(photo.captured_at).toLocaleString()}` : ""}`;
    previous.disabled = next.disabled = photos.length < 2; viewerImage.removeAttribute("src"); viewerImage.alt = ""; viewerNote.textContent = photo.display ? "Loading photo…" : "No preview has been uploaded for this photo.";
    if (!dialog.open) dialog.showModal(); if (!photo.display) return;
    const url = await photoImageUrl(id, photo, "display", request).catch(() => null);
    if (!current() || token !== shown) return;
    if (url) { viewerImage.src = url; viewerImage.alt = `Photo ${viewing + 1} of ${photos.length}`; viewerNote.textContent = ""; } else viewerNote.textContent = "This photo could not be loaded.";
  }
  const step = (delta) => photos.length > 1 && show(viewing + delta);
  previous.addEventListener("click", () => step(-1)); next.addEventListener("click", () => step(1)); closeButton.addEventListener("click", () => dialog.close());
  dialog.addEventListener("keydown", (event) => { if (event.key === "ArrowLeft") { event.preventDefault(); step(-1); } else if (event.key === "ArrowRight") { event.preventDefault(); step(1); } });
  dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
  const mutate = (action, message) => safe(async () => {
    if (busy) return; setBusy(true);
    try { await action(); if (message) notice(message); } finally { if (current()) setBusy(false); }
  });
  async function applyList(result) { if (!current()) return; photos = result.photos; await draw(); }
  async function reload() { const result = await api(base); await applyList(result); }
  async function move(index, delta) { const ids = photos.map(p => p.id); [ids[index], ids[index + delta]] = [ids[index + delta], ids[index]]; await applyList(await api(`${base}/order`, {method: "PUT", headers: {"Content-Type": "application/json"}, body: JSON.stringify({photo_ids: ids})})); }
  function tile(photo, index) {
    const item = el("li", null, "photo-tile"), open = el("button", null, "photo-open"), frame = el("span", "No preview", "photo-placeholder"), tools = el("div", null, "photo-tools");
    open.type = "button"; open.setAttribute("aria-label", `Open ${label(index)}${photo.cover ? ", cover" : ""}`); open.append(frame); open.addEventListener("click", () => show(index));
    if (photo.thumbnail) photoImageUrl(id, photo, "thumbnail", request).then(url => { if (url && current() && frame.isConnected) { const image = el("img"); image.src = url; image.alt = ""; frame.replaceWith(image); } }).catch(() => null);
    const action = (text, aria, handler, data = {}) => { const button = el("button", text, "small"); button.type = "button"; button.setAttribute("aria-label", `${aria} (${label(index)})`); Object.assign(button.dataset, {index, ...data}); button.addEventListener("click", handler); return button; };
    const remove = action("Delete", "Delete", () => { tools.replaceChildren(el("span", "Delete this photo?", "photo-confirm"), action("Delete", "Confirm delete", mutate(async () => { await api(`${base}/${photo.id}`, {method: "DELETE"}); if (dialog.open) dialog.close(); await reload(); }, "Photo deleted.")), action("Cancel", "Cancel delete", () => { tools.replaceChildren(...normal()); updateButtons(); })); tools.querySelector("button").focus(); });
    const normal = () => [action("Set cover", "Set cover", mutate(async () => applyList(await api(`${base}/${photo.id}/cover`, {method: "POST"})), "Cover updated."), {cover: "1"}), action("Earlier", "Move earlier", mutate(() => move(index, -1)), {move: "-1"}), action("Later", "Move later", mutate(() => move(index, 1)), {move: "1"}), remove];
    tools.append(...normal()); item.append(open); if (photo.cover) item.append(el("span", "Cover", "photo-cover")); item.append(tools); return item;
  }
  async function draw() { grid.replaceChildren(...photos.map(tile)); if (busy) for (const button of grid.querySelectorAll("button")) button.disabled = true;
    status.textContent = photos.length ? `${photos.length} photo${photos.length === 1 ? "" : "s"}. The first is the cover.` : "No photos yet."; updateButtons(); }
  input.addEventListener("change", safe(async () => {
    const files = [...input.files]; input.value = ""; if (!files.length || busy) return; setBusy(true);
    const failures = []; let added = 0;
    const abandon = () => { if (/^(Preparing|Uploading) /.test($("#notice").textContent)) notice(""); };
    try {
      for (const [number, file] of files.entries()) {
        if (!current()) return abandon();
        notice(`Preparing ${file.name} (${number + 1} of ${files.length})…`);
        try {
          const prepared = await preparePhoto(file); if (!current()) return abandon();
          notice(`Uploading ${file.name} (${number + 1} of ${files.length})…`);
          await uploadPhoto(id, prepared, request); added += 1;
          if (!current()) return abandon();
          await reload();
        } catch (error) { failures.push(`${file.name}: ${error.message}`); }
      }
      if (current()) { if (failures.length) notice(`${added} added. Not added: ${failures.join(" ")}`, true); else notice(`${added} photo${added === 1 ? "" : "s"} added.`); }
    } finally { if (current()) setBusy(false); }
  }));
  api(base).then(applyList).catch(() => { if (current()) status.textContent = "Photos are temporarily unavailable."; });
  return section;
}

// Units preference: stored locally, applied to everything already on screen without a reload.
const unitsSelect = $("#units"); unitsSelect.value = unitSystem();
unitsSelect.addEventListener("change", () => {
  try { localStorage.setItem("skritaUnits", unitsSelect.value === "metric" ? "metric" : "imperial"); } catch (error) { /* storage unavailable */ }
  if (state.library) renderLibrary();
  if (state.listed) renderActivities(state.listed);
  if (state.detail && !$("#activity-detail").hidden) renderDetail();
  if (!$("#pace").hidden) safe(loadPace)();
});
