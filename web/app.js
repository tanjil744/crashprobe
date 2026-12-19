"use strict";
const $ = id => document.getElementById(id);
const terminal = new Set(["completed", "failed", "cancelled", "interrupted"]);
let token = "", currentTask = null, currentId = null, timer = null, busy = false;
let selectedCase = null, fullCases = null, engineReady = false;
const escapeHTML = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const number = value => Number.isFinite(value) ? value.toFixed(3) : "—";
const policyName = policy => policy === "recover" ? "Recovery on" : "Recovery off";
const taskName = kind => ({single:"Single experiment",compare:"Recovery comparison",suite:"Full comparison"}[kind] || kind);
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
  document.querySelectorAll(".nav-button").forEach(button => {
    const selected = button.dataset.tab === name;
    button.classList.toggle("selected", selected);
    if (selected) button.setAttribute("aria-current", "page"); else button.removeAttribute("aria-current");
  });
  window.scrollTo({top:0,behavior:"instant"});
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
  if (kind !== "suite" && !$("configuration").checkValidity()) {
    $("advanced-settings").open = true;
    $("configuration").reportValidity(); return;
  }
  if (kind === "suite" && !$("repeats").reportValidity()) return;
  alertMessage("");
  try {
    const data = await api("/api/tasks", {kind,configuration:configuration(),repeats:Number($("repeats").value)});
    currentId = data.id; selectedCase = null; fullCases = null;
    setBusy(true);
    if (kind === "suite") openTab("analysis");
    await refresh();
    $("task-status").scrollIntoView({behavior:"instant",block:"start"});
  } catch (error) { alertMessage(error.message); if (!currentTask || terminal.has(currentTask.state)) setBusy(false); }
}
async function refresh() {
  clearTimeout(timer);
  if (!currentId) return;
  try {
    const task = await api(`/api/tasks/${currentId}`);
    const justFinished = currentTask?.id === task.id && !terminal.has(currentTask.state) && terminal.has(task.state);
    currentTask = task;
    const running = !terminal.has(task.state);
    setBusy(running);
    renderTask(task);
    if (justFinished && task.kind !== "suite" && !$("experiment").hidden) $("execution-title").closest(".execution").scrollIntoView({behavior:"instant",block:"start"});
    if (running) timer = setTimeout(refresh, 250);
    else if (task.error) alertMessage(task.error);
  } catch (error) { alertMessage(error.message); timer = setTimeout(refresh, 1500); }
}
function renderTask(task) {
  const current = selectedCase === null ? task.current : (fullCases?.[selectedCase] || task.current);
  const status = $("run-status");
  $("task-status").hidden = false;
  let text = ({running:"Running",analysing:"Saving results",cancelling:"Stopping",cancelled:"Stopped",interrupted:"Interrupted"}[task.state] || task.state), style = "neutral";
  if (task.state === "completed") {
    if (task.summary.baseline_failures) { text = "Completed as expected"; style = "warn"; }
    else { text = "Checks passed"; style = "good"; }
  } else if (task.state === "failed") { text = "Needs attention"; style = "bad"; }
  status.className = `pill ${style} ${!terminal.has(task.state)?"running":""}`; status.textContent = text;
  $("run-description").textContent = `${taskName(task.kind)} · ${task.completed} of ${task.total} runs finished${task.state === "analysing"?" · preparing downloads":""}`;
  $("progress").max = task.total; $("progress").value = task.completed;
  renderExecution(current, task);
  renderComparison(task);
  renderAnalysis(task);
  const picker = $("case-picker");
  if (task.cases.length > 1) {
    picker.hidden = false;
    const previous = picker.querySelector("select")?.value;
    picker.innerHTML = `<label>Choose a run to inspect<select id="inspect-case"><option value="">${terminal.has(task.state)?"Most recent run":"Follow the live run"}</option>${task.cases.map((c,i)=>`<option value="${i}">${escapeHTML(conditionName(c))} · run ${c.repeat}</option>`).join("")}</select></label>`;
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
  const outcome = $("outcome-summary");
  outcome.className = "outcome-summary";
  if (task.state === "cancelled" || task.state === "interrupted") {
    outcome.textContent = "This experiment was stopped before it finished. Any completed runs are saved in History.";
  } else if (!current || current.passed === undefined) {
    outcome.textContent = current ? `${count("completed")} jobs have finished. Follow the available slots below while the experiment runs.` : "Starting the workers. Results will appear as the engine records them.";
  } else if (current.timed_out || current.internal_error || current.unexpected_worker_errors) {
    outcome.classList.add("bad");
    outcome.textContent = current.timed_out ? "This run reached its time limit. It needs investigation; a timeout does not prove that slots were lost." : "This run encountered an unexpected problem. Open the event log for the recorded evidence.";
  } else if (current.resource_stalled) {
    outcome.classList.add("warn");
    outcome.textContent = `All ${capacity} processing slots were lost. ${current.cancelled} pending jobs could not continue with recovery off.`;
  } else if (current.leaked) {
    outcome.classList.add("warn");
    outcome.textContent = `${current.completed} jobs finished, but ${current.leaked} processing slot(s) were never returned. Recovery was off.`;
  } else if (current.passed) {
    outcome.classList.add("good");
    outcome.textContent = current.faults_injected ? `${current.faults_injected} worker(s) crashed. Their slots were recovered, and ${current.completed} other jobs finished. All ${capacity} slots are available again.` : `All ${current.completed} jobs finished. No workers were deliberately crashed, and all ${capacity} processing slots are available.`;
  } else {
    outcome.classList.add("bad"); outcome.textContent = "Some checks did not pass. Review the checks and recorded events below.";
  }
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
    $("pool").innerHTML = slots.map((slot,i)=>`<div class="slot ${slot.state}">Slot ${i+1}<small>${slot.state === "owned"?"Worker " + slot.job:slot.state === "lost"?"Lost":"Available"}</small></div>`).join("");
    $("pool-count").textContent = `${slots.filter(s=>s.state==="available").length} of ${capacity} available`;
    $("timeline").innerHTML = events.slice(-200).map(event=>`<div class="event"><time>${event.ms.toFixed(1)} ms</time><span class="worker">${event.job<0?"system":"worker " + event.job}</span><span class="${["fault-injected","permit-lost","resource-stalled","deadline"].includes(event.event)?"danger":["reclaimed","released"].includes(event.event)?"success":""}">${escapeHTML(labels[event.event] || event.event)}</span></div>`).join("");
    $("event-count").textContent = `${events.length} recorded events${events.length>200?" · showing latest 200":""}`;
  } else {
    $("pool").innerHTML = '<div class="empty-pool">Waiting for the native engine to record ownership.</div>';
    $("pool-count").textContent = "Waiting for workers";
    $("timeline").innerHTML = '<div class="empty-state"><b>Starting native workers…</b><p>Recorded events will appear as they become available.</p></div>';
    $("event-count").textContent = "Waiting for recorded events";
  }
  const checks = $("checks"); checks.hidden = current?.passed === undefined;
  if (!checks.hidden) checks.innerHTML = [["Slot counts correct",current.capacity_accounting_ok],["All slots returned",current.resources_restored],["Remaining jobs finished",current.progress_ok],["Within time limit",!current.timed_out]].map(([label,ok])=>`<span class="check ${ok?"":"fail"}">${ok?"✓":"!"} ${label}</span>`).join("");
}
function resultBadge(c) { return c.matches_expectation ? c.expected_failure?"Expected problem demonstrated":"Checks passed":"Needs investigation"; }
function renderComparison(task) {
  $("comparison").hidden = task.kind !== "compare" || !task.cases.length;
  if ($("comparison").hidden) return;
  $("comparison-content").innerHTML = task.cases.map(c=>`<article class="policy-card ${c.policy==="recover"?"recovery":""}"><h3>${policyName(c.policy)}</h3><span class="pill ${c.matches_expectation?c.expected_failure?"warn":"good":"bad"}">${resultBadge(c)}</span><p>${c.resource_stalled?"No slots could be returned, so the pending jobs stopped.":c.leaked?"Jobs continued through the remaining slots, but some slots were lost.":c.passed?"All processing slots were returned after the run.":"Inspect the recorded events to understand this result."}</p><dl><dt>Jobs finished</dt><dd>${c.completed} of ${c.jobs}</dd><dt>Workers crashed</dt><dd>${c.faults_injected}</dd><dt>Slots lost</dt><dd>${c.leaked}</dd><dt>Slots available at the end</dt><dd>${c.available_final} of ${c.slots}</dd><dt>Total run time</dt><dd>${number(c.wall_ms)} ms</dd><dt>Average recovery delay</dt><dd>${c.faults_injected && c.policy==="recover"?number(c.mean_recovery_ms)+" ms":"—"}</dd></dl></article>`).join("");
}
function conditionName(row) {
  const config = row.configuration;
  if (row.group === "Failure count") return `${policyName(config.policy)} · ${config.victims} crash(es)`;
  if (["Policy comparison","Single experiment"].includes(row.group)) return policyName(config.policy);
  if (row.group === "Exit monitoring") return config.monitor === "event" ? "Exit notifications" : `Check every ${config.poll_ms} ms`;
  if (row.group === "Crash checkpoint") return config.fault === "after-acquire" ? "After taking a slot" : "Before returning a slot";
  return row.condition;
}
function chart(rows, metric, title, unit) {
  if (!rows.length) return "";
  const width = 500;
  const maximum = Math.max(...rows.map(r=>r.metrics[metric].max), .001);
  const graphics = rows.map(row=>{
    const stats = row.metrics[metric], scale = value => value/maximum*width;
    const titleText = `${conditionName(row)}: median ${number(stats.median)} ${unit}; range ${number(stats.min)}–${number(stats.max)}; ${row.n} repetitions`;
    return `<li class="bar-item"><div class="bar-label"><span>${escapeHTML(conditionName(row))}</span><strong>${stats.median.toFixed(metric==="leaked"?0:2)} ${unit}</strong></div><svg viewBox="0 0 ${width} 30" preserveAspectRatio="none" role="img" aria-label="${escapeHTML(titleText)}"><title>${escapeHTML(titleText)}</title><rect x="0" y="3" width="${width}" height="24" rx="4" fill="#eef3f4"/><rect x="0" y="3" height="24" width="${Math.max(scale(stats.median),1)}" rx="4" fill="${row.configuration.policy==="naive"?"#6486ad":"#158077"}"/><line x1="${scale(stats.min)}" x2="${scale(stats.max)}" y1="15" y2="15" stroke="#163645" stroke-width="2"/><line x1="${scale(stats.min)}" x2="${scale(stats.min)}" y1="8" y2="22" stroke="#163645" stroke-width="2"/><line x1="${scale(stats.max)}" x2="${scale(stats.max)}" y1="8" y2="22" stroke="#163645" stroke-width="2"/></svg><p class="bar-range">Range ${number(stats.min)}–${number(stats.max)} ${unit} · ${row.n} run(s)</p></li>`;
  }).join("");
  return `<section class="panel chart-panel"><h3 class="chart-title">${title}</h3><p class="hint">Median values. Black marks show the measured range.</p><ul class="bar-chart">${graphics}</ul></section>`;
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
  const names = {"evidence.zip":"Download everything (.zip)","results.csv":"Run measurements (.csv)","summary.csv":"Summary table (.csv)","analysis.json":"Analysis data (.json)","report.html":"Event report (.html)","analysis.html":"Results report (.html)"};
  const files = task.files.filter(name=>names[name] || name.endsWith(".svg")).sort((a,b)=>(a==="evidence.zip"?-1:b==="evidence.zip"?1:0));
  $("downloads").innerHTML = files.map(name=>`<a class="${name==="evidence.zip"?"bundle":""}" href="/api/tasks/${task.id}/files/${name}" download>${escapeHTML(names[name] || PathLabel(name))}</a>`).join("");
}
function PathLabel(name) { return name.split("/").pop().replace(".svg", " figure (.svg)"); }
async function loadHistory() {
  const {tasks} = await api("/api/tasks");
  $("history-list").innerHTML = tasks.length ? tasks.map(task=>`<div class="history-item"><div><button data-task="${task.id}" ${busy?"disabled":""}>${escapeHTML(taskName(task.kind))} · ${escapeHTML(new Date(task.created_at).toLocaleString())}</button><p>${task.completed} of ${task.total} runs finished</p></div><span class="pill ${task.state==="completed"?"good":task.state==="failed"?"bad":"neutral"}">${escapeHTML({completed:"Completed",failed:"Needs attention",cancelled:"Stopped",interrupted:"Interrupted",running:"Running",analysing:"Saving results",cancelling:"Stopping"}[task.state] || task.state)}</span></div>`).join("") : '<div class="empty-state"><b>No saved runs yet.</b><p>Your experiments will be saved locally and remain available after a server restart.</p></div>';
  document.querySelectorAll("[data-task]").forEach(button=>button.onclick=async()=>{
    currentId=button.dataset.task; selectedCase=null; fullCases=null; alertMessage("");
    await refresh(); openTab(currentTask.kind==="suite"?"analysis":"experiment");
  });
}
function updateScenario() {
  const config = configuration(), count = config.fault === "none" ? 0 : config.victims;
  $("scenario-help").textContent = count === 0 ? `Run all ${config.jobs} jobs without deliberately crashing a worker.` : `Run ${config.jobs} jobs with ${config.slots} slots, and try to crash ${count} worker(s). Compare what happens with recovery on and off.`;
  document.querySelectorAll("[data-preset]").forEach(button => {
    const wanted = {healthy:0,one:1,two:2}[button.dataset.preset];
    const selected = config.jobs === 6 && config.slots === 2 && count === wanted;
    button.classList.toggle("selected",selected); button.setAttribute("aria-pressed",String(selected));
  });
}
document.querySelectorAll("[data-preset]").forEach(button=>button.onclick=()=>{
  const victims = {healthy:0,one:1,two:2}[button.dataset.preset];
  for (const [key,value] of Object.entries({jobs:6,slots:2,victims,fault:victims?"after-acquire":"none",policy:"recover",monitor:"event",poll_ms:50,timeout:10000})) $(key).value=value;
  updateScenario(); alertMessage("");
});
$("configuration").addEventListener("input",updateScenario);
$("configuration").addEventListener("change",updateScenario);
document.querySelectorAll(".nav-button").forEach(button=>button.onclick=()=>openTab(button.dataset.tab));
$("configuration").onsubmit=event=>{event.preventDefault();start("single");};
$("compare").onclick=()=>start("compare");
$("suite").onclick=()=>start("suite");
$("view-results").onclick=()=>{
  if (currentTask?.kind === "suite") openTab("analysis");
  else { openTab("experiment"); $("execution-title").closest(".execution").scrollIntoView({behavior:"instant",block:"start"}); }
};
$("repeats").oninput=()=>$("suite-count").textContent=`${21*Number($("repeats").value)} runs`;
$("cancel").onclick=async()=>{try{await api(`/api/tasks/${currentId}/cancel`,{});await refresh();}catch(error){alertMessage(error.message);}};
(async()=>{
  try {
    const bootstrap=await api("/api/bootstrap"); token=bootstrap.token;engineReady=bootstrap.engine_ready;
    $("connection").textContent=engineReady?"Ready to run locally":"Engine unavailable";
    $("connection").classList.toggle("ready",engineReady);
    $("suite-groups").innerHTML=[...new Set(bootstrap.conditions.map(c=>c.group))].map(group=>`<span>${escapeHTML(group)}</span>`).join("");
    $("figures-notice").textContent=bootstrap.figures_available?"PNG and SVG figures are exported with Matplotlib. The report bundle preserves their data and measurement context.":"Interactive charts and CSV/JSON exports are available. Install python3-matplotlib in Ubuntu to enable exported PNG/SVG figures.";
    setBusy(false);
    updateScenario();
    if (!engineReady) alertMessage("Build the native engine with make, then reload this page.");
    if (bootstrap.active) {currentId=bootstrap.active;await refresh();}
  } catch(error) {alertMessage(error.message);$("connection").textContent="Server unavailable";}
})();
