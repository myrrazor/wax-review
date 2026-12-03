"use strict";

const app = document.getElementById("app");
const notice = document.getElementById("notice");
let me;
let navigation = 0;
let noticeTimer;
let filter = "all";
let issuedCredential = null;
let stopWatching;
const sessionChanges =
  typeof BroadcastChannel === "function"
    ? new BroadcastChannel("wax-review-login")
    : null;

const providers = {
  slack: {
    name: "Slack",
    icon: "#",
    help: "Enable Incoming Webhooks for your Slack app, add a webhook to your workspace, and choose the channel that should receive requests.",
    docs: "https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/",
  },
  teams: {
    name: "Microsoft Teams",
    icon: "T",
    help: "In the destination chat or channel, open Workflows and choose the template for posting to a chat or channel when a webhook request is received. Select Anyone for the trigger authentication, save, and copy the workflow URL. Keep that URL private.",
    docs: "https://support.microsoft.com/en-us/office/send-messages-in-teams-using-incoming-webhooks-323660ec-12ca-40b1-a1d3-a3df47e808c4",
  },
  discord: {
    name: "Discord",
    icon: "D",
    help: "Open Server Settings → Integrations → Webhooks, create a webhook, select the destination channel, and copy its URL.",
    docs: "https://support.discord.com/hc/en-us/articles/228383668-Intro-to-Webhooks",
  },
  googlechat: {
    name: "Google Chat",
    icon: "G",
    help: "Open the space menu, choose Apps & integrations → Add webhooks, create a webhook, and copy its URL.",
    docs: "https://developers.google.com/workspace/chat/quickstart/webhooks",
  },
};

