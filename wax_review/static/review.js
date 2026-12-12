"use strict";

// All SVG paths are local artwork. Agent-provided strings only enter text nodes.
function svgElement(tag, attributes) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attributes)) el.setAttribute(key, value);
  return el;
}
function icon(name) {
  const paths = {
    requests: "M4 5h16l2 9v5H2v-5z M2 13h6l2 3h4l2-3h6",
    identities: "M15 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0M3 20a8 7 0 0 1 16 0M18 5q5 3 0 6M20 14q3 2 3 5",
    routes: "M9 6a3 3 0 1 1-6 0 3 3 0 1 1 6 0M21 6a3 3 0 1 1-6 0 3 3 0 1 1 6 0M15 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0M6 9q0 6 6 6t6-6",
    exit: "M10 4H4v16h6M9 12h12m-5-5 5 5-5 5",
    back: "M20 12H4m7-7-7 7 7 7",
    next: "m9 6 6 6-6 6",
    clock: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
    search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6",
    copy: "M9 9h11v12H9zM5 15H3V3h12v2",
    check: "m5 12 5 5L20 6",
    cross: "M6 6l12 12M18 6 6 18",
    answer: "m3 3 19 9-19 9 3-9-3-9m3 9h16",
    terminal: "m4 5 7 7-7 7m9-1h7",
    agent: "M5 7h14q2 0 2 2v9q0 2-2 2H5q-2 0-2-2V9q0-2 2-2M12 7V3M10 3h4M8 12v3M16 12v3",
    approval: "m12 2 8 3v6q0 7-8 11-8-4-8-11V5zM8 12l3 3 5-6",
    question: "M4 3h16q2 0 2 2v11q0 2-2 2H9l-6 4v-4q-1 0-1-2V5q0-2 2-2M9 9a3 3 0 1 1 4 2l-1 1m0 3v-.2",
    alert: "M12 3 1 21h22zM12 10v4m0 3v.2",
    refresh: "M20 11a8 8 0 1 0-1 6m1-12v6h-6",
    link: "m10 14 4-4m-5 1-3 3a4 4 0 0 0 6 6l3-3m0-4 3-3a4 4 0 0 0-6-6L9 7",
  };
  const svg = svgElement("svg", {viewBox:"0 0 24 24", class:"icon", "aria-hidden":true});
  svg.append(svgElement("path", {d:paths[name]}));
  return svg;
}
function seal(large = false) {
  const art = svgElement("svg", {viewBox:"0 0 100 100", class:large ? "seal-art" : "mark", "aria-hidden":true});
  // A scalloped stamp edged with concentric engraved lines.
  for (let i = 0; i < (large ? 26 : 1); i++) {
    const points = [];
    for (let n = 0; n < 240; n++) {
      const theta = n * Math.PI / 120;
      const radius = 46 - i * 1.27 + (3.6 - i / 9) * Math.cos(theta * 12 + i * .25);
      points.push([50 + Math.cos(theta) * radius, 50 + Math.sin(theta) * radius].map(x => x.toFixed(2)).join(","));
    }
    art.append(svgElement("polygon", {points:points.join(" "), fill:i ? "none" : "currentColor",
      stroke:i ? "#ffc8a7" : "none", "stroke-width":.28}));
  }
  art.append(svgElement("path", {d: large ? "M37 50l9 9 17-19" : "M29 50l14 14 28-29", fill:"none",
    stroke:"white", "stroke-width":large ? 5 : 9, "stroke-linejoin":"round", "stroke-linecap":"round"}));
  return art;
}

function reference(id) {
  return "#" + id.slice(0, 8).toUpperCase();
}
function publicLabel(label, id) {
  return label || "Agent " + id.slice(0, 6).toUpperCase();
}
function shortTime(seconds) {
  const date = new Date(seconds * 1000);
  const today = new Date(performance.now() + serverOffset);
  const options = {hour:"numeric", minute:"2-digit"};
  if (date.toDateString() !== today.toDateString()) {
    options.month = "short";
    options.day = "numeric";
    if (date.getFullYear() !== today.getFullYear()) options.year = "numeric";
  }
  return date.toLocaleString(undefined, options);
}
function copyButton(label, value) {
  const copy = btn(icon("copy"), "quiet copy", async () => {
    try {
      await navigator.clipboard.writeText(value);
      tell(label + " copied.");
    } catch {
      const manual = node("pre", "detail-text", value);
      copy.replaceWith(manual);
      const range = new Range();
      range.selectNodeContents(manual);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      tell("Selected. Use your device’s copy command.");
    }
  });
  copy.setAttribute("aria-label", "Copy " + label.toLowerCase());
  copy.title = "Copy " + label.toLowerCase();
  return copy;
}

