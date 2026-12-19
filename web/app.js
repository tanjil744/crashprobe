"use strict";
const $ = id => document.getElementById(id);
const terminal = new Set(["completed", "failed", "cancelled", "interrupted"]);
let token = "", currentTask = null, currentId = null, timer = null, busy = false;
let selectedCase = null, fullCases = null, engineReady = false;
const escapeHTML = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const number = value => Number.isFinite(value) ? value.toFixed(3) : "—";
const labels = {created:"Worker process created", granted:"Processing slot assigned", "after-acquire":"Checkpoint reached: after acquisition", "before-release":"Checkpoint reached: before release", "fault-injected":"SIGKILL injected into this worker", terminated:"Worker termination confirmed", completed:"File verified; job completed", released:"Processing slot returned", reclaimed:"Abandoned slot reclaimed", "permit-lost":"Slot lost: abnormal-exit cleanup omitted", "resource-stalled":"No available slots or active owners; pending jobs cancelled", deadline:"Safety deadline exceeded; unfinished workers cancelled"};

function alertMessage(text) { $("alert").hidden = !text; $("alert").textContent = text || ""; }
async function api(path, body) {
  const options = body === undefined ? {} : {method:"POST",headers:{"Content-Type":"application/json","X-CrashProbe-Token":token},body:JSON.stringify(body)};
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}
function openTab(name) {
  document.querySelectorAll(".view").forEach(view => view.hidden = view.id !== name);
  document.querySelectorAll(".nav-button").forEach(button => button.classList.toggle("selected", button.dataset.tab === name));
  if (name === "history") loadHistory().catch(error => alertMessage(error.message));
}
function setBusy(value) {
  busy = value;
  document.querySelectorAll("#configuration input, #configuration select, #configuration button, #suite, #repeats").forEach(control => control.disabled = value || !engineReady);
  $("cancel").hidden = !value || currentTask?.state === "analysing";
  $("cancel").disabled = currentTask?.state === "cancelling";
  document.querySelectorAll(".history-item button").forEach(button => button.disabled = value);
}
function configuration() {
  const result = {};
  for (const key of ["jobs","slots","victims","poll_ms","timeout"]) result[key] = Number($(key).value);
  for (const key of ["fault","policy","monitor"]) result[key] = $(key).value;
  return result;
}
async function start(kind) {
  if (busy) return;
  if (kind !== "suite" && !$("configuration").reportValidity()) return;
  if (!$("repeats").reportValidity()) return;
  alertMessage("");
  try {
    const data = await api("/api/tasks", {kind,configuration:configuration(),repeats:Number($("repeats").value)});
    currentId = data.id; selectedCase = null; fullCases = null;
    setBusy(true);
    if (kind === "suite") openTab("analysis");
    await refresh();
  } catch (error) { alertMessage(error.message); if (!currentTask || terminal.has(currentTask.state)) setBusy(false); }
}
async function refresh() {
  clearTimeout(timer);
  if (!currentId) return;
  try {
    const task = await api(`/api/tasks/${currentId}`);
    currentTask = task;
    const running = !terminal.has(task.state);
    setBusy(running);
    renderTask(task);
    if (running) timer = setTimeout(refresh, 250);
    else if (task.error) alertMessage(task.error);
  } catch (error) { alertMessage(error.message); timer = setTimeout(refresh, 1500); }
}
function renderTask(task) {
  const current = selectedCase === null ? task.current : (fullCases?.[selectedCase] || task.current);
  const status = $("run-status");
  let text = task.state.toUpperCase(), style = "neutral";
  if (task.state === "completed") {
    if (task.summary.baseline_failures) { text = "EXPECTED FINDINGS"; style = "warn"; }
    else { text = "CHECKS PASSED"; style = "good"; }
  } else if (task.state === "failed") { text = "INVESTIGATE"; style = "bad"; }
  status.className = `pill ${style} ${!terminal.has(task.state)?"running":""}`; status.textContent = text;
  $("run-description").textContent = `${task.kind === "suite"?"Experiment suite":task.kind === "compare"?"Policy comparison":"Single experiment"} · ${task.completed} / ${task.total} runs ${task.state === "analysing"?"· exporting figures and evidence":"· " + task.state}`;
  $("progress").max = task.total; $("progress").value = task.completed;
  renderExecution(current, task);
  renderComparison(task);
  renderAnalysis(task);
  const picker = $("case-picker");
  if (task.cases.length > 1) {
    picker.hidden = false;
    const previous = picker.querySelector("select")?.value;
    picker.innerHTML = `<label>Inspect a recorded run<select id="inspect-case"><option value="">${terminal.has(task.state)?"Latest recorded run":"Follow the current run"}</option>${task.cases.map((c,i)=>`<option value="${i}">${escapeHTML(c.group)} · ${escapeHTML(c.condition)} · repetition ${c.repeat}</option>`).join("")}</select></label>`;
    $("inspect-case").value = selectedCase === null ? "" : String(selectedCase);
    if (previous !== undefined && selectedCase !== null) $("inspect-case").value = previous;
    $("inspect-case").onchange = async event => {
      selectedCase = event.target.value === "" ? null : Number(event.target.value);
      try {
        if (selectedCase !== null) fullCases = (await api(`/api/tasks/${task.id}/results`)).cases;
        renderExecution(selectedCase === null ? currentTask.current : fullCases[selectedCase], currentTask);
      } catch (error) { alertMessage(error.message); }
    };
  } else { picker.hidden = true; picker.replaceChildren(); }
}
function renderExecution(current, task) {
  const events = current?.trace || [];
  const count = name => events.filter(event => event.event === name).length;
  const values = [current?.completed ?? count("completed"), current?.faults_injected ?? count("fault-injected"), current?.reclaimed ?? count("reclaimed"), current?.leaked ?? count("permit-lost")];
  ["completed","injected","reclaimed","leaked"].forEach((id,i) => $(id).textContent = current ? values[i] : "—");
  const capacity = current?.configuration?.slots ?? task.configuration.slots;
  if (events.length) {
    const slots = Array.from({length:capacity}, () => ({state:"available",job:null}));
    for (const event of events) {
      if (event.event === "granted") {
        const slot = slots.find(s => s.state === "available");
        if (slot) Object.assign(slot,{state:"owned",job:event.job});
      } else if (["released","reclaimed","permit-lost"].includes(event.event)) {
        const slot = slots.find(s => s.state === "owned" && s.job === event.job);
        if (slot) Object.assign(slot,{state:event.event === "permit-lost"?"lost":"available",job:null});
      }
    }
    $("pool").innerHTML = slots.map((slot,i)=>`<div class="slot ${slot.state}">Permit ${i+1}<small>${slot.state === "owned"?"Worker " + slot.job:slot.state === "lost"?"Unreturned":"Available"}</small></div>`).join("");
    $("pool-count").textContent = `${slots.filter(s=>s.state==="available").length} / ${capacity} available · reconstructed from events`;
    $("timeline").innerHTML = events.slice(-200).map(event=>`<div class="event"><time>${event.ms.toFixed(1)} ms</time><span class="worker">${event.job<0?"system":"worker " + event.job}</span><span class="${["fault-injected","permit-lost","resource-stalled","deadline"].includes(event.event)?"danger":["reclaimed","released"].includes(event.event)?"success":""}">${escapeHTML(labels[event.event] || event.event)}</span></div>`).join("");
    $("event-count").textContent = `${events.length} recorded events${events.length>200?" · showing latest 200":""}`;
  } else {
    $("pool").innerHTML = '<div class="empty-pool">Waiting for the native engine to record ownership.</div>';
    $("pool-count").textContent = "No recorded ownership yet";
    $("timeline").innerHTML = '<div class="empty-state"><b>Starting native workers…</b><p>Recorded events will appear as they become available.</p></div>';
    $("event-count").textContent = "Waiting for recorded events";
  }
  const checks = $("checks"); checks.hidden = current?.passed === undefined;
  if (!checks.hidden) checks.innerHTML = [["Capacity accounting",current.capacity_accounting_ok],["All slots restored",current.resources_restored],["Progress",current.progress_ok],["Within deadline",!current.timed_out]].map(([label,ok])=>`<span class="check ${ok?"":"fail"}">${ok?"✓":"!"} ${label}</span>`).join("");
}
function resultBadge(c) { return c.matches_expectation ? c.expected_failure?"Expected failure":"Checks passed":"Unexpected outcome"; }
function renderComparison(task) {
  $("comparison").hidden = task.kind !== "compare" || !task.cases.length;
  if ($("comparison").hidden) return;
  $("comparison-content").innerHTML = `<table><thead><tr><th>Policy</th><th>Outcome</th><th>Completed jobs</th><th>Lost slots</th><th>Restored slots</th><th>Wall time</th><th>Recovery delay</th></tr></thead><tbody>${task.cases.map(c=>`<tr><td><strong>${escapeHTML(c.policy)}</strong></td><td>${resultBadge(c)}</td><td>${c.completed}/${c.jobs}</td><td>${c.leaked}</td><td>${c.available_final}/${c.slots}</td><td>${number(c.wall_ms)} ms</td><td>${c.faults_injected && c.policy==="recover"?number(c.mean_recovery_ms)+" ms":"—"}</td></tr>`).join("")}</tbody></table>`;
}
function chart(rows, metric, title, unit) {
  if (!rows.length) return "";
  const width = 440, left = 145, right = 55, usable = width - left - right, line = 42, height = rows.length*line+22;
  const maximum = Math.max(...rows.map(r=>r.metrics[metric].max), .001);
  const graphics = rows.map((row,index)=>{
    const stats = row.metrics[metric], y = index*line+8;
    const scale = value=>left+value/maximum*usable;
    const titleText = `${row.condition}: median ${number(stats.median)} ${unit}; observed range ${number(stats.min)}–${number(stats.max)}; n=${row.n}`;
    return `<g><title>${escapeHTML(titleText)}</title><text class="chart-label" x="0" y="${y+14}">${escapeHTML(row.condition)}</text><rect x="${left}" y="${y}" height="21" width="${Math.max(stats.median/maximum*usable,1)}" rx="2" fill="${row.configuration.policy==="naive"?"#6486ad":"#158077"}"/><line x1="${scale(stats.min)}" x2="${scale(stats.max)}" y1="${y+10}" y2="${y+10}" stroke="#163645"/><line x1="${scale(stats.min)}" x2="${scale(stats.min)}" y1="${y+5}" y2="${y+16}" stroke="#163645"/><line x1="${scale(stats.max)}" x2="${scale(stats.max)}" y1="${y+5}" y2="${y+16}" stroke="#163645"/><text class="chart-number" x="${width-right+8}" y="${y+14}">${stats.median.toFixed(metric==="leaked"?0:2)}</text></g>`;
  }).join("");
  return `<section class="panel chart-panel"><h3 class="chart-title">${title}</h3><p class="hint">${unit} · median and observed range · hover for values</p><svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHTML(title)}">${graphics}</svg></section>`;
}
function renderAnalysis(task) {
  const summary = task.summary;
  $("analysis-runs").textContent = summary.runs;
  $("analysis-expected").textContent = summary.expected_outcomes;
  $("analysis-unexpected").textContent = summary.unexpected_outcomes;
  $("analysis-baseline").textContent = summary.baseline_failures;
  const rows = summary.conditions;
  const specs = [["Demand","wall_ms","Demand / completion time","ms"],["Concurrency","jobs_per_second","Concurrency / healthy throughput","jobs per second"],["Failure count","leaked","Worker failures / lost slots","processing slots"],["Crash checkpoint","mean_recovery_ms","Crash timing / recovery delay","ms"],["Exit monitoring","mean_recovery_ms","Monitoring / recovery delay","ms"],["Exit monitoring","supervisor_cpu_ms","Monitoring / supervisor CPU","ms"]];
  let charts = specs.map(([group,metric,title,unit])=>chart(rows.filter(r=>r.group===group),metric,title,unit)).join("");
  if (!charts && rows.length) charts = chart(rows,"wall_ms","Recorded runs / completion time","ms");
  $("charts").innerHTML = charts || '<section class="panel empty-state"><b>Waiting for completed measurements.</b><p>Charts will use the actual results of this task.</p></section>';
  $("summary-table").innerHTML = rows.length ? `<table><thead><tr><th>Experiment</th><th>Condition</th><th>Runs</th><th>Expected outcomes</th><th>Wall median (ms)</th><th>Recovery median (ms)</th><th>CPU median (ms)</th></tr></thead><tbody>${rows.map(row=>`<tr><td>${escapeHTML(row.group)}</td><td>${escapeHTML(row.condition)}</td><td>${row.n}</td><td>${row.expected}/${row.n}</td><td>${number(row.metrics.wall_ms.median)}</td><td>${row.configuration.policy==="recover" && row.configuration.victims?number(row.metrics.mean_recovery_ms.median):"—"}</td><td>${number(row.metrics.supervisor_cpu_ms.median)}</td></tr>`).join("")}</tbody></table>` : '<p class="hint">No completed runs yet.</p>';
  const names = {"evidence.zip":"Full evidence bundle (.zip)","results.csv":"Per-run data (.csv)","summary.csv":"Condition summaries (.csv)","analysis.json":"Analysis (.json)","report.html":"Offline trace report (.html)","analysis.html":"Offline analysis (.html)"};
  $("downloads").innerHTML = task.files.filter(name=>names[name] || name.endsWith(".svg")).map(name=>`<a href="/api/tasks/${task.id}/files/${name}" download>${escapeHTML(names[name] || PathLabel(name))}</a>`).join("");
}
function PathLabel(name) { return name.split("/").pop().replace(".svg", " figure (.svg)"); }
async function loadHistory() {
  const {tasks} = await api("/api/tasks");
  $("history-list").innerHTML = tasks.length ? tasks.map(task=>`<div class="history-item"><div><button data-task="${task.id}" ${busy?"disabled":""}>${escapeHTML(task.kind)} · ${escapeHTML(new Date(task.created_at).toLocaleString())}</button><p>${task.completed}/${task.total} runs · ${escapeHTML(task.id.slice(0,8))}</p></div><span class="pill ${task.state==="completed"?"good":task.state==="failed"?"bad":"neutral"}">${escapeHTML(task.state)}</span></div>`).join("") : '<div class="empty-state"><b>No saved runs yet.</b><p>Your experiments will be saved locally and remain available after a server restart.</p></div>';
  document.querySelectorAll("[data-task]").forEach(button=>button.onclick=async()=>{
    currentId=button.dataset.task; selectedCase=null; fullCases=null; alertMessage("");
    await refresh(); openTab(currentTask.kind==="suite"?"analysis":"experiment");
  });
}
document.querySelectorAll(".nav-button").forEach(button=>button.onclick=()=>openTab(button.dataset.tab));
$("configuration").onsubmit=event=>{event.preventDefault();start("single");};
$("compare").onclick=()=>start("compare");
$("suite").onclick=()=>start("suite");
$("repeats").oninput=()=>$("suite-count").textContent=`${21*Number($("repeats").value)} runs`;
$("cancel").onclick=async()=>{try{await api(`/api/tasks/${currentId}/cancel`,{});await refresh();}catch(error){alertMessage(error.message);}};
(async()=>{
  try {
    const bootstrap=await api("/api/bootstrap"); token=bootstrap.token;engineReady=bootstrap.engine_ready;
    $("connection").textContent=engineReady?"Native engine ready":"Native engine missing";
    $("connection").classList.toggle("ready",engineReady);
    $("suite-groups").innerHTML=[...new Set(bootstrap.conditions.map(c=>c.group))].map(group=>`<span>${escapeHTML(group)}</span>`).join("");
    $("figures-notice").textContent=bootstrap.figures_available?"PNG and SVG figures are exported with Matplotlib. The report bundle preserves their data and measurement context.":"Interactive charts and CSV/JSON exports are available. Install python3-matplotlib in Ubuntu to enable exported PNG/SVG figures.";
    setBusy(false);
    if (!engineReady) alertMessage("Build the native engine with make, then reload this page.");
    if (bootstrap.active) {currentId=bootstrap.active;await refresh();}
  } catch(error) {alertMessage(error.message);$("connection").textContent="Server unavailable";}
})();