function node(tag, className, ...children) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  el.append(
    ...children.filter(
      (child) => child !== undefined && child !== null && child !== false,
    ),
  );
  return el;
}
function btn(label, style, action, type = "button") {
  const button = node("button", "button " + style, label);
  button.type = type;
  if (action) button.addEventListener("click", action);
  return button;
}
function localLink(label, path, className) {
  const a = node("a", className, label);
  a.href = path;
  a.addEventListener("click", (event) => {
    if (
      event.button ||
      event.ctrlKey ||
      event.metaKey ||
      event.shiftKey ||
      event.altKey
    )
      return;
    event.preventDefault();
    go(path);
  });
  return a;
}
function tell(message) {
  clearTimeout(noticeTimer);
  notice.textContent = message;
  noticeTimer = setTimeout(() => {
    notice.textContent = "";
  }, 4200);
}
function errorBox() {
  const box = node("p", "error");
  box.setAttribute("role", "alert");
  return box;
}
function field(label, control, hint) {
  return node(
    "label",
    "field",
    node("span", "", label),
    control,
    hint && node("small", "hint", hint),
  );
}
function input(type, required = true) {
  const el = node("input");
  el.type = type;
  el.required = required;
  el.autocomplete = "off";
  return el;
}
function option(value, label) {
  const el = node("option", "", label);
  el.value = value;
  return el;
}
function onSubmit(form, submit, error, fn) {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (submit.disabled) return;
    submit.disabled = true;
    error.textContent = "";
    try {
      await fn();
    } catch (problem) {
      error.textContent = problem.message;
    } finally {
      submit.disabled = false;
    }
  });
}
async function api(path, method = "GET", body, loginKey) {
  const session = me;
  let response;
  try {
    response = await fetch("/api/" + path, {
      method,
      credentials: "same-origin",
      cache: "no-store",
      redirect: "error",
      headers: {
        ...(loginKey ? { Authorization: "Bearer " + loginKey } : {}),
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new Error(
      "wax-review could not be reached. Check the connection and try again.",
    );
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && me && me === session && !loginKey)
      clearSession("Your session ended. Enter your token to sign in again.");
    const problem = new Error(
      data.error || "Request failed (" + response.status + ").",
    );
    problem.status = response.status;
    throw problem;
  }
  return data;
}
function clearSession(message) {
  stopWatching?.();
  issuedCredential = null;
  me = null;
  ++navigation;
  login(message);
}
async function signOut() {
  try {
    await api("session", "DELETE");
    clearSession();
    sessionChanges?.postMessage("session-changed");
    tell("Signed out.");
  } catch (problem) {
    tell(problem.message);
  }
}
function go(path) {
  if (location.pathname + location.hash !== path)
    history.pushState(null, "", path);
  render();
}
function brand() {
  return node("div", "brand", node("span", "mark"), "wax-review");
}
function cap(word) {
  return word ? word[0].toUpperCase() + word.slice(1) : "Unknown";
}
function date(value) {
  if (value == null) return "—";
  const t = new Date(
    typeof value === "number" && value < 1e12 ? value * 1000 : value,
  );
  return Number.isNaN(t.valueOf())
    ? "—"
    : t.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "medium" });
}
function badge(status) {
  const known = [
    "pending",
    "approved",
    "denied",
    "answered",
    "expired",
    "sent",
    "failed",
    "delivered",
    "cancelled",
  ];
  return node(
    "span",
    "badge " + (known.includes(status) ? status : ""),
    cap(status),
  );
}
function heading(title, subtitle, extra) {
  return node(
    "div",
    "heading",
    node("div", "", node("h1", "", title), node("p", "lead", subtitle)),
    extra,
  );
}
function empty(title, body, extra) {
  return node(
    "div",
    "empty",
    node("h3", "", title),
    node("p", "muted", body),
    extra,
  );
}
function login(message) {
  document.title = "Sign in · wax-review";
  const control = input("password");
  control.autocomplete = "current-password";
  control.autocapitalize = "none";
  control.spellcheck = false;
  const error = errorBox();
  if (message) error.textContent = message;
  const submit = btn("Open workspace", "primary", null, "submit");
  const form = node(
    "form",
    "form",
    field(
      "Workspace token",
      control,
      "Use an administrator or reviewer token. Your browser stays signed in for up to eight hours.",
    ),
    error,
    submit,
  );
  onSubmit(form, submit, error, async () => {
    const candidate = control.value.trim();
    const identity = await api("session", "POST", undefined, candidate);
    if (!["admin", "reviewer"].includes(identity.role))
      throw new Error(
        "Agent credentials are for submitting requests. Sign in with a reviewer or administrator token.",
      );
    control.value = "";
    me = identity;
    sessionChanges?.postMessage("session-changed");
    render();
  });
  const deep = location.pathname.startsWith("/r/");
  app.replaceChildren(
    node(
      "main",
      "login",
      node(
        "div",
        "login-intro",
        brand(),
        node(
          "div",
          "login-copy",
          node("h1", "", "Review agent requests."),
          node(
            "p",
            "lead",
            "Send a request to team chat. Review the details here, then return a decision to the waiting agent.",
          ),
        ),
      ),
      node(
        "section",
        "login-main",
        node(
          "div",
          "",
          node("p", "eyebrow", "Workspace access"),
          node("h2", "", deep ? "Open this request" : "Sign in"),
          node(
            "p",
            "lead",
            deep
              ? "Use your reviewer token to open the request from chat."
              : "Enter your token to access this workspace.",
          ),
          form,
        ),
      ),
    ),
  );
  control.focus();
}
function layout(page) {
  const tabs = node("nav", "workspace");
  tabs.setAttribute("aria-label", "Workspace");
  const sections = [
    ["requests", "Requests"],
    ...(me.role === "admin"
      ? [
          ["routes", "Chat routes"],
          ["identities", "Access"],
        ]
      : []),
  ];
  for (const [key, label] of sections) {
    const a = localLink(label, key === "requests" ? "/" : "/#" + key, "tab");
    if (page === key) a.setAttribute("aria-current", "page");
    tabs.append(a);
  }
  const main = node("main", "workspace");
  app.replaceChildren(
    node(
      "header",
      "appbar",
      node(
        "div",
        "bar-inner",
        brand(),
        node(
          "div",
          "identity",
          node("span", "", me.name + " · " + cap(me.role)),
          btn("Sign out", "quiet", signOut),
        ),
      ),
    ),
    node("div", "tabs", tabs),
    main,
  );
  return main;
}
async function render() {
  stopWatching?.();
  if (!me) return login();
  const turn = ++navigation;
  const match = location.pathname.match(/^\/r\/([^/]+)\/?$/);
  const page =
    !match &&
    me.role === "admin" &&
    ["#routes", "#identities"].includes(location.hash)
      ? location.hash.slice(1)
      : "requests";
  if (page !== "identities") issuedCredential = null;
  const main = layout(page);
  const titles = {
    requests: "Requests",
    routes: "Chat routes",
    identities: "Access",
  };
  document.title =
    (match ? "Request details" : titles[page]) + " · wax-review";
  main.append(node("p", "muted", "Loading…"));
  try {
    const itemId = match && encodeURIComponent(decodeURIComponent(match[1]));
    const data = await api(itemId ? "requests/" + itemId : page);
    if (turn !== navigation) return;
    main.replaceChildren();
    if (itemId) {
      if (encodeURIComponent(data.id) !== itemId)
        throw new Error("The broker returned a different request. Refresh to try again.");
      requestDetails(main, data);
    } else if (page === "routes") routePage(main, data);
    else if (page === "identities") accessPage(main, data);
    else requests(main, data);
  } catch (problem) {
    if (turn !== navigation) return;
    main.replaceChildren(
      heading("Unable to open this view", problem.message),
      node(
        "div",
        "actions",
        btn("Try again", "", render),
        localLink("Back to requests", "/", "button"),
      ),
    );
  }
}