function timeLeft(r) {
  return Math.ceil(r.expires_at - (performance.now() + serverOffset) / 1000);
}
function countdown(r) {
  const clock = node("span", "countdown", icon("clock"), node("span"));
  clock.dataset.deadline = r.expires_at;
  clock.title = "Expires " + date(r.expires_at);
  return clock;
}
function tick(main) {
  const form = main.querySelector(".decision");
  for (const clock of main.querySelectorAll("[data-deadline]")) {
    const left = timeLeft({expires_at:Number(clock.dataset.deadline)});
    clock.classList.toggle("urgent", left <= 60);
    const label = left <= 0 ? "Time’s up" :
      Math.floor(left / 60) + ":" + String(left % 60).padStart(2, "0") + " left";
    if (clock.lastChild.textContent !== label) clock.lastChild.textContent = label;
    if (form && !form.hasAttribute("aria-busy")) {
      for (const button of form.querySelectorAll('button[type="submit"]')) button.disabled = left <= 0;
    }
  }
}

// Keep one cancellable long poll per visible view. Cursors belong to a single
// response so an old tab or late navigation can never acknowledge an unseen update.
function watchView(main, path, initial, onUpdate, error, state) {
  let cursor = cursors.get(initial);
  let timer, active;
  let stopped = false;
  const refresh = async () => {
    clearTimeout(timer);
    if (document.hidden || stopped || !main.isConnected || active) return;
    const controller = new AbortController();
    active = controller;
    const timeout = setTimeout(() => controller.abort(), 16000);
    let delay = 75;
    try {
      const next = await api(path, "GET", undefined, undefined, {signal:controller.signal, cursor});
      if (stopped || !main.isConnected || document.hidden) return;
      cursor = cursors.get(next);
      error.textContent = "";
      state.textContent = cursor ? "Live" : "Refreshing";
      state.classList.remove("offline");
      if (!cursor) delay = 1500;
      onUpdate(next);
      tick(main);
    } catch (reason) {
      if (stopped || !main.isConnected || document.hidden) return;
      cursor = null;
      state.textContent = "Reconnecting";
      state.classList.add("offline");
      error.textContent = "Updates paused. " + reason.message;
      delay = 2000;
    } finally {
      clearTimeout(timeout);
      active = null;
      if (!stopped && main.isConnected && !document.hidden) timer = setTimeout(refresh, delay);
    }
  };
  function visibility() {
    if (document.hidden) {
      clearTimeout(timer);
      active?.abort();
    } else {
      cursor = null;
      tick(main);
      refresh();
    }
  }
  tick(main);
  const interval = setInterval(() => tick(main), 500);
  document.addEventListener("visibilitychange", visibility);
  stopWatching = () => {
    stopped = true;
    clearInterval(interval);
    clearTimeout(timer);
    active?.abort();
    document.removeEventListener("visibilitychange", visibility);
    stopWatching = undefined;
  };
  refresh();
}

