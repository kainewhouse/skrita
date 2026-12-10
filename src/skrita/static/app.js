"use strict";
const $ = (selector) => document.querySelector(selector);
const state = {offset: 0, limit: 25, signature: null, detailRequest: 0, search: null, cursor: null, shown: [], listRequest: 0};
function el(tag, text, className) { const node = document.createElement(tag); if (text != null) node.textContent = text; if (className) node.className = className; return node; }
function notice(text, error = false) { $("#notice").textContent = text; $("#notice").className = error ? "error" : ""; }
function authHeader() { const token = localStorage.getItem("skritaToken"); return token ? {Authorization: `Bearer ${token}`} : {}; }
async function api(path, options = {}, retried = false) { const response = await fetch(path, {...options, headers: {"X-Skrita-Client": "local", ...authHeader(), ...(options.headers || {})}}); if (response.status === 401 && !retried) { const token = window.prompt("This Skrita server needs its access token. Paste it once; this browser remembers it."); if (token && token.trim()) { localStorage.setItem("skritaToken", token.trim()); return api(path, options, true); } } const body = await response.json(); if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Request could not be completed"); return body; }
function safe(action) { return async (...args) => { try { return await action(...args); } catch (error) { notice(error.message, true); } }; }
function number(value, digits = 1) { return value == null ? "—" : value.toLocaleString(undefined, {maximumFractionDigits: digits}); }
function duration(seconds) { if (seconds == null) return "—"; seconds = Math.round(seconds); const h = Math.floor(seconds / 3600), m = Math.floor(seconds % 3600 / 60), s = seconds % 60; return h ? `${h}h ${m}m` : `${m}m ${s}s`; }
function metric(activity, name) { return activity.analysis?.metrics?.[name]?.value ?? null; }
function table(headers, rows) { const wrap = el("div", null, "table-wrap"), table = el("table"), head = el("thead"), tr = el("tr"); headers.forEach(h => tr.append(el("th", h))); head.append(tr); table.append(head); const body = el("tbody"); rows.forEach(row => { const line = el("tr"); row.forEach(value => {const cell = el("td"); cell.append(value instanceof Node ? value : document.createTextNode(value)); line.append(cell);}); body.append(line);}); table.append(body); wrap.append(table); return wrap; }
function link(text, action) { const node = el("button", text, "link"); node.addEventListener("click", safe(action)); return node; }
function show(view) { document.querySelectorAll(".view").forEach(node => node.hidden = node.id !== view); document.querySelectorAll("nav button").forEach(node => node.classList.toggle("active", node.dataset.view === view)); }
document.querySelectorAll("nav button").forEach(node => node.addEventListener("click", () => show(node.dataset.view)));
async function refresh() {
  const [status, summary, records, routes, segments, jobs] = await Promise.all([api("/api/status"), api(`/api/summary?timezone=${encodeURIComponent(Intl.DateTimeFormat().resolvedOptions().timeZone)}`), api("/api/records"), api("/api/routes"), api("/api/segments"), api("/api/jobs")]);
  const outstanding = (status.jobs.queued || 0) + (status.jobs.running || 0);
  $("#connection").textContent = outstanding ? `${outstanding} jobs pending` : `${status.activities} activities in your library`;
  state.signature = JSON.stringify(status.jobs);
  const g = status.garmin || {}; $("#garmin-sync").hidden = g.state === "not_connected"; const when = (v) => v ? new Date(v).toLocaleString() : "never";
  $("#garmin-status").textContent = g.state === "not_connected" ? "Not connected." : `${g.state === "error" ? "Needs attention: " + g.last_error + ". " : "Connected. "}Last successful check: ${when(g.last_success)}. Newest activity: ${when(g.newest_activity_start)}.`;
  const totals = [[number(summary.activity_count, 0), "Activities"], [number(summary.days.reduce((s,d) => s+d.distance_m,0)/1000)+" km", "Known distance"], [duration(summary.days.reduce((s,d) => s+d.elapsed_s,0)), "Known elapsed time"], [String(segments.length), "Personal segments"]];
  $("#totals").replaceChildren(...totals.map(([value,label]) => {const card = el("div", null,"card");card.append(el("strong",value),el("span",label));return card;}));
  $("#records").replaceChildren(records.length ? table(["Sport", "Effort", "Best"], records.map(r => [r.sport, r.kind === "distance" ? `${number(r.target/1000,3)} km` : `${duration(r.target)} power`, r.kind === "distance" ? duration(r.value) : `${number(r.value)} W`])) : el("p", "Import a timed activity to start your record history.", "empty"));
  $("#routes").replaceChildren(routes.length ? table(["Route", "Distance", "Activities"], routes.map(r=>[r.name, `${number(r.distance_m/1000)} km`, String(r.activity_count)])) : el("p", "Repeated GPS routes will appear here.", "empty"));
  $("#segment-list").replaceChildren(segments.length ? table(["Segment", "Sport", "Distance"], segments.map(s=>[link(s.name,()=>openSegment(s)),s.sport,`${number(s.distance_m/1000)} km`])) : el("p", "Open an activity to define your first segment.", "empty"));
  $("#jobs").replaceChildren(jobs.length ? table(["Job", "Status", "Details"], jobs.slice(0,20).map(j=>[j.kind,j.status,j.status==="failed" ? link(j.error || "Retry",async()=>{await api(`/api/jobs/${j.id}/retry`,{method:"POST"});notice("Retry queued.");await refresh();}) : `${j.attempts} attempt(s)`])) : el("p", "No imports yet.", "empty"));
  await loadActivities();
}
function activityRows(activities) { return activities.map(a=>[link(a.name,()=>openActivity(a.id)),a.sport,a.start ? new Date(a.start).toLocaleDateString() : "Unknown", metric(a,"distance_m")==null ? "—" : `${number(metric(a,"distance_m")/1000)} km`,duration(metric(a,"elapsed_s")),a.analysis ? String(a.pr_count ?? "—") : "pending"]); }
function renderActivities(activities) { $("#activity-list").replaceChildren(activities.length ? table(["Activity", "Sport", "Date", "Distance", "Elapsed", "PRs (current)"], activityRows(activities)) : el("p", $("#keyword").value.trim() ? "No activities match this search." : "No activities in this view. Import FIT, GPX, or TCX files to begin.", "empty")); }
function sportOptions(sports) { const select=$("#sport"), current=select.value, names=[...new Set([...sports.map(s=>s.sport), ...(current ? [current] : [])])]; select.replaceChildren(el("option","All sports"),...names.map(name=>{const count=sports.find(s=>s.sport===name)?.count; const option=el("option",count==null ? name : `${name} (${count})`); option.value=name; return option;})); select.firstChild.value=""; select.value=current; }
// Servers with activity_search use keyset pages ("Load more"); older servers keep offset pages.
async function loadActivities(append = false) {
  if (state.search == null) state.search = (await api("/api/capabilities").catch(() => ({features: []}))).features?.includes("activity_search") ?? false;
  const request = ++state.listRequest, sport = $("#sport").value, q = $("#keyword").value.trim();
  if (!state.search) { const activities = await api(`/api/activities?limit=${state.limit}&offset=${state.offset}&sport=${encodeURIComponent(sport)}`); if (request !== state.listRequest) return; renderActivities(q ? activities.filter(a => q.toLowerCase().split(/\s+/).every(t => a.name.toLowerCase().includes(t))) : activities); $("#previous").disabled = state.offset === 0; $("#next").disabled = activities.length < state.limit; $("#page-label").textContent = `Page ${state.offset/state.limit+1}${q ? " (keyword filters this page only)" : ""}`; return; }
  const params = new URLSearchParams({limit: String(state.limit)}); if (q) params.set("q", q); if (sport) params.set("sport", sport); if (append && state.cursor) params.set("cursor", state.cursor);
  const page = await api(`/api/activities/search?${params}`); if (request !== state.listRequest) return;
  const seen = new Set(append ? state.shown.map(a => a.id) : []); state.shown = [...(append ? state.shown : []), ...page.items.filter(a => !seen.has(a.id))]; state.cursor = page.next_cursor;
  sportOptions(page.sports || []); renderActivities(state.shown);
  for (const id of ["previous", "next", "page-label"]) $(`#${id}`).hidden = true;
  $("#more").hidden = !page.next_cursor; $("#activity-count").textContent = `Showing ${state.shown.length} of ${page.total} matching activities`;
}
function trackOutline(samples, sampled = false) { const svg = document.createElementNS("http://www.w3.org/2000/svg","svg"); svg.setAttribute("viewBox","0 0 800 300");svg.setAttribute("role","img");svg.setAttribute("aria-label","Track outline without map tiles");svg.classList.add("track");const points = samples.filter(p=>p.latitude!=null&&p.longitude!=null);if(points.length<2){svg.highlight=()=>{};return svg;}const minLat=Math.min(...points.map(p=>p.latitude)),maxLat=Math.max(...points.map(p=>p.latitude)),minLon=Math.min(...points.map(p=>p.longitude)),maxLon=Math.max(...points.map(p=>p.longitude));const cos=Math.cos((minLat+maxLat)/2*Math.PI/180),width=(maxLon-minLon)*cos,height=maxLat-minLat,scale=Math.min(740/Math.max(width,1e-8),240/Math.max(height,1e-8));let pathData="",previous=null;for(const p of samples){if(p.latitude==null||p.longitude==null){previous=null;continue;}const x=400+((p.longitude-minLon)*cos-width/2)*scale,y=150-((p.latitude-minLat)-height/2)*scale;const gap=!sampled&&previous&&p.time&&previous.time&&(new Date(p.time)-new Date(previous.time)>30000);pathData+=`${!previous||(sampled?p.block!==previous.block:p.part!==previous.part)||gap?"M":"L"}${x.toFixed(2)},${y.toFixed(2)} `;previous=p;}const path=document.createElementNS(svg.namespaceURI,"path");path.setAttribute("d",pathData);svg.append(path);const marker=document.createElementNS(svg.namespaceURI,"circle");marker.setAttribute("r","6");marker.classList.add("track-marker");marker.setAttribute("visibility","hidden");svg.append(marker);svg.highlight=(p)=>{if(!Number.isFinite(p.latitude)||!Number.isFinite(p.longitude)){marker.setAttribute("visibility","hidden");return;}marker.setAttribute("visibility","visible");marker.setAttribute("cx",400+((p.longitude-minLon)*cos-width/2)*scale);marker.setAttribute("cy",150-((p.latitude-minLat)-height/2)*scale);};return svg; }
async function download(path, fallbackName) { const response = await fetch(path, {headers: {"X-Skrita-Client": "local", ...authHeader()}}); if (response.status === 401) throw new Error("Access token required. Reload and enter the token."); if (!response.ok) { let detail = "Export failed"; try { const body = await response.json(); if (typeof body.detail === "string") detail = body.detail; } catch (error) { /* non-JSON error body */ } throw new Error(detail); } const disposition = response.headers.get("Content-Disposition") || "", match = /filename="([^"]+)"/.exec(disposition), blob = await response.blob(), url = URL.createObjectURL(blob), a = document.createElement("a"); a.href = url; a.download = match ? match[1] : fallbackName; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 10000); }
function exportMenu(id, name) { const select = el("select"); select.setAttribute("aria-label", "Export track format"); for (const [value, label] of [["", "Export…"], ["gpx", "GPX (default)"], ["tcx", "TCX"], ["original", "Original file"], ["kml", "KML"], ["geojson", "GeoJSON"], ["csv", "CSV of samples"]]) { const option = el("option", label); option.value = value; select.append(option); } select.addEventListener("change", safe(async () => { const format = select.value; select.value = ""; if (!format) return; await download(`/api/activities/${encodeURIComponent(id)}/export/${format}`, `${id}.${format}`); notice(`${name} exported as ${format.toUpperCase()}.`); })); return select; }
function pace(value, miles = false) {
  if (value == null || !Number.isFinite(value)) return "—";
  const seconds = Math.round(value * (miles ? 1.609344 : 1));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")} /${miles ? "mi" : "km"}`;
}
function quantity(value, unit, scale = 1) { return value == null ? "—" : `${number(value * scale)} ${unit}`; }
function detailSection(title) { const section = el("section", null, "detail-section"); section.append(el("h3", title)); return section; }
function detailStats(activity) {
  const foot = ["running", "trail_running", "walking", "hiking", "indoor_running"].includes(activity.sport);
  const specs = [["Distance", quantity(metric(activity,"distance_m"),"km",.001)], ["Moving time",duration(metric(activity,"moving_time_s"))], ["Elevation gain (filtered)",quantity(metric(activity,"elevation_gain_m"),"m")], ["Device elevation gain",quantity(metric(activity,"device_ascent_m"),"m")], ["Elevation loss (filtered)",quantity(metric(activity,"elevation_loss_m"),"m")], ["Device elevation loss",quantity(metric(activity,"device_descent_m"),"m")], [foot ? "Moving pace" : "Moving speed",foot ? pace(metric(activity,"average_moving_pace_s_per_km")) : quantity(metric(activity,"average_moving_speed_mps"),"km/h",3.6)], ...(foot ? [["Minetti GAP",pace(metric(activity,"average_gap_pace_s_per_km"))]] : []), ["Calories",quantity(activity.source_summary?.calories_kcal,"kcal")], ["Elapsed",duration(metric(activity,"elapsed_s"))], ["Timer",duration(metric(activity,"timer_s"))], ["Heart rate",quantity(metric(activity,"average_heart_rate_bpm"),"bpm")], ["Cadence",quantity(metric(activity,"average_cadence_rpm"),"rpm")], ["Power",quantity(metric(activity,"average_power_w"),"W")]];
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
  function render() { const rows=splits[select.value] || []; content.replaceChildren(rows.length ? table(["Split","Distance","Moving pace","Minetti GAP","Elevation change","Heart rate"],rows.map(s=>[`${s.ordinal}${s.partial ? "*" : ""}`,quantity(s.distance_m,"km",.001),pace(s.moving_pace_s_per_km,select.value==="mile"),pace(s.gap_pace_s_per_km,select.value==="mile"),quantity(s.elevation_change_m,"m"),quantity(s.average_heart_rate_bpm,"bpm")])) : el("p","No splits available.","empty")); }
  select.addEventListener("change",render); render(); section.append(select,content,el("p","Splits restart after recording gaps or timer pauses. * marks a partial split.","muted")); return section;
}
function lapSection(laps, lapStats, supportsLapStats) {
  const section=detailSection("Device laps");
  section.append(el("p","Original device totals", "muted"),table(["Lap","Distance","Timer","Elapsed"],laps.map((lap,i)=>[String(i+1),quantity(lap.distance_m,"km",.001),duration(lap.timer_s),duration(lap.elapsed_s)])));
  if (lapStats) {
    const value=(lap,key,format)=>{ const m=lap.metrics?.[key]; return `${format(m?.value)}${m?.coverage != null ? ` (${Math.round(m.coverage*100)}% coverage)` : ""}`; };
    if (lapStats.laps?.length) section.append(el("h4","Calculated lap statistics"),table(["Lap","Distance","Moving time","Moving pace","Minetti GAP","Heart rate","Cadence","Power"],lapStats.laps.map(lap=>[String(lap.ordinal),value(lap,"distance_m",v=>quantity(v,"km",.001)),value(lap,"moving_time_s",duration),value(lap,"average_moving_pace_s_per_km",pace),value(lap,"average_gap_pace_s_per_km",pace),value(lap,"average_heart_rate_bpm",v=>quantity(v,"bpm")),value(lap,"average_cadence_rpm",v=>quantity(v,"rpm")),value(lap,"average_power_w",v=>quantity(v,"W"))])));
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
  slider.type="range"; slider.min=String(min); slider.max=String(max); slider.step="any"; slider.value=String(min); slider.setAttribute("aria-label","Selected distance");
  const kinds=[["altitude_m","Elevation","m"],["pace_s_per_km","Pace","s/km"],["gap_pace_s_per_km","Minetti GAP","s/km"],["heart_rate_bpm","Heart rate","bpm"],["cadence_rpm","Cadence","rpm"],["power_w","Power","W"]];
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
    readout.textContent=`${number(selected.distance_m/1000,2)} km · ${kinds.filter(([key])=>Number.isFinite(selected[key])).map(([key,label,unit])=>`${label}: ${number(selected[key])} ${unit}`).join(" · ")}`;
    track.highlight(selected);
  }
  slider.addEventListener("input",update); update(); section.append(controls,slider,readout,container,el("p","Select a distance on a chart or use the slider. Charts use up to 2,000 aligned samples; lines break at missing data and recording gaps.","muted")); return section;
}
function contextSection(context) {
  const section=detailSection("Routes and efforts");
  section.append(el("p","Ranks compare current eligible library efforts; route and segment matching remains provisional.","muted"));
  if (context.route) { const route=context.route; section.append(el("p",`${route.name} · ${route.activity_count} activities${route.truncated ? " (showing up to 10)" : ""}`)); for (const a of route.activities || []) section.append(link(a.name,()=>openActivity(a.id)),document.createTextNode(" ")); }
  const status=e=>e.excluded ? "Excluded" : !e.eligible ? "Needs review" : e.rank != null ? `#${e.rank} of ${e.ranked_count}` : "Eligible";
  if (context.segment_efforts?.length) { section.append(el("h4",`Segment efforts (${context.segment_effort_total})`),table(["Segment","Elapsed","Distance","Timing bound","Status"],context.segment_efforts.map(e=>[e.segment_name,duration(e.elapsed_s),quantity(e.distance_m,"km",.001),`± ${number(e.uncertainty_s)} s`,status(e)]))); }
  if (context.best_efforts?.length) { section.append(el("h4",`Best efforts (${context.best_effort_total})`),table(["Effort","Result","Status"],context.best_efforts.map(e=>[e.kind==="distance" ? quantity(e.target,"km",.001) : `${duration(e.target)} power`,e.kind==="distance" ? duration(e.value) : quantity(e.value,"W"),status(e)]))); }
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
async function openActivity(id) {
  const request=++state.detailRequest, encoded=encodeURIComponent(id), detail=$("#activity-detail"); show("activities"); detail.hidden=false; detail.replaceChildren(el("p","Loading activity…","muted"));
  const optional=async (feature,path,features)=>features.includes(feature) ? api(path).catch(()=>null) : null;
  try {
    const [activity,stream,caps]=await Promise.all([api(`/api/activities/${encoded}`),api(`/api/activities/${encoded}/stream?limit=10000`),api("/api/capabilities").catch(()=>({features:[]}))]);
    if (request!==state.detailRequest) return;
    const features=caps.features || [], [charts,training,context,lapStats]=await Promise.all([optional("activity_charts",`/api/activities/${encoded}/charts?axis=distance&max_points=2000`,features),optional("hr_zone_load",`/api/activities/${encoded}/training`,features),optional("activity_context",`/api/activities/${encoded}/context?limit=50`,features),optional("activity_lap_stats",`/api/activities/${encoded}/lap-stats`,features)]);
    if (request!==state.detailRequest) return;
    const track=trackOutline(charts ? charts.points : stream.samples, Boolean(charts)), exports=el("p"); exports.append(exportMenu(id,activity.name));
    const trackLabel=charts ? `Track outline · ${charts.points.length.toLocaleString()} sampled points across the activity. No map tiles requested.` : `Track outline · showing the first ${stream.samples.length.toLocaleString()} of ${stream.total.toLocaleString()} original samples. No map tiles requested.`;
    detail.replaceChildren(el("h2",activity.name),el("p",`${activity.sport} · ${activity.start ? new Date(activity.start).toLocaleString() : "Unknown date"}`,"muted"),exports,track,el("p",trackLabel,"muted"),detailStats(activity));
    if (activity.analysis?.splits) detail.append(splitSection(activity.analysis.splits));
    if (charts) { const chart=chartSection(charts,track); if (chart) detail.append(chart); }
    if (activity.laps?.length) detail.append(lapSection(activity.laps,lapStats,features.includes("activity_lap_stats")));
    if (features.includes("hr_zone_load")) detail.append(trainingSection(training));
    if (context) detail.append(contextSection(context)); else if (features.includes("activity_context")) { const section=detailSection("Routes and efforts");section.append(el("p","Context is temporarily unavailable.","muted"));detail.append(section); }
    if (activity.analysis?.warnings?.length) detail.append(el("p",`Quality notes: ${activity.analysis.warnings.join(", ")}`,"muted"));
    detail.append(segmentForm(activity)); detail.scrollIntoView({behavior:"smooth",block:"start"});
  } catch(error) { if (request===state.detailRequest) { detail.replaceChildren(el("p","Activity could not be loaded.","error")); throw error; } }
}
async function openSegment(segment) { const efforts=await api(`/api/segments/${segment.id}/efforts`);const detail=$("#segment-detail");detail.hidden=false;detail.replaceChildren(el("h2",segment.name),el("p",`Definition version ${segment.current_version}. Times include stops. Timing bounds reflect recording intervals.`,"muted"),efforts.length?table(["Activity","Elapsed","Timing bound","Record status"],efforts.map(e=>[link(e.activity_name,()=>openActivity(e.activity_id)),duration(e.elapsed_s),`± ${number(e.uncertainty_s)} s`,e.excluded?"Excluded":e.eligible?"Eligible":"Needs review"])):el("p","No matched efforts yet. Processing may still be queued.","empty")); }
$("#refresh").addEventListener("click",safe(refresh));$("#garmin-sync").addEventListener("click",safe(async()=>{await api("/api/garmin/sync",{method:"POST"});notice("Checking Garmin for new activities. New ones appear here within a minute or two.");}));$("#sport").addEventListener("change",safe(async()=>{state.offset=0;await loadActivities();}));let keywordTimer;$("#keyword").addEventListener("input",()=>{clearTimeout(keywordTimer);keywordTimer=setTimeout(safe(async()=>{state.offset=0;await loadActivities();}),300);});$("#activity-filter").addEventListener("submit",event=>event.preventDefault());$("#more").addEventListener("click",safe(async()=>{await loadActivities(true);}));$("#previous").addEventListener("click",safe(async()=>{state.offset=Math.max(0,state.offset-state.limit);await loadActivities();}));$("#next").addEventListener("click",safe(async()=>{state.offset+=state.limit;await loadActivities();}));
$("#files").addEventListener("change",safe(async event=>{const files=[...event.target.files];for(const file of files){notice(`Importing ${file.name}…`);await api(`/api/imports?filename=${encodeURIComponent(file.name)}`,{method:"POST",headers:{"Content-Type":"application/octet-stream"},body:file});}event.target.value="";notice(`${files.length} file(s) archived and queued for processing.`);await refresh();}));
$("#rebuild").addEventListener("click",safe(async()=>{const result=await api("/api/rebuild",{method:"POST"});notice(`${result.queued} activities queued for recalculation.`);await refresh();}));
safe(refresh)();setInterval(safe(async()=>{const status=await api("/api/status");if(JSON.stringify(status.jobs)!==state.signature)await refresh();}),5000);