// Each view owns one poll. A delayed result from an old page must never
// replace the page currently being reviewed, including after back navigation.
function watchView(main, path, delay, onUpdate, status) {
  let stopped = false;
  let checking = false;
  let timer;
  const refresh = async () => {
    clearTimeout(timer);
    if (document.hidden || checking || stopped || !main.isConnected) return;
    checking = true;
    try {
      const result = await api(path);
      if (!stopped && main.isConnected) {
        status.textContent = "";
        onUpdate(result);
      }
    } catch (problem) {
      if (!stopped && main.isConnected)
        status.textContent = "Could not refresh the status. " + problem.message;
    } finally {
      checking = false;
      if (!stopped && main.isConnected && !document.hidden)
        timer = setTimeout(refresh, delay);
    }
  };
  timer = setTimeout(refresh, delay);
  document.addEventListener("visibilitychange", refresh);
  stopWatching = () => {
    stopped = true;
    stopWatching = undefined;
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", refresh);
  };
}

function requests(main, data) {
  const admin = me.role === "admin";
  const select = node(
    "select",
    "filter",
    option("all", "All statuses"),
    ...[
      "pending",
      "approved",
      "denied",
      "answered",
      "expired",
      "cancelled",
    ].map((s) => option(s, cap(s))),
  );
  select.value = filter;
  select.setAttribute("aria-label", "Filter requests by status");
  const rows = node("div");
  const populate = () => {
    filter = select.value;
    const visible = data.filter((r) => filter === "all" || r.status === filter);
    rows.replaceChildren();
    if (!visible.length) {
      rows.append(
        data.length
          ? empty(
              "No matching requests",
              "Choose another status to see more requests.",
            )
          : empty(
              "No requests yet",
              admin
                ? "Add a chat route and give your agent a credential. Its first request will appear here."
                : "New questions and approval requests will appear here when an agent asks for review.",
              admin && localLink("Set up a chat route", "/#routes", "button"),
            ),
      );
      return;
    }
    for (const r of visible)
      rows.append(
        node(
          "article",
          "row",
          node(
            "div",
            "",
            localLink(r.title, "/r/" + encodeURIComponent(r.id), "row-title"),
            node(
              "p",
              "meta",
              [
                r.agent_name,
                cap(r.kind),
                date(r.created_at),
                "#" + r.id.slice(0, 8),
              ].join(" · "),
            ),
          ),
          badge(r.status),
        ),
      );
  };
  select.addEventListener("change", populate);
  populate();
  const pendingLabel = () => data.filter((r) => r.status === "pending").length + " pending";
  const count = node("h2", "", pendingLabel());
  const connection = errorBox();
  main.append(
    heading(
      "Requests",
      admin
        ? "Follow questions and approval requests across the workspace."
        : "Review questions and proposed actions from agents in this workspace.",
      btn("Refresh", "", render),
    ),
    node(
      "section",
      "panel",
      node("div", "panel-head", count, select),
      connection,
      rows,
    ),
  );
  watchView(main, "requests", 8000, (updated) => {
    if (JSON.stringify(updated) === JSON.stringify(data)) return;
    data = updated;
    count.textContent = pendingLabel();
    populate();
  }, connection);
}
function requestDetails(main, r) {
  document.title = r.title + " · wax-review";
  main.append(
    localLink("← All requests", "/", "back"),
    node(
      "div",
      "heading",
      node(
        "div",
        "",
        node("p", "eyebrow", cap(r.kind) + " request"),
        node("h1", "detail-title", r.title),
        node(
          "p",
          "meta stat-line",
          "Requested by " + r.agent_name + " · " + date(r.created_at),
        ),
      ),
      badge(r.status),
    ),
  );
  const detail = node(
    "section",
    "panel",
    node("h2", "", "Request details"),
    node("p", "muted gap-top", "Submitted by the agent"),
    node("pre", "detail-text", r.detail || "No additional details provided."),
  );
  const review = node("div", "gap-top");
  if (r.status === "pending" && me.role === "reviewer") decisionForm(review, r);
  else if (r.status === "pending")
    review.append(
      node(
        "p",
        "tip",
        "Waiting for a reviewer. Sign in with a reviewer credential to submit a decision.",
      ),
    );
  else {
    review.append(
      node(
        "h3",
        "",
        cap(r.status) + (r.reviewer_name ? " by " + r.reviewer_name : ""),
      ),
    );
    if (r.answer) review.append(node("pre", "detail-text", r.answer));
  }
  detail.append(review);
  const aside = node(
    "aside",
    "panel aside",
    node("h3", "", "Expires"),
    node("p", "meta", date(r.expires_at)),
    node("h3", "", "Request ID"),
    node("p", "meta detail-title", r.id),
    node("h3", "", "Delivery"),
  );
  const deliveries = node("div");
  function showDeliveries(list) {
    deliveries.replaceChildren();
    if (!list?.length) {
      deliveries.append(node("p", "meta", "No delivery records."));
      return;
    }
    for (const d of list)
      deliveries.append(
        node("div", "row", node("span", "meta", d.route_name), badge(d.status)),
      );
  }
  showDeliveries(r.deliveries);
  const connection = errorBox();
  aside.append(deliveries, connection, btn("Refresh status", "", render));
  main.append(node("div", "detail-grid", detail, aside));
  if (r.status === "pending") {
    watchView(main, "requests/" + encodeURIComponent(r.id), 2500, (updated) => {
      if (updated.id !== r.id) throw new Error("Request ID mismatch.");
      if (updated.status === "pending") {
        // Keep the decision form and any unsent answer in place.
        showDeliveries(updated.deliveries);
        return;
      }
      stopWatching?.();
      main.replaceChildren();
      requestDetails(main, updated);
    }, connection);
  }
}
function decisionForm(box, r) {
  const form = node("form", "form");
  const error = errorBox();
  const answer = node("textarea");
  answer.maxLength = 8192;
  const question = r.kind === "question";
  if (question) {
    answer.required = true;
    form.append(
      field("Your answer", answer, "This text returns to the waiting agent."),
    );
  }
  const actions = node("div", "actions");
  const buttons = (
    question
      ? [
          ["Send answer", "answered", "primary"],
          ["Deny", "denied", "danger"],
        ]
      : [
          ["Approve once", "approved", "primary"],
          ["Deny", "denied", "danger"],
        ]
  ).map(([label, value, css]) => {
    const button = btn(label, css, null, "submit");
    button.value = value;
    button.formNoValidate = value === "denied";
    return button;
  });
  actions.append(...buttons);
  form.append(error, actions);
  let busy = false;
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const decision = e.submitter?.value;
    if (busy || !decision || !form.isConnected) return;
    if (decision === "answered" && !answer.value.trim()) {
      error.textContent = "Enter an answer before sending.";
      return;
    }
    busy = true;
    buttons.forEach((b) => (b.disabled = true));
    try {
      await api("requests/" + encodeURIComponent(r.id) + "/decision", "POST", {
        decision,
        answer: decision === "answered" ? answer.value.trim() : "",
      });
      if (!form.isConnected) return;
      tell("Decision recorded.");
      render();
    } catch (problem) {
      if (!form.isConnected) return;
      if (problem.status === 409) {
        tell("This request has closed. Showing its recorded outcome.");
        render();
        return;
      }
      error.textContent = problem.message;
    } finally {
      busy = false;
      buttons.forEach((b) => (b.disabled = false));
    }
  });
  box.append(form);
}
function removeControl(label, confirmLabel, endpoint) {
  const group = node("div", "actions");
  const error = errorBox();
  const initial = btn(label, "quiet danger", confirm);
  function reset() {
    group.replaceChildren(initial, error);
    error.textContent = "";
  }
  function confirm() {
    const cancel = btn("Cancel", "", reset);
    const yes = btn(confirmLabel, "danger", async () => {
      yes.disabled = true;
      cancel.disabled = true;
      try {
        await api(endpoint, "DELETE");
        if (!group.isConnected) return;
        tell("Workspace updated.");
        render();
      } catch (problem) {
        error.textContent = problem.message;
        yes.disabled = false;
        cancel.disabled = false;
      }
    });
    group.replaceChildren(cancel, yes, error);
    cancel.focus();
  }
  reset();
  return group;
}
function routePage(main, routes) {
  main.append(
    heading(
      "Chat routes",
      "Choose where agents send review links. Only a signed-in reviewer can answer a request.",
    ),
  );
  const existing = node(
    "section",
    "panel",
    node(
      "div",
      "panel-head",
      node("h2", "", "Connected routes"),
      node("span", "badge", String(routes.length)),
    ),
  );
  if (!routes.length)
    existing.append(
      empty(
        "No chat routes connected",
        "Choose a platform below to connect the first destination.",
      ),
    );
  for (const route of routes)
    existing.append(
      node(
        "div",
        "row",
        node(
          "div",
          "",
          node("h3", "row-title", route.name),
          node("p", "meta", providers[route.provider]?.name || route.provider),
        ),
        removeControl(
          "Remove",
          "Remove route",
          "routes/" + encodeURIComponent(route.id),
        ),
      ),
    );
  const picker = node("div", "quick-list");
  const editor = node("div");
  const panels = node(
    "section",
    "panel",
    node(
      "div",
      "panel-head",
      node(
        "div",
        "",
        node("h2", "", "Add a route"),
        node(
          "p",
          "muted",
          "Connect a webhook for the destination chat or channel.",
        ),
      ),
    ),
    picker,
    editor,
  );
  function openEditor(id, button) {
    for (const b of picker.children) {
      b.classList.toggle("selected", b === button);
      b.setAttribute("aria-expanded", String(b === button));
    }
    const p = providers[id];
    const docs = node("a", "", "Provider instructions ↗");
    docs.href = p.docs;
    docs.target = "_blank";
    docs.rel = "noopener noreferrer";
    const name = input("text");
    name.maxLength = 80;
    name.placeholder = "e.g. Platform reviews";
    const url = input("password");
    url.spellcheck = false;
    url.autocapitalize = "none";
    const error = errorBox();
    const submit = btn("Connect route", "primary", null, "submit");
    const cancel = btn("Cancel", "", () => {
      editor.replaceChildren();
      editor.className = "";
      button.classList.remove("selected");
      button.setAttribute("aria-expanded", "false");
      button.focus();
    });
    const form = node(
      "form",
      "form",
      field("Route name", name),
      field(
        "Webhook URL",
        url,
        "The URL must be an HTTPS webhook issued by " + p.name + ".",
      ),
      error,
      node("div", "actions", submit, cancel),
    );
    onSubmit(form, submit, error, async () => {
      await api("routes", "POST", {
        name: name.value.trim(),
        provider: id,
        url: url.value.trim(),
      });
      if (!form.isConnected) return;
      tell("Chat route connected.");
      render();
    });
    editor.className = "editor";
    editor.replaceChildren(
      node("h3", "", p.name + " setup"),
      node("p", "muted setup-note", p.help, " ", docs),
      form,
    );
    name.focus();
  }
  for (const [id, p] of Object.entries(providers)) {
    const button = node(
      "button",
      "provider",
      node("span", "provider-icon " + id, p.icon),
      p.name,
    );
    button.type = "button";
    button.setAttribute("aria-expanded", "false");
    button.addEventListener("click", () => openEditor(id, button));
    picker.append(button);
  }
  main.append(existing, panels);
}
function credentialCard() {
  const tokenText = node("pre", "one-time", issuedCredential.token);
  const fallback = node("p", "hint");
  const copy = btn("Copy token", "primary", async () => {
    try {
      await navigator.clipboard.writeText(tokenText.textContent);
      tell("Token copied.");
    } catch {
      const range = new Range();
      range.selectNodeContents(tokenText);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      fallback.textContent = "Token selected. Use your device’s copy command.";
    }
  });
  const next = node("div", "gap-top");
  if (issuedCredential.role === "agent") {
    next.append(
      node("h3", "", "Connect a coding agent"),
      node(
        "p",
        "muted",
        "On the agent machine, run the matching installer from the wax-review checkout or its installed Python environment.",
      ),
      node(
        "pre",
        "detail-text",
        "python -m wax_review install codex\npython -m wax_review install claude",
      ),
      node(
        "p",
        "muted",
        "When prompted, enter " +
          location.origin +
          " and the agent token. Restart the agent. In Codex, review and trust the hook in /hooks.",
      ),
    );
  } else {
    next.append(
      node(
        "p",
        "muted",
        "Give the token to the named reviewer. They can use it to sign in when they open a review link from chat.",
      ),
    );
  }
  return node(
    "section",
    "panel token-panel",
    node("h2", "", "Save the new token"),
    node(
      "p",
      "lead",
      "Share it privately with its owner. The token is shown only once.",
    ),
    tokenText,
    node(
      "div",
      "actions",
      copy,
      btn("Done", "", () => {
        issuedCredential = null;
        render();
      }),
    ),
    fallback,
    next,
  );
}
function accessPage(main, identities) {
  main.append(
    heading(
      "Access",
      "Give each agent and reviewer a separate credential to track who requested and decided each action.",
    ),
  );
  if (issuedCredential) main.append(credentialCard());
  const members = node(
    "section",
    "panel",
    node(
      "div",
      "panel-head",
      node("h2", "", "Workspace identities"),
      node("span", "badge", String(identities.length)),
    ),
  );
  if (!identities.length)
    members.append(
      empty(
        "No credentials issued",
        "Create an agent credential to submit requests, or a reviewer credential to answer them.",
      ),
    );
  for (const person of identities) {
    const signedIn = person.id === me.id;
    const control = signedIn
      ? null
      : removeControl(
          "Revoke",
          "Revoke credential",
          "identities/" + encodeURIComponent(person.id),
        );
    members.append(
      node(
        "div",
        "row",
        node(
          "div",
          "",
          node("h3", "row-title", person.name),
          node(
            "p",
            "meta",
            cap(person.role) + (signedIn ? " · signed in" : ""),
          ),
        ),
        control,
      ),
    );
  }
  const role = node(
    "select",
    "",
    option("agent", "Agent"),
    option("reviewer", "Reviewer"),
  );
  const name = input("text");
  name.maxLength = 80;
  name.placeholder = "e.g. Release reviewer";
  const error = errorBox();
  const issue = btn("Create credential", "primary", null, "submit");
  const form = node(
    "form",
    "form",
    field(
      "Role",
      role,
      "Agents submit requests. Reviewers can see and decide all requests in this workspace.",
    ),
    field("Name", name),
    error,
    node("div", "actions", issue),
  );
  onSubmit(form, issue, error, async () => {
    const selectedRole = role.value;
    const result = await api("identities", "POST", {
      role: selectedRole,
      name: name.value.trim(),
    });
    if (!form.isConnected) return;
    issuedCredential = { token: result.token, role: selectedRole };
    await render();
    window.scrollTo(0, 0);
  });
  main.append(
    members,
    node(
      "section",
      "panel",
      node("div", "panel-head", node("h2", "", "Create a credential")),
      form,
    ),
  );
}
if (sessionChanges)
  sessionChanges.onmessage = () => {
    stopWatching?.();
    issuedCredential = null;
    me = null;
    app.replaceChildren();
    start();
  };
window.addEventListener("popstate", render);
window.addEventListener("pageshow", (event) => {
  if (event.persisted) window.location.reload();
});
async function start() {
  const turn = ++navigation;
  try {
    const identity = await api("me");
    if (turn !== navigation) return;
    if (!["admin", "reviewer"].includes(identity.role)) {
      clearSession();
      return;
    }
    me = identity;
    render();
  } catch (problem) {
    if (turn !== navigation) return;
    clearSession(problem.status === 401 ? undefined : problem.message);
  }
}
start();