function requests(main, data) {
  const select = node("select", "filter", option("all", "All statuses"),
    ...["pending","approved","denied","answered","expired","cancelled"].map(s => option(s,cap(s))));
  select.value = filter;
  select.setAttribute("aria-label", "Filter requests by status");
  const search = input("search", false);
  search.value = queryText;
  search.placeholder = "Find a request, agent or #ID";
  search.setAttribute("aria-label", "Search requests");
  const rows = node("div", "queue");
  const count = node("span", "count");
  count.setAttribute("role","status");
  const state = node("span", "live", "Live");
  const error = errorBox();
  function populate() {
    const focus = document.activeElement.closest(".request-row")?.href;
    filter = select.value;
    queryText = search.value;
    const query = queryText.trim().toLowerCase();
    const visible = data.filter(r => (filter === "all" || r.status === filter) &&
      [r.title,r.agent_name,r.id,reference(r.id),publicLabel(r.chat_label,r.agent_id)]
        .some(text => text.toLowerCase().includes(query)));
    const pending = visible.filter(r => r.status === "pending").sort((a,b) => a.expires_at - b.expires_at);
    const closed = visible.filter(r => r.status !== "pending").sort((a,b) => b.decided_at - a.decided_at);
    count.textContent = pending.length + " pending";
    rows.replaceChildren();
    if (!visible.length) {
      const clear = btn("Clear filters", "", () => {search.value = ""; select.value = "all"; populate();});
      rows.append(data.length ? empty("No matching requests","Try another name, reference or status.", clear)
        : empty("No requests yet","New questions and approvals will appear here automatically.",
          me.role === "admin" && localLink("Create an agent credential", "/#identities", "button")));
    }
    for (const [section, records] of [["Waiting for review",pending],["Recently closed",closed]]) {
      if (!records.length) continue;
      rows.append(node("h2","queue-label",section));
      const list = node("div","panel request-list");
      for (const r of records) {
        const line = localLink("", "/r/" + encodeURIComponent(r.id), "request-row");
        const agent = publicLabel(r.chat_label,r.agent_id);
        const meta = [r.agent_name, agent !== r.agent_name && agent, reference(r.id),
          r.reviewer_name && "by " + r.reviewer_name, shortTime(r.decided_at ?? r.created_at)].filter(Boolean);
        const status = r.status === "pending" ? countdown(r) : badge(r.status);
        line.append(node("span","type-icon " + r.kind,icon(r.kind)),
          node("div","request-text",node("strong","",reviewText(r.title)),node("p","meta",reviewText(meta.join("  ·  ")))),
          status, icon("next"));
        list.append(line);
      }
      rows.append(list);
    }
    if (focus) Array.from(rows.querySelectorAll("a")).find(a => a.href === focus)?.focus({preventScroll:true});
    if (data.length === 100) rows.append(node("p","hint gap-top","Showing up to 100 requests. Older links still open their original request."));
    tick(main);
  }
  const reset = btn(icon("refresh"), "refresh", render);
  reset.title = "Refresh requests";
  reset.setAttribute("aria-label", reset.title);
  main.append(node("div","queue-title",node("h1","","Requests"),count,state),
    node("div","toolbar",node("label","search",icon("search"),search),select,reset),error,rows);
  if (me.role === "admin") main.append(receiptDownloads());
  select.addEventListener("change",populate);
  search.addEventListener("input",populate);
  populate();
  watchView(main,"requests",data,next => {
    if (!Array.isArray(next)) throw new Error("Invalid request list.");
    if (JSON.stringify(next) === JSON.stringify(data)) return;
    data = next;
    populate();
  },error,state);
}

// Format only the exact serialization produced by the native runner. Ambiguous
// JSON, mismatched commands and arbitrary free-form details stay fully visible.
function hookEvent(r) {
  const prefix = "Answer with a JSON array of strings, one answer per question in order.\n\n";
  const raw = r.detail.startsWith(prefix) ? r.detail.slice(prefix.length) : r.detail;
  try {
    const event = JSON.parse(raw);
    if (event?.hook_event_name !== "PermissionRequest" || !event.tool_input ||
        typeof event.tool_input !== "object" || Array.isArray(event.tool_input) ||
        typeof event.tool_name !== "string" || typeof event.cwd !== "string") return null;
    const canonical = JSON.stringify(event, null, 2).replace(/[^\x00-\x7e]/g,
      c => "\\u" + c.charCodeAt(0).toString(16).padStart(4,"0"));
    if (canonical !== raw) return null;
    if (r.kind === "question") {
      const qs = event.tool_input.questions;
      if (event.tool_name !== "AskUserQuestion" || !Array.isArray(qs) || !qs.length || qs.length > 4 ||
          !qs.every(q => typeof q?.question === "string" && q.question.trim()) ||
          (qs.length > 1) !== r.detail.startsWith(prefix)) return null;
    } else if (raw !== r.detail || !r.tool_command ||
      (event.tool_input.command ?? event.tool_name) !== r.tool_command) return null;
    return event;
  } catch {
    return null;
  }
}

function contextLine(label, value, code = false) {
  return node("div","context-line",node("h3","field-title",label),
    node(code ? "pre" : "p",code ? "detail-text" : "prose",reviewText(value)));
}
function detailContent(r, event) {
  const content = node("div","review-content");
  if (r.tool_command) {
    const label = event ? "Tool command · " + reviewText(event.tool_name) : "Tool command";
    const head = node("div","command-head",icon("terminal"),label,copyButton("Command",r.tool_command));
    content.append(node("div","command",head,node("pre","detail-text",reviewText(r.tool_command))));
  }
  if (!event) {
    if (r.detail) content.append(contextLine("Submitted by the agent",r.detail));
    else if (!r.tool_command && r.kind === "approval")
      content.append(node("p","tip","The agent provided only a title. Deny the request if you need more context."));
    return content;
  }
  const {tool_input, cwd, tool_name, hook_event_name, session_id, ...metadata} = event;
  const fields = {...tool_input};
  if (r.kind === "approval" && fields.command === r.tool_command) delete fields.command;
  if (typeof fields.description === "string" && fields.description.trim()) {
    content.append(contextLine("Agent’s description", fields.description));
    delete fields.description;
  }
  content.append(contextLine("Working directory", cwd, true));
  if (r.kind === "question") {
    if (r.status !== "pending" || me.role !== "reviewer") {
      let answers = null;
      if (r.status === "answered" && fields.questions.length > 1) {
        try {
          const values = JSON.parse(r.answer);
          if (Array.isArray(values) && values.length === fields.questions.length &&
              values.every(answer => typeof answer === "string")) answers = values;
        } catch { /* Preserve a nonstandard API reply verbatim. */ }
      }
      if (answers) {
        fields.questions.forEach((q, i) => content.append(contextLine(reviewText(q.question),answers[i])));
      } else {
        for (const q of fields.questions) content.append(contextLine("Question",q.question));
        if (r.status === "answered") content.append(contextLine("Answer",r.answer));
      }
    }
    delete fields.questions;
  }
  // Keep every additional tool parameter visible, including flags and file contents.
  for (const [key, value] of Object.entries(fields)) {
    const text = typeof value === "string" ? value : JSON.stringify(value,null,2);
    content.append(contextLine(cap(reviewText(key).replaceAll("_"," ")), text, true));
  }
  if (Object.keys(metadata).length)
    content.append(contextLine("Additional context",JSON.stringify(metadata,null,2),true));
  content.append(node("details","original",node("summary","","Original hook event"),
                      node("pre","detail-text",reviewText(r.detail))));
  return content;
}

function answerFields(form, event) {
  const questions = event?.tool_input.questions || [null];
  if (questions.length > 1) form.classList.add("multiple");
  const answers = questions.map((q,index) => {
    const area = node("textarea");
    area.maxLength = 8192;
    area.rows = questions.length > 1 ? 1 : 2;
    area.required = true;
    area.placeholder = "Type your response…";
    const name = q ? reviewText(q.question) : "Your answer";
    const label = field(questions.length > 1 ? (index+1) + ". " + name : name, area);
    const options = node("div","choices");
    if (Array.isArray(q?.options)) {
      for (const item of q.options) {
        if (!item || typeof item.label !== "string" || !item.label.trim()) continue;
        const choice = btn(reviewText(item.label),"choice",() => {
          if (q.multiSelect && area.value.trim()) area.value += ", " + item.label;
          else area.value = item.label;
          area.focus();
        });
        if (typeof item.description === "string" && item.description)
          choice.append(node("small","",reviewText(item.description)));
        options.append(choice);
      }
    }
    if (options.childElementCount) form.append(node("div","question-field",label,options));
    else form.append(label);
    return area;
  });
  return () => answers.map(area => area.value.trim());
}

function decisionForm(box, r, event) {
  const form = node("form","decision");
  const error = errorBox();
  const question = r.kind === "question";
  const answers = question ? answerFields(form,event) : () => [];
  const deny = btn("Deny","danger",null,"submit");
  deny.prepend(icon("cross"));
  deny.value = "denied";
  deny.formNoValidate = true;
  const accept = btn(question ? "Send answer" : "Approve once","primary",null,"submit");
  accept.prepend(icon(question ? "answer" : "check"));
  accept.value = question ? "answered" : "approved";
  const actions = node("div","decision-bar",
    node("span","action-hint",icon("approval"),question ? "Goes to the waiting agent" : "Only for this request"),
    deny,accept);
  form.append(error,actions);
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const decision = e.submitter?.value;
    if (!form.isConnected || !decision || form.hasAttribute("aria-busy") || timeLeft(r) <= 0) return;
    const replies = answers();
    if (decision === "answered" && replies.some(value => !value)) {
      error.textContent = "Answer every question before sending.";
      return;
    }
    const answer = decision !== "answered" ? "" :
      replies.length === 1 ? replies[0] : JSON.stringify(replies);
    if (answer.length > 8192) {
      error.textContent = "Please shorten your answers. The combined limit is 8,192 characters.";
      return;
    }
    form.setAttribute("aria-busy","true");
    accept.disabled = deny.disabled = true;
    error.textContent = "";
    try {
      const result = await api("requests/"+r.id+"/decision","POST",{decision,answer});
      if (!form.isConnected) return;
      if (result.id !== r.id || result.status !== decision) throw new Error("Could not confirm the decision.");
      showResult(box.closest("main"), result);
    } catch (problem) {
      if (!form.isConnected) return;
      if (problem.status === 409) {
        tell(problem.message + " Refreshing the request.");
        render();
        return;
      }
      error.textContent = problem.message;
    } finally {
      form.removeAttribute("aria-busy");
      accept.disabled = deny.disabled = timeLeft(r) <= 0;
    }
  });
  box.append(form);
}

function showResult(main, result) {
  stopWatching?.();
  main.replaceChildren();
  requestDetails(main,result);
  const outcome = main.querySelector(".outcome");
  if (outcome) {
    outcome.tabIndex = -1;
    outcome.focus({preventScroll:true});
    outcome.scrollIntoView({block:"nearest"});
  }
}

function requestDetails(main, r) {
  const pending = r.status === "pending";
  const question = r.kind === "question";
  const event = hookEvent(r);
  const state = node("span","live","Live");
  const error = errorBox();
  const back = localLink("All requests","/","back");
  back.prepend(icon("back"));
  const ref = node("span","ref",reference(r.id));
  ref.title = r.id;
  document.title = cap(r.status) + " " + reference(r.id) + " · wax-review";
  main.append(node("div","breadcrumb",back,node("span","slash","/"),ref,copyButton("Request ID",r.id),
    pending ? state : badge(r.status)),error);

  const label = publicLabel(r.chat_label,r.agent_id);
  const author = node("p","author",icon("agent"), node("strong","",reviewText(r.agent_name)),
    label !== r.agent_name && node("span","",label),node("span","",shortTime(r.created_at)));
  const kind = node("span","kind " + r.kind,icon(r.kind),question ? "Question" : "Approval request");
  const panel = node("section","panel review-panel",
    node("div","review-head",node("div","status-line",kind,pending ? countdown(r) : null),
      node("h1","detail-title",reviewText(r.title)),author));
  if (!pending) {
    const positive = ["approved","answered"].includes(r.status);
    const outcome = node("div","outcome " + r.status,icon(positive ? "check" : "cross"),
      node("div","",node("h2","",cap(r.status) + (r.reviewer_name ? " by " + reviewText(r.reviewer_name) : "")),
        node("p","meta",date(r.decided_at)),
        !event && r.status === "answered" && node("pre","detail-text",reviewText(r.answer))));
    outcome.setAttribute("role","status");
    panel.append(outcome);
  }
  const content = detailContent(r,event);
  if (content.childElementCount) panel.append(content);
  if (pending && me.role === "reviewer") decisionForm(panel,r,event);
  else if (pending) panel.append(node("p","tip","Waiting for a reviewer. Sign in with a reviewer credential to decide."));

  const deliveries = node("div","delivery-items");
  function showDeliveries(list) {
    deliveries.replaceChildren();
    for (const d of list) {
      const delivered = d.status === "delivered";
      const indicator = node("span","route-state " + d.status,
        delivered && icon("check"), cap(d.status));
      if (delivered) indicator.title = "The provider accepted this notice.";
      deliveries.append(node("div","delivery-item",node("span","",reviewText(d.route_name)),indicator));
    }
    if (!list.length) deliveries.append(node("p","meta","No chat routes for this request."));
  }
  showDeliveries(r.deliveries);
  const side = node("aside","panel aside",
    node("div","aside-block",node("h2","",icon("clock"),"Timing"),
      node("p","field-title","Requested"),node("p","meta",date(r.created_at)),
      node("p","field-title",pending ? "Expires" : "Closed"),node("p","meta",date(pending ? r.expires_at : r.decided_at))),
    node("div","aside-block",node("h2","",icon("routes"),"Delivery"),deliveries),
    node("div","aside-block",node("h3","field-title","Request ID"),node("p","request-id",r.id)));
  main.append(node("div","detail-grid",panel,side));
  if (pending || r.deliveries.some(d => d.status === "sending")) {
    watchView(main,"requests/"+r.id,r,updated => {
      if (["id","agent_id","agent_name","chat_label","kind","title","detail","tool_command","created_at","expires_at"]
            .some(field => r[field] !== updated[field])) {
        panel.querySelector(".decision")?.remove();
        throw new Error("Request contents changed. Reload to verify the action.");
      }
      if (updated.status === r.status) {
        showDeliveries(updated.deliveries);
        if (!pending && !updated.deliveries.some(d => d.status === "sending")) stopWatching?.();
        return;
      }
      showResult(main,updated);
    },error,state);
  }
}
