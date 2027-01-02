import { profileSections } from "./profile.js";
import { label, languages } from "./labels.js";

import { eventControls } from "./evidence.js";
import { explorer } from "./tree.js";

const $ = (selector) => document.querySelector(selector);
const browserLanguage = navigator.language.slice(0, 2);
if (Object.hasOwn(languages, browserLanguage)) {
  document.documentElement.lang = browserLanguage;
  $("#keyLabel").textContent = label("key", browserLanguage);
  $("#login button").textContent = label("login", browserLanguage);
}
const view = $("#view");
const routes = [
  "home",
  "questions",
  "branches",
  "tree",
  "quality",
  "letters",
  "orders",
  "branchTasks",
  "fs",
  "activity",
  "ontology",
  "cases",
  "researchers",
];
const fields = ["birth_year", "birth_place", "death_year", "death_place", "parents", "source"];
const statuses = ["ai", "manual", "waiting", "unknown", "exhausted"];
const levels = ["hard", "soft", "info", "exceptions"];
const tones = ["#216052", "#974622", "#466489", "#81766c", "#634893"];
const colors = ["#f1f5f2", "#dbece3", "#c2e0d1", "#a5d4bd", "#82c3aa"];
const esc = (value) =>
  String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
let token,
  lang,
  report,
  current,
  pages = [],
  position = 0,
  actions = [],
  pendingBack = false,
  busy = false;
const t = (key) => esc(label(key, lang));
const n = (value) => (value == null ? "—" : value.toLocaleString(lang));
const time = (value) => new Date(value).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" });
function localDate(value) {
  const local = /^(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})$/.exec(value);
  const iso = local ? [local[3], local[2].padStart(2, "0"), local[1].padStart(2, "0")].join("-") : value;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return value;
  const day = new Date(iso + "T00:00:00Z");
  return Number.isFinite(day.getTime()) && day.toISOString().startsWith(iso)
    ? day.toLocaleDateString(lang, { dateStyle: "medium", timeZone: "UTC" })
    : value;
}
const hint = (text) => '<p class="caption">' + text + "</p>";
const empty = () => '<p class="empty">' + t("empty") + "</p>";
const pair = (a, b) => '<div class="pair">' + a + b + "</div>";
const arrow =
  '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m9 5 7 7-7 7"/></svg>';
const btn = (key, html, fn, cls = "link", attrs = "") =>
  '<button type="button" class="' +
  cls +
  '" data-action="' +
  esc(key) +
  '" data-idx="' +
  (actions.push(fn) - 1) +
  '" ' +
  attrs +
  ">" +
  html +
  "</button>";
const jump = (op, html = t(op), opts = {}, cls = "link", key = op, attrs = "") =>
  btn(key, html, () => go(op, opts), cls, attrs);
const head = (key, action = "") => '<div class="cap"><h2>' + t(key) + "</h2>" + action + "</div>";
const panel = (key, content, action) => "<section>" + head(key, action) + content + "</section>";
const option = (key, text, selected) =>
  '<option value="' + esc(key) + '" ' + (selected ? "selected" : "") + ">" + text + "</option>";
const dot = (tone) => '<i class="dot" style="--tone:' + tone + '"></i>';
function stat(key, text, value, fn, tone, active = false) {
  return btn(
    key,
    (tone ? dot(tone) : "") +
      "<b>" +
      text +
      '</b><span class="space"></span><strong>' +
      n(value) +
      "</strong>" +
      arrow,
    fn,
    "stat",
    'aria-pressed="' + active + '"',
  );
}
function entry(key, title, sub, tag, fn) {
  return btn(
    key,
    "<span><b>" +
      esc(title) +
      "</b><small>" +
      esc(sub) +
      '</small></span><span class="tag">' +
      esc(tag) +
      "</span>" +
      arrow,
    fn,
    "entry",
  );
}
function pager(total, field = "offset") {
  const offset = current[field] || 0;
  if (total == null) return hint(t("unavailable"));
  if (!total) return empty();
  if (total <= 12 && !offset) return "";
  const turn = (key, at, disabled) =>
    btn(
      key,
      t(key),
      () => {
        const next = { ...current, [field]: at };
        if (field === "offset" && ["letters", "orders", "branchTasks"].includes(current.op)) {
          delete next.value;
          next.history_offset = 0;
          next.chosen = false;
        }
        if (field === "offset" && ["questions", "person"].includes(current.op)) {
          delete next.question;
          next.history_offset = 0;
        }
        return navigate(next);
      },
      "secondary",
      disabled ? "disabled" : "",
    );
  return (
    '<div class="pagebar">' +
    turn("previous", Math.max(0, offset - 12), !offset) +
    "<span>" +
    n(offset + 1) +
    "–" +
    n(Math.min(offset + 12, total)) +
    " / " +
    n(total) +
    "</span>" +
    turn("next", offset + 12, offset + 12 >= total) +
    "</div>"
  );
}
const scope = () => current.scope || {};
function groupName(row) {
  if (["direct", "main", "outside", "unmatched"].includes(row.key)) return t(row.key);
  if (["line", "twig", "rest"].includes(row.kind) && row.label.includes(" / "))
    return esc(row.label.slice(0, row.label.lastIndexOf(" / "))) + " / " + t(row.kind);
  return esc(row.label);
}
function scopeBar() {
  if (!report.selection) return current.op === "question" ? "" : hint(t("project"));
  const selected = Object.entries(report.selection);
  const reset = () => navigate({ ...current, scope: {}, offset: 0 });
  return (
    '<div class="scope"><label>' +
    t("scope") +
    "</label>" +
    (selected.length
      ? selected
          .map(([dim, text]) =>
            btn(
              "clear-filter",
              groupName({ key: scope()[dim], label: text }) + " ×",
              () => {
                const copy = { ...scope() };
                delete copy[dim];
                return navigate({ ...current, scope: copy, offset: 0 });
              },
              "secondary",
            ),
          )
          .join("") + btn("clear", t("clear"), reset)
      : t("whole") + " " + jump("branches", t("choose") + arrow, { by: "branch" }, "link", "scope")) +
    '<span class="dim">' +
    n(report.size) +
    " / " +
    n(report.population) +
    " " +
    t("people") +
    "</span>" +
    (current.op === "branches" && scope().branch
      ? jump("tree", t("treeShow"), { scope: {}, filters: { branch: scope().branch } }, "link", "treeBranch")
      : "") +
    "</div>"
  );
}
function table() {
  const by = current.by || "connection",
    sort = current.sort || "people",
    desc = current.desc !== false;
  const cols = [
    "label",
    "people",
    "birth_year",
    "birth_place",
    "parents",
    "source",
    "flags",
    "open",
    "steps",
    "ai",
  ];
  const title = (k) => t(k === "ai" ? "ready" : k);
  const headers = cols
    .map(
      (k) =>
        '<th scope="col" ' +
        (k === sort ? 'aria-sort="' + (desc ? "descending" : "ascending") + '"' : "") +
        ">" +
        btn(
          "sort",
          title(k) + (k === sort ? (desc ? " ↓" : " ↑") : ""),
          () => navigate({ ...current, sort: k, desc: k === sort ? !desc : k !== "label", offset: 0 }),
          "",
        ) +
        "</th>",
    )
    .join("");
  const rows = report.groups.rows
    .map((row) => {
      const selected = { ...scope(), [by]: row.key };
      const cell = (k) => {
        const rate = fields.includes(k),
          value = row[k];
        const content = k === "label" ? groupName(row) : n(value) + (rate ? "%" : "");
        const style = rate
          ? 'class="val" style="--cell:' + colors[Math.min(4, Math.floor(value / 20))] + '"'
          : k === "flags" && value
            ? 'class="flag"'
            : "";
        const open = () => {
          if (k === "label") return navigate({ ...current, scope: selected, offset: 0 });
          if (k === "people") return go("people", { scope: selected });
          if (rate) return go("quality", { scope: selected, kind: "missing", value: k });
          if (k === "steps") return go("questions", { scope: selected, filters: { focus: "steps" } });
          if (k === "flags") return go("ontology", { scope: selected, value: "flags" });
          return go("questions", { scope: selected, filters: { status: k } });
        };
        return (
          "<td " +
          style +
          ">" +
          btn(
            "group-" + k,
            content,
            open,
            "",
            (k === "label" ? "" : 'tabindex="-1" ') +
              'aria-label="' +
              groupName(row) +
              ", " +
              title(k) +
              " " +
              content +
              '"',
          ) +
          "</td>"
        );
      };
      return "<tr>" + cols.map(cell).join("") + "</tr>";
    })
    .join("");
  const selector =
    '<select aria-label="' +
    t("label") +
    '" id="group">' +
    ["connection", "lineage", "branch"].map((k) => option(k, t(k), k === by)).join("") +
    "</select>";
  return (
    '<section class="analytics">' +
    head("compare", selector) +
    '<div class="scrollHint">' +
    t("scroll") +
    '</div><div class="tablewrap" role="region" aria-label="' +
    t("compare") +
    '" tabindex="0"><table><thead><tr>' +
    headers +
    "</tr></thead><tbody>" +
    rows +
    '</tbody></table></div><div class="legend"><span>' +
    t("legend") +
    '</span><span class="ramp">0% ' +
    colors.map((c) => '<i style="--cell:' + c + '"></i>').join("") +
    " 100%</span></div>" +
    hint((by === "connection" ? "" : t("overlap") + " ") + t("shared")) +
    pager(report.groups.total) +
    "</section>"
  );
}
function coverage(full = false) {
  const s = report.summary;
  const table = s.people
    ? '<div class="measures"><div class="measure"><span>' +
      t("field") +
      "</span><span></span><span>" +
      t("filled") +
      "</span><span>" +
      t("missing") +
      "</span></div>" +
      fields
        .map((key) => {
          const count = s.fields[key],
            pct = (100 * count) / s.people;
          return jump(
            "quality",
            "<span>" +
              t(key) +
              '</span><span class="track"><i style="width:' +
              pct +
              '%"></i></span><span>' +
              n(Math.round(pct * 10) / 10) +
              "%</span><span>" +
              n(s.people - count) +
              "</span>",
            { kind: "missing", value: key },
            "measure",
            "gap-" + key,
            'aria-pressed="' +
              (full &&
                key === (current.value || "birth_place") &&
                (!current.kind || current.kind === "missing")) +
              '"',
          );
        })
        .join("") +
      "</div>" +
      hint(t("blanks"))
    : hint(t("noPeople"));
  return panel("coverage", table, full ? "" : jump("quality", t("gaps") + arrow));
}
function checks(full = false) {
  const c = report.summary.ontology;
  let text = hint(
    t(c.status) +
      " · " +
      time(c.checked_at) +
      (c.population == null ? "" : " · " + n(c.population) + " " + t("people")),
  );
  if (c.missing?.length) text += hint(t("missingRules") + " · " + esc(c.missing.join(", ")));
  if (c.population != null)
    text +=
      levels
        .map((k, i) =>
          stat(
            k,
            t(k),
            c[k],
            () => go("ontology", { value: k }),
            ["#a13829", "#ae651c", "#456784", "#81766c"][i],
            current.value === k,
          ),
        )
        .join("") + hint(t("checkInfo"));
  else text += btn("retry", t("refresh"), refresh);
  if (full)
    text += details("details", {
      source_revision: c.source_revision,
      rule_version: c.rule_version,
      error: c.error,
    });
  return panel(
    "results",
    text + jump("quality", t("audit") + arrow, { kind: "audit" }),
    full ? "" : jump("ontology", t("rules") + arrow),
  );
}
function remaining() {
  const q = report.questions;
  const bar =
    '<div class="bar">' +
    statuses
      .map((k, i) => (q[k] ? '<span style="flex:' + q[k] + ";--tone:" + tones[i] + '"></span>' : ""))
      .join("") +
    "</div>";
  return panel(
    "remaining",
    bar +
      statuses
        .map((k, i) => stat(k, t(k), q[k], () => go("questions", { filters: { status: k } }), tones[i]))
        .join(""),
    jump("questions", n(q.open) + " " + t("open") + arrow, { filters: { status: "open" } }),
  );
}
const fsLabel = (k) => t({ missing: "missingId", conflict: "conflictId", unknown: "Unknown" }[k] || k);
function familySearch(full = false) {
  const f = report.fs;
  const keys = full
    ? ["eligible", "linked", "missing", "conflict", "read", "unread", "unknown"]
    : ["linked", "missing", "conflict", "read"];
  return panel(
    "fs",
    hint(
      n(f.eligible) +
        " " +
        t("eligible").toLocaleLowerCase(lang) +
        " · " +
        (f.last_sync ? t("last") + " " + esc(localDate(f.last_sync)) : t("noSync")),
    ) +
      keys
        .map((k) =>
          stat(
            "fs-" + k,
            fsLabel(k),
            f[k],
            () => go("fs", { value: k }),
            null,
            (current.value || "eligible") === k,
          ),
        )
        .join("") +
      hint(
        (f.files
          ? t("files") + " " + n(f.files) + " (" + f.channels.map(t).join(", ") + ")"
          : t(f.invalid ? "invalid" : "noFiles")) +
          " · " +
          t("remote"),
      ),
    full ? "" : jump("fs", t("details") + arrow),
  );
}
const actorName = (name) => (name === "Unknown" ? label(name, lang) : name);
function personName(name, status) {
  // A stale snapshot can still contain a lone "?". Keep uncertain spellings intact.
  const recorded = name?.trim() === "?" ? "" : esc(name?.trim());
  let note = "";
  if (status === "never_named") note = t("neverNamed");
  else if (!recorded) note = t("nameUnknown");
  else if (status === "unknown") note = t("givenUnknown");
  if (!note) return { text: recorded, html: recorded };
  return {
    text: [recorded, note].filter(Boolean).join(" "),
    html: (recorded ? "<span>" + recorded + "</span> " : "") + '<span class="name-status">' + note + "</span>",
  };
}
const personLink = (id, name, context = {}, key = "person") =>
  jump("person", personName(name).html, { value: id, ...context }, "link", key);
function birthDetail(person, date) {
  const outcome = person.birth_outcome;
  return outcome ? (date ? date + " · " : "") + '<span class="outcome">' + t(outcome) + "</span>" : date;
}
function linkedPeople(row, context = {}) {
  return (
    '<div class="action">' +
    (row.person_ids || [])
      .filter((id) => current.op !== "person" || id !== current.value)
      .map((id) => (report.names[id] ? personLink(id, report.names[id], context) + ev.icons(id) : esc(id)))
      .join("") +
    "</div>"
  );
}
const joinText = (values) => values.filter(Boolean).map(esc).join(" · ");
function questionRow(row) {
  const detail = joinText([
    localDate(row.date),
    actorName(row.actor),
    row.activity && label(row.activity.kind, lang),
    row.next_step || row.instruction || row.access_reason,
  ]);
  return card(
    jump("question", esc(row.title), { value: row.id }),
    detail,
    linkedPeople(row, { question: row.id }),
  );
}
const focusTabs = () =>
  '<div class="focusTabs">' +
  ["steps", "plan", "overdue", "conflicts"]
    .map((k) =>
      btn(
        "focus-" + k,
        t(k) + " · " + n(report.questions[k]),
        () => go(current.op, { filters: { focus: k } }),
        "",
        'aria-pressed="' + ((report.focus || current.filters?.focus) === k) + '"',
      ),
    )
    .join("") +
  "</div>";
function stepRow(r) {
  const names = r.person_ids.map((id) => report.names[id]).filter(Boolean);
  const primary = r.person_ids.find((id) => report.names[id]);
  const status = r.overdue
    ? "overdue"
    : ["replied", "send_now", "sent"].find((k) => r.plans.includes(k)) || r.plans[0] || r.engine_status;
  return btn(
    "step",
    "<span><b>" +
      esc(names[0] || label("unassigned", lang)) +
      "</b><small>" +
      esc(names.slice(1).join(", ") || r.branches?.join(", ") || primary) +
      '</small></span><span class="stepText">' +
      esc(r.next_step || r.title) +
      "<small>" +
      (r.next_step ? esc(r.title) : t("plan")) +
      '</small></span><span class="stepState"><strong class="' +
      (r.overdue ? "warning" : "") +
      '">' +
      t(!status || status === "open" || status === "otevreno" || status === "otevrene" ? "k_provereni" : status) +
      "</strong><small>" +
      (r.due
        ? t("due") + " " + esc(localDate(r.due))
        : r.date
          ? t("lastActivity") + " " + esc(localDate(r.date))
          : "") +
      '</small></span><span class="rank">' +
      t(r.priority || "unset") +
      "<small>" +
      t(r.status) +
      "</small></span>" +
      arrow,
    () => (primary ? go("person", { value: primary, question: r.id }) : go("question", { value: r.id })),
    "stepRow",
  );
}
function dashboard() {
  const s = report.summary,
    q = report.questions,
    c = s.ontology,
    m = report.mail;
  const totals =
    '<div class="totals">' +
    jump("people", "<b>" + n(s.people) + "</b> " + t("people").toLocaleLowerCase(lang)) +
    (Object.keys(scope()).length
      ? ""
      : "<span><b>" +
        n(s.events) +
        "</b>" +
        t("events") +
        "</span><span><b>" +
        n(s.records) +
        "</b>" +
        t("records") +
        "</span>") +
    jump("branches", n(s.unlinked) + " " + t("unlinked").toLocaleLowerCase(lang), { by: "branch" }) +
    "</div>";
  if (current.op === "branches")
    return (
      totals +
      table() +
      panel("eventCover", ev.coverage(report.coverage)) +
      pair(coverage(), checks()) +
      remaining()
    );
  const stepCount = jump(
    "questions",
    "<strong>" +
      n(q.steps) +
      " / " +
      n(q.open) +
      " " +
      t("withStep") +
      '</strong><span class="track"><i style="width:' +
      (q.open ? (100 * q.steps) / q.open : 0) +
      '%"></i></span><small>' +
      n(q.plan) +
      " " +
      t("plan").toLocaleLowerCase(lang) +
      "</small>",
    { filters: { focus: "steps" } },
    "metric",
  );
  const sent = new Intl.PluralRules(lang).select(m.sent || 0);
  const mail = jump(
    "letters",
    "<strong>" +
      n(m.sent || 0) +
      " " +
      t(sent === "one" ? "sentOne" : sent === "few" ? "sentFew" : "sentMail") +
      '</strong><small class="warning">' +
      n(m.overdue) +
      " " +
      t("overdue").toLocaleLowerCase(lang) +
      '</small><small class="wide">' +
      n(m.send_now || 0) +
      " " +
      t("send_now") +
      " · " +
      n(m.replied || 0) +
      " " +
      t("replied") +
      "</small>",
    { linked: true },
    "metric",
  );
  const check = jump(
    "ontology",
    "<strong>" +
      (s.flags == null ? t("unavailable") : t("ruleFindings") + " · " + n(s.flags)) +
      '</strong><small class="wide">' +
      n(c.affected) +
      " " +
      t("affected") +
      '</small><small class="warning">' +
      [
        s.flags == null ? "" : t("hard") + " · " + n(c.hard) + " · " + t("soft") + " · " + n(c.soft),
        c.status === "full" ? "" : t(c.status) + " " + esc(c.missing?.join(", ")),
      ]
        .filter(Boolean)
        .join(" · ") +
      "</small>",
    { value: "flags" },
    "metric",
  );
  const status = [...statuses, "stale", "access_reason"]
    .filter((k) => q[k])
    .map((k) =>
      jump(
        "questions",
        n(q[k]) + " " + t(k === "stale" ? "staleDecision" : k),
        { filters: statuses.includes(k) ? { status: k } : { focus: k } },
        "link",
        k,
      ),
    )
    .join(" · ");
  const review = jump("questions", t("worklist") + arrow, { filters: { focus: report.focus } });
  const steps =
    '<section class="nextSteps">' +
    head("openQuestions", review) +
    focusTabs() +
    '<div class="stepRow headings"><span>' +
    t("people") +
    "</span><span>" +
    t("next_step") +
    "</span><span>" +
    t("progress") +
    '</span><span class="rank">' +
    t("yourPriority") +
    "</span></div>" +
    (report.page.rows.map(stepRow).join("") || empty()) +
    "</section>";
  const groups = panel(
    "branchCoverage",
    hint(t("birth_year")) +
      report.branches
        .map((r) =>
          jump(
            "branches",
            "<span>" +
              groupName(r) +
              '</span><span class="track"><i style="width:' +
              r.birth_year +
              '%"></i></span><b>' +
              n(Math.round(r.birth_year)) +
              "%</b><small>/ " +
              n(r.people) +
              "</small>",
            { by: "branch", scope: { ...scope(), branch: r.key } },
            "measure",
          ),
        )
        .join("") +
      (report.branches.length ? "" : hint(t("noBranches"))),
    jump("branches", t("compare") + arrow, { by: "branch" }),
  );
  const recent = report.activity.rows.length
    ? panel(
        "latest",
        '<div class="recent">' + report.activity.rows.map(questionRow).join("") + "</div>",
        jump("activity", t("logLink") + arrow),
      )
    : "";
  return (
    totals +
    '<div class="metrics">' +
    stepCount +
    mail +
    check +
    '</div><div class="decisions">' +
    status +
    (q.unknown ? " " + t("manualReview") : "") +
    "</div>" +
    steps +
    pair(groups, familySearch()) +
    recent
  );
}

// Render arbitrary evidence as text, including nested records and free-form correspondence.
function evidence(value) {
  if (value == null) return "—";
  if (typeof value !== "object") return esc(value);
  if (Array.isArray(value)) return value.map((v) => "<div>" + evidence(v) + "</div>").join("");
  return (
    "<dl>" +
    Object.entries(value)
      .filter(([, v]) => v != null && v !== "" && (!Array.isArray(v) || v.length))
      .map(([k, v]) => "<dt>" + t(k).replaceAll("_", " ") + "</dt><dd>" + evidence(v) + "</dd>")
      .join("") +
    "</dl>"
  );
}
function details(key, value, open = false, total = value?.length) {
  return (
    (open ? "<details open><summary>" : "<details><summary>") +
    t(key) +
    (Array.isArray(value) ? " · " + n(total) : "") +
    "</summary>" +
    evidence(value) +
    "</details>"
  );
}
function cards(format) {
  return report.page.rows.map(format).join("") + pager(report.page.total);
}
function card(title, subtitle, content = "") {
  return '<article class="box"><h3>' + title + "</h3>" + hint(subtitle) + content + "</article>";
}
function searchForm(key = "search") {
  return (
    '<form class="filters" id="search"><input aria-label="' +
    t(key) +
    '" placeholder="' +
    t(key) +
    '" value="' +
    esc(current.filters?.search) +
    '" type="search"><button class="secondary">' +
    t("search") +
    "</button></form>"
  );
}
function profile(row, index) {
  const finding =
    current.kind === "missing" || current.op === "quality"
      ? label("missing", lang) + " · " + label(current.value || "birth_place", lang)
      : "";
  const name = personName(row.full_name, row.name_status);
  const peers = report.page.rows.filter(
    (p) => p.id !== row.id && personName(p.full_name, p.name_status).text === name.text,
  );
  const accessible = [name.text];
  if ((peers.length || row.birth_outcome) && row.birth_year) accessible.push(esc(row.birth_year));
  if (row.birth_outcome) accessible.push(t(row.birth_outcome));
  if (peers.some((p) => p.birth_year === row.birth_year && p.birth_outcome === row.birth_outcome))
    accessible.push(t("listPosition") + " " + n(index + 1));
  const meta = [
    esc(row.id),
    birthDetail(row, esc(row.birth_year)),
    joinText([row.birth_place, row.death_year, row.branches?.join(", ")]),
  ];
  const attrs = 'aria-label="' + accessible.join(", ") + '"';
  return card(
    jump("person", name.html, { value: row.id, finding }, "link", "person", attrs),
    meta.filter(Boolean).join(" · "),
    ev.icons(row.id),
  );
}
function detailRow(row, index) {
  const finding =
    row.message || row.group || (row.child ? row.child.full_name + " → " + row.parent.full_name : "");
  const context = {
    finding,
    logId: row.code === "incomplete_search" ? row.entity_ids?.[0] : "",
    rule: row.rule_id || row.code,
    explanation: row.explanation_chain,
  };
  if (row.person)
    return card(
      personLink(row.person.id, row.person.full_name, context) + ev.icons(row.person.id),
      esc(row.group),
      questionLinks(row.items.map((i) => i.id)) + details("details", row),
    );
  if (row.child)
    return card(
      personLink(row.child.id, row.child.full_name, context) +
        " → " +
        personLink(row.parent.id, row.parent.full_name, context) +
        ev.icons(row.child.id) +
        ev.icons(row.parent.id),
      t("direct") + " · " + n(row.ancestors_behind),
      details("details", row),
    );
  if (row.rule_id || row.code)
    return card(
      esc(row.message),
      t(row.level || (row.severity === "error" ? "hard" : row.severity)) +
        " · " +
        esc(row.rule_id || row.code),
      linkedPeople(row, context) + esc(row.exception_reason) + details("details", row),
    );
  return profile(row, index);
}
function chunk(key, total, kind = "history") {
  if (!total || total <= 12) return "";
  const at =
    key === "searches"
      ? report.searches.offset
      : current.filters?.[kind] === key
        ? current.history_offset || 0
        : 0;
  const turn = (k, to, off) =>
    btn(
      k,
      t(k),
      () =>
        navigate({
          ...current,
          history_offset: to,
          filters: { ...current.filters, history: "", section: "", log: "", [kind]: key },
        }),
      "secondary",
      off ? "disabled" : "",
    );
  return (
    '<div class="pagebar">' +
    turn("previous", Math.max(0, at - 12), !at) +
    n(at + 1) +
    "–" +
    n(Math.min(at + 12, total)) +
    " / " +
    n(total) +
    turn("next", at + 12, at + 12 >= total) +
    "</div>"
  );
}
function person() {
  const p = report.person,
    d = report.detail;
  profileView = profileSections({
    t,
    n,
    esc,
    btn,
    option,
    report,
    current,
    ev,
    joinText,
    localDate,
    hint,
    empty,
    details,
    chunk,
    request,
    navigate,
    run,
  });
  const date = (k) =>
    joinText([
      p[k + "_date"] || p[k + "_year"],
      p[k + "_year_end"],
      p[k + "_precision"] !== "year" && p[k + "_precision"],
      p[k + "_place"],
    ]);
  const meta = hint(
    [birthDetail(p, date("birth")), date("death"), p.memberships.map(groupName).join(", ")]
      .filter(Boolean)
      .join(" • "),
  );
  const path = report.connection.length
    ? `<details class="profilePath"><summary>${t(report.relation.relation)} · ${esc(report.root_name)} · ${t("familyCitations")} ${n(report.connection.filter((s) => s.cited).length)} / ${n(report.connection.length)}</summary>
  <ol>${report.connection.map((step) => `<li>${esc(step.name)} · ${t(step.role)} · ${t(step.cited ? "treeCited" : "treeUncited")}</li>`).join("")}</ol></details>`
    : hint(t(report.relation.relation));
  const origin = current.finding
    ? `<div class="finding"><h2>${current.logId ? t("historyWarning") : current.rule && lang !== "en" ? t("profileRule") : esc(current.finding)}</h2>${current.logId ? profileView.inspectSearch(current.logId) : ""}${current.rule ? details("historyTech", { rule: current.rule, finding: current.finding, explanation: current.explanation }) : ""}</div>`
    : "";
  const family = p.family_url
    ? '<a class="family secondary" rel="noopener noreferrer" referrerpolicy="no-referrer" target="_blank" href="' +
      esc(p.family_url) +
      '">' +
      t("family") +
      "</a>"
    : hint(t("noFamily"));
  const facts = [
    ["birth_year", date("birth")],
    ["death_year", date("death")],
    ["missing", p.missing.map(t).join(", ") || t("completeFields")],
    ["fs", report.sync ? fsLabel(report.sync.status) + " " + esc(report.sync.fs) : "—"],
  ]
    .map(([k, v]) => '<div class="fact"><b>' + t(k) + "</b><span>" + (v || "—") + "</span></div>")
    .join("");
  const issues = Object.entries(p.issues)
    .map(([k, list]) =>
      list.total === 0
        ? ""
        : "<details" +
          (current.filters?.section === k ? " open" : "") +
          "><summary>" +
          t(k) +
          " · " +
          n(list.total) +
          "</summary>" +
          (list.total == null
            ? hint(t("unavailable"))
            : list.rows
                .map((r) =>
                  card(
                    r.code === "incomplete_search"
                      ? t("historyWarning")
                      : esc(
                          r.group ||
                            (r.child
                              ? r.child.full_name + " → " + r.parent.full_name
                              : lang === "en"
                                ? r.message
                                : ""),
                        ) || t(k),
                    t(r.child ? "profileGap" : "profileRule"),
                    (r.code === "incomplete_search" ? profileView.inspectSearch(r.entity_ids?.[0]) : "") +
                      details("historyTech", r),
                  ),
                )
                .join("") + chunk(k, list.total, "section")) +
          "</details>",
    )
    .join("");
  const relatives = p.related
    .map(
      (
        r,
      ) => `<div class="fact">${personLink(r.id, r.name, {}, "relative")}<span>${joinText([r.year, label(r.role, lang), label(r.status, lang)])}
  <small>${t(r.confidence.length ? "treeCited" : "treeUncited")}${!r.confidence.length || r.status === "disputed" ? " · " + t("profileGap") : ""}</small></span></div>`,
    )
    .join("");
  const questions =
    report.page.rows
      .map((r) =>
        btn(
          "selectQuestion",
          esc(r.title) + " · " + t(r.status),
          () =>
            r.id === report.detail?.id
              ? $("#panel-checks .finding").scrollIntoView({ block: "nearest" })
              : navigate({ ...current, question: r.id, history_offset: 0 }),
          "choice",
          'aria-pressed="' + (d?.id === r.id) + '"',
        ),
      )
      .join("") + pager(report.page.total);
  const life =
    pair(
      panel("events", profileView.timeline()),
      panel("related", (relatives || empty()) + chunk("related", p.related_total, "section")),
    ) + panel("profileChecks", facts);
  const warning = report.searches.warning
    ? `<div class="finding">${t("historyWarning")} ${profileView.inspectSearch()}</div>`
    : "";
  const left = warning + (d ? questionFocus(d) : "") + issues;
  const right =
    (report.thread_count
      ? panel("threads", report.threads.map(threadJump).join("") + chunk("threads", report.thread_count))
      : "") +
    (d ? decisions(d) : "") +
    (report.page.total > 1 ? panel("personQuestions", questions) : "");
  return (
    '<div class="cap">' +
    meta +
    '<div class="action profileActions">' +
    jump("tree", t("treeShow"), { scope: {}, kind: "graph", value: p.id }, "secondary", "treeProfile") +
    family +
    "</div></div>" +
    (p.variants.length ? hint(t("profileNames") + " · " + joinText(p.variants)) : "") +
    path +
    ev.icons(p.id) +
    ev.legend() +
    origin +
    (current.question && d ? hint(esc(d.title) + " · " + esc(d.next_step)) : "") +
    profileView.tabs(
      life,
      pair("<div>" + left + "</div>", "<div>" + right + "</div>") + (d ? historyPanels(d) : ""),
    )
  );
}
function quality() {
  const s = report.summary,
    kind = current.kind || "missing",
    field = current.value || "birth_place";
  const definition = field.endsWith("year")
    ? "defYear"
    : field.endsWith("place")
      ? "defPlace"
      : field === "source"
        ? "defSource"
        : "defParents";
  const counts = ["weak_links", "line_ends", "audit"]
    .map((k) => stat(k, t(k), s[k], () => go("quality", { kind: k }), null, kind === k))
    .join("");
  const generations = s.generations
    .map(
      (g) =>
        '<div class="measure"><span>' +
        n(g.gen) +
        '</span><span class="track"><i style="width:' +
        (100 * g.known) / g.possible +
        '%"></i></span><span>' +
        n(g.known) +
        "</span><span>/ " +
        n(g.possible) +
        "</span></div>",
    )
    .join("");
  const summary =
    kind === "missing"
      ? hint(
          t(field) +
            " · " +
            t("filled") +
            " " +
            n(s.fields[field]) +
            " / " +
            n(s.people) +
            " · " +
            t(definition),
        )
      : "";
  return pair(
    "<div>" +
      coverage(true) +
      panel("quality", counts) +
      panel("generations", hint(t("positions")) + (generations || empty())) +
      "</div>",
    panel(kind, summary + cards(detailRow)),
  );
}
function ontology() {
  const rules = report.summary.ontology.rules || [];
  const selector = rules
    .map((r) =>
      stat(
        "rule",
        '<span class="rule">' + esc(r.rule_id) + "</span> · " + t(r.severity),
        r.count,
        () => go("ontology", { value: r.severity + ":" + r.rule_id }),
        null,
        current.value === r.severity + ":" + r.rule_id,
      ),
    )
    .join("");
  const value = current.value || "all";
  return pair(
    "<div>" + checks(true) + selector + "</div>",
    panel(
      "ontology",
      hint(value.split(":").map(t).join(" · ")) + cards(detailRow),
      jump("ontology", t("all")),
    ),
  );
}
function fs() {
  return pair(
    familySearch(true),
    panel(
      "fs",
      hint(fsLabel(current.value || "eligible")) +
        cards((row) =>
          card(
            personLink(row.id, row.name, { finding: "FamilySearch · " + label(row.status, lang) }),
            esc(row.id) + " · " + esc(row.fs || "—") + " · " + fsLabel(row.status),
            esc(row.channels.join(", ")),
          ),
        ),
    ),
  );
}
function questionLinks(ids) {
  return (
    '<div class="action">' +
    ids.map((id) => jump("question", t("question") + " " + esc(id) + arrow, { value: id })).join("") +
    "</div>"
  );
}
// The register and inbox share one reading pane. Only opaque navigation IDs enter history.
const stages = ["planned", "quoted", "progress", "complete"];
const stageName = (key) => t(key === "progress" ? "inProgress" : key);
const quote = (o) =>
  o.quote
    ? esc(
        new Intl.NumberFormat(lang, {
          style: "currency",
          currency: o.currency,
          minimumFractionDigits: 0,
          maximumFractionDigits: 4,
        }).format(o.quote),
      )
    : t("noQuote");
function counted(value, noun) {
  const form = new Intl.PluralRules(lang).select(value);
  return n(value) + " " + t((["one", "few"].includes(form) ? form : "many") + noun);
}
function branchPicker() {
  const text = report.selection?.branch;
  return btn(
    "branchPicker",
    text ? groupName({ key: scope().branch, label: text }) : t("allBranches"),
    () => editPrivate("branches"),
    "secondary",
  );
}
function statusLabel(text, key) {
  const urgent = ["overdue", "replied", "blocked", "manual"].includes(key);
  const tone = urgent
    ? tones[1]
    : ["waiting", "sent", "quoted", "planned"].includes(key)
      ? tones[2]
      : ["unknown", "archived", "closed", "unclear"].includes(key)
        ? tones[3]
        : tones[0];
  return '<b class="mailStatus' + (urgent ? " warning" : "") + '">' + dot(tone) + " " + text + "</b>";
}
const threadName = (r) => r.recipient || r.source || r.id;
const mailState = (r) => (r.overdue ? "overdue" : r.plan);
const mailLabel = (k) => t({ replied: "replyNeeded", closed: "filed", sent: "requestWait" }[k] || k);
const chip = (html, cls = "") => '<span class="stamp ' + cls + '">' + html + "</span>";
const orderJump = (id, html = t("orderRef") + " " + esc(id)) =>
  jump("orders", html, { value: id, scope: {}, chosen: true }, "stamp commission", "openOrder");
const threadJump = (r) =>
  r.missing
    ? hint(t("missing") + " · " + esc(r.id))
    : jump(
        "letters",
        esc(r.title || r.id) + " · " + mailLabel(mailState(r)) + arrow,
        { scope: {}, filters: { id: r.id }, chosen: true },
        "link threadLink",
        "openThread",
      );
const editAction = (action, key, fields, cls = "link") =>
  btn(key, t(key), () => organize(action, fields), cls);
function personChips(row) {
  return row.person_ids
    .map((id) =>
      Object.hasOwn(report.names, id)
        ? jump(
            "person",
            esc(report.names[id]),
            { value: id, finding: row.title || row.brief },
            "stamp name",
            "openPerson",
          )
        : chip(t("missing") + " · " + esc(id)),
    )
    .join("");
}
function orderQuestions(items) {
  return (
    head("linkedQuestions") +
    items
      .map((q) =>
        q.missing
          ? hint(t("missing") + " · " + esc(q.id))
          : jump("question", esc(q.title) + arrow, { value: q.id }, "link threadLink", "openQuestion"),
      )
      .join("")
  );
}
function inboxTabs(orders) {
  const f = current.filters || {},
    selected = orders ? f.stage || "active" : f.overdue ? "overdue" : f.plan || "all";
  const keys = orders
    ? ["active", ...stages, "archived"]
    : ["all", "replied", "overdue", "sent", "closed", "send_now", "blocked", "unclear"];
  return (
    '<div class="tabs">' +
    keys
      .filter((k) => k === selected || report.counts[k] || !["send_now", "blocked", "unclear"].includes(k))
      .map((k) =>
        btn(
          "show-" + k,
          (orders ? stageName(k) : mailLabel(k)) + " " + n(report.counts[k] || 0),
          () => {
            const filter = orders
              ? { stage: k }
              : k === "overdue"
                ? { overdue: "yes" }
                : k === "all"
                  ? {}
                  : { plan: k };
            return go(current.op, { linked: current.linked, filters: { ...filter, search: f.search } });
          },
          "",
          'aria-pressed="' + (k === selected) + '"',
        ),
      )
      .join("") +
    "</div>"
  );
}
function readRow(r, orders) {
  const active = report.selected?.id === r.id;
  const tag = orders ? stageName(r.archived ? "archived" : r.stage) : mailLabel(mailState(r));
  const top = orders ? esc(r.id) + " · " + (esc(r.provider) || t("undecided")) : esc(threadName(r));
  const side = orders ? quote(r) : esc(localDate(r.date));
  const desc = orders
    ? (r.due ? t("due") + " " + esc(localDate(r.due)) : t("noDate")) +
      " · " +
      t("threads") +
      " " +
      n(r.thread_count)
    : esc(r.preview);
  const names = r.person_ids || [];
  const tags = orders
    ? chip(counted(r.question_count, "Question"))
    : (names.length
        ? chip(esc(report.names[names[0]] || names[0]), "name") +
          (names.length > 1 ? " +" + (names.length - 1) : "")
        : "") + (r.order ? chip(t("orderRef") + " " + esc(r.order), "commission") : "");
  return btn(
    "readRow",
    '<span class="rowTop"><b>' +
      top +
      "</b><small>" +
      side +
      "</small></span><strong>" +
      esc(orders ? r.brief : r.title) +
      '</strong><span class="excerpt">' +
      desc +
      '</span><span class="tags">' +
      statusLabel(tag, orders ? (r.archived ? "archived" : r.stage) : mailState(r)) +
      tags +
      "</span>",
    async () => {
      await navigate({ ...current, value: r.id, chosen: true, history_offset: 0 });
      $(".reader")?.focus({ preventScroll: true });
      if (matchMedia("(max-width: 720px)").matches) window.scrollTo(0, 0);
    },
    "readRow",
    'aria-pressed="' + active + '"',
  );
}
function threadDetail(r) {
  const step = r.questions.map((q) => q.next_step).filter(Boolean);
  const records = r.events.rows
    .map((e, i) => {
      const text = e.text || e.note || e.summary;
      const from =
        e.kind === "odeslani" || e.kind === "sent" || e.kind === "koncept" || e.kind === "draft"
          ? t("senderYou")
          : e.kind === "odpoved" || e.kind === "reply"
            ? esc(threadName(r))
            : esc(e.actor);
      return (
        "<details " +
        (i === 0 ? "open" : "") +
        "><summary>" +
        [from, t(e.kind), esc(localDate(e.date))].filter(Boolean).join(" · ") +
        "</summary>" +
        (text
          ? '<p class="letterText">' +
            (e.summary && !e.text && !e.note ? t("summary") + " · " : "") +
            esc(text) +
            "</p>"
          : hint(t("noText"))) +
        "</details>"
      );
    })
    .join("");
  return (
    statusLabel(mailLabel(mailState(r)), mailState(r)) +
    "<h2>" +
    esc(r.title) +
    "</h2>" +
    hint(
      joinText([
        threadName(r),
        r.channel?.kind && label(r.channel.kind, lang),
        r.plan === "closed" || r.plan === "unclear" ? label(r.status, lang) : "",
        r.due && label("due", lang) + " " + localDate(r.due),
      ]),
    ) +
    '<div class="tags">' +
    personChips(r) +
    (r.order ? orderJump(r.order) : "") +
    "</div>" +
    '<div class="action">' +
    btn("editPeople", t("editPeople"), () => editPrivate("people", r)) +
    btn("chooseOrder", t(r.order ? "changeOrder" : "linkOrder"), () => editPrivate("orders", r)) +
    "</div>" +
    (r.blocked_by?.length ? hint(t("waitsFor") + " · " + esc(r.blocked_by.join(", "))) : "") +
    r.warnings.map((w) => '<p class="warning">' + esc(w) + "</p>").join("") +
    (r.note ? hint(esc(r.note)) : "") +
    '<div class="thread">' +
    (records || hint(t("noText"))) +
    (r.events.total ? pager(r.events.total, "history_offset") : "") +
    "</div>" +
    '<div class="nextAction"><b>' +
    t("next_step") +
    "</b>" +
    ([...new Set(step)].map((s) => "<p>" + esc(s) + "</p>").join("") || hint(t("plan"))) +
    (r.commission
      ? orderJump(r.order, t("openOrder") + " " + esc(r.order) + " · " + quote(r.commission) + arrow)
      : btn("planOrder", t("planOrder"), () => editPrivate("new", r), "primary")) +
    "</div>" +
    orderQuestions(r.questions) +
    (r.events.total ? details("trackerRecord", r.events.rows) : "")
  );
}
function orderDetail(o) {
  return (
    '<div class="rowTop">' +
    statusLabel(stageName(o.archived ? "archived" : o.stage), o.archived ? "archived" : o.stage) +
    esc(o.id) +
    "</div><h2>" +
    esc(o.brief) +
    "</h2>" +
    hint(esc(o.provider) || t("undecided")) +
    '<div class="orderFacts"><div><small>' +
    t("quote") +
    "</small>" +
    quote(o) +
    "</div><div><small>" +
    t("due") +
    "</small>" +
    (esc(localDate(o.due)) || t("noDate")) +
    "</div></div>" +
    '<div class="tags">' +
    personChips(o) +
    '</div><div class="action">' +
    btn("editOrder", t("editOrder"), () => editPrivate("edit", o), "primary") +
    editAction(o.archived ? "restore" : "archive", o.archived ? "restoreOrder" : "archiveOrder", {
      id: o.id,
    }) +
    (o.archived
      ? o.thread_count
        ? hint(t("unlinkFirst"))
        : editAction("remove", "remove", { id: o.id })
      : "") +
    "</div>" +
    orderQuestions(o.items) +
    head("threads") +
    (o.threads
      .map(
        (r) =>
          '<div class="action">' + threadJump(r) + editAction("link", "unlink", { thread: r.id }) + "</div>",
      )
      .join("") || hint(t("noThreads"))) +
    chunk("threads", o.thread_count) +
    (!o.archived ? btn("linkMail", t("linkMail"), () => editPrivate("threads", o)) : "") +
    head("result") +
    '<p class="letterText">' +
    (esc(o.result) || t("noResult")) +
    "</p>"
  );
}
function readingPane() {
  const orders = current.op === "orders",
    r = report.selected;
  const top =
    '<div class="action">' +
    searchForm(orders ? "searchOrders" : "searchMail") +
    (orders
      ? btn("newOrder", "+ " + t("newOrder"), () => editPrivate("new"), "primary")
      : branchPicker() +
        (current.linked || current.filters?.id ? jump("letters", t("allMail"), { scope: {} }) : "")) +
    "</div>";
  return (
    '<div class="reading ' +
    (current.chosen && r ? "picked" : "") +
    '"><div class="mailTools">' +
    top +
    inboxTabs(orders) +
    '</div><div class="pane">' +
    "<aside>" +
    report.page.rows.map((row) => readRow(row, orders)).join("") +
    pager(report.page.total) +
    "</aside>" +
    (r
      ? '<article class="reader" tabindex="-1">' +
        btn(
          "backList",
          "← " + t(current.op),
          () => navigate({ ...current, chosen: false }, "replace"),
          "link backList",
        ) +
        (orders ? orderDetail(r) : threadDetail(r)) +
        "</article>"
      : "") +
    "</div></div>"
  );
}

// Edits stay local until Save. The version belongs to the form, including across a refresh.
let draftEditor = null;
function editPrivate(kind, source = {}) {
  const chosen =
    kind === "people"
      ? source.labels.map((id) => [id, report.names[id] || id])
      : (kind === "edit" ? source.items : source.questions || []).map((q) => [q.id, q.title || q.id]);
  draftEditor = { kind, source, chosen: new Map(chosen), revision: report.order_revision };
  const editor = document.createElement("div");
  editor.id = "privateEditor";
  const picker = kind === "edit" || kind === "new" ? "questions" : kind;
  const field = (k, value = "", type = "text", attrs = "") =>
    "<label>" +
    t(k) +
    (type === "textarea"
      ? '<textarea name="' + k + '" ' + attrs + ">" + esc(value) + "</textarea>"
      : '<input type="' + type + '" name="' + k + '" value="' + esc(value) + '" ' + attrs + ">") +
    "</label>";
  const orderForm = picker === "questions",
    existing = kind === "edit";
  const title =
    kind === "branches"
      ? "branch"
      : existing
        ? "editOrder"
        : orderForm
          ? "planOrder"
          : kind === "people"
            ? "editPeople"
            : kind === "orders"
              ? "linkOrder"
              : "linkMail";
  editor.innerHTML =
    '<form id="privateForm"><div class="cap"><h2 tabindex="-1">' +
    t(title) +
    "</h2>" +
    btn("cancel", t("cancel"), cancelEdit) +
    "</div>" +
    (orderForm
      ? hint(t("draftOnly")) +
        field("brief", source.brief || source.title, "textarea", 'required maxlength="1000"') +
        field("provider", source.provider || source.recipient, "text", 'maxlength="200"') +
        '<div class="orderFields">' +
        field("quote", source.quote, "text", 'inputmode="decimal" pattern="[0-9]+([.,][0-9]{1,4})?"') +
        field("currency", source.currency || "EUR", "text", 'required pattern="[a-zA-Z]{3}" maxlength="3"') +
        field("due", source.due && existing ? source.due : "", "date") +
        "</div>" +
        "<label>" +
        t("stage") +
        '<select name="stage">' +
        stages.map((k) => option(k, stageName(k), source.stage === k)).join("") +
        "</select></label>"
      : hint(esc(source.title || source.brief))) +
    (kind === "people" && source.inherited.length
      ? hint(t("inherited") + " · " + joinText(source.inherited.map((id) => report.names[id] || id)))
      : "") +
    (kind === "orders" && source.order ? editAction("link", "unlink", { thread: source.id }) : "") +
    '<fieldset class="picker"><legend>' +
    t(picker === "questions" ? "linkedQuestions" : picker === "people" ? "labels" : picker) +
    '</legend><div class="chosenLinks"></div><div class="action"><input type="search" aria-label="' +
    t("search") +
    '" placeholder="' +
    t("search") +
    '">' +
    btn("findLinks", t("search"), () => findLinks(0), "secondary") +
    '</div><div class="matches"></div></fieldset>' +
    (orderForm ? field("result", source.result, "textarea", 'maxlength="10000"') : "") +
    (orderForm || kind === "people"
      ? '<button class="primary" data-action="' +
        (orderForm ? "saveOrder" : "savePeople") +
        '">' +
        t(orderForm ? "saveOrder" : "savePeople") +
        "</button>"
      : "") +
    '<div class="editError" role="alert"></div></form>';
  view.replaceChildren(editor);
  editor.querySelector("h2").focus();
  editor.querySelector("input[type=search]").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      run(() => findLinks(0));
    }
  });
  renderChosen();
  return findLinks(0);
}
function cancelEdit() {
  draftEditor = null;
  draw();
}
function renderChosen() {
  const selected = draftEditor.chosen;
  $(".chosenLinks").innerHTML = Array.from(selected, ([key, title]) =>
    btn(
      "unselect",
      esc(title) + " ×",
      () => {
        selected.delete(key);
        renderChosen();
        for (const input of document.querySelectorAll(".matches input"))
          if (input.value === key) input.checked = false;
      },
      "stamp name",
    ),
  ).join("");
}
async function findLinks(offset) {
  const { kind, source, chosen } = draftEditor;
  const picker = kind === "edit" || kind === "new" ? "questions" : kind;
  const page = await request("/api", { op: "pick", kind: picker, value: $(".picker input").value, offset });
  const results = $(".matches");
  results.innerHTML =
    page.rows
      .map((r) => {
        const text = joinText([
          r.title || r.brief,
          r.id,
          r.year,
          r.branches?.join(", "),
          r.provider,
          r.recipient,
        ]);
        if (picker === "branches")
          return btn(
            "chooseBranch",
            groupName({ key: r.id, label: r.title }),
            () =>
              go(current.op, {
                linked: current.op === "letters",
                scope: { branch: r.id },
                filters: current.filters,
              }),
            "link threadLink",
          );
        if (picker === "questions" || picker === "people")
          return (
            '<label><input type="checkbox" value="' +
            esc(r.id) +
            '" ' +
            (chosen.has(r.id) ? "checked" : "") +
            ">" +
            text +
            "</label>"
          );
        const thread = kind === "threads" ? r.id : source.id;
        const old = kind === "threads" ? r.order : source.order;
        const id = kind === "threads" ? source.id : r.id;
        return (
          '<div class="action">' +
          text +
          " " +
          esc(old) +
          (id === old
            ? ""
            : btn(
                "bind",
                t(old ? "moveHere" : "link"),
                () => organize("link", { id, thread }),
                "secondary",
              )) +
          "</div>"
        );
      })
      .join("") || empty();
  results.onchange = (e) => {
    const id = e.target.value;
    if (e.target.checked) chosen.set(id, page.rows.find((row) => row.id === id).title);
    else chosen.delete(id);
    renderChosen();
  };
  if (page.total > 12)
    results.insertAdjacentHTML(
      "beforeend",
      '<div class="action">' +
        (offset ? btn("prevPick", t("previous"), () => findLinks(offset - 12)) : "") +
        (page.total > offset + 12 ? btn("nextPick", t("next"), () => findLinks(offset + 12)) : "") +
        "</div>",
    );
}
function submitPrivate(form) {
  const { kind, source, chosen } = draftEditor;
  if (kind === "people") return organize("labels", { thread: source.id, people: [...chosen.keys()] });
  if (!["new", "edit"].includes(kind)) return;
  const data = Object.fromEntries(new FormData(form));
  data.quote = data.quote.replace(",", ".");
  return organize("save", {
    ...data,
    questions: [...chosen.keys()],
    id: kind === "edit" ? source.id : "",
    thread: kind === "new" && source.plan ? source.id : "",
  });
}
async function organize(action, fields, revision = draftEditor?.revision ?? report.order_revision) {
  let saved;
  try {
    saved = await request("/api", { op: "organize", action, order_revision: revision, ...fields });
  } catch (err) {
    if (!draftEditor || !$(".editError")) {
      if (err.message === "conflict") throw new Error("orderConflict");
      throw err;
    }
    $(".editError").textContent = label(err.message === "conflict" ? "orderConflict" : "saveFailed", lang);
    if (err.message === "conflict")
      $(".editError").insertAdjacentHTML(
        "beforeend",
        btn("reviewChanges", t("reviewChanges"), reviewChanges),
      );
    $(".editError").scrollIntoView({ block: "nearest" });
    return;
  }
  draftEditor = null;
  const next =
    action === "save"
      ? {
          ...(current.op === "orders" ? current : {}),
          op: "orders",
          scope: {},
          chosen: true,
          value: saved.id,
        }
      : action === "remove"
        ? { op: "orders", scope: {}, filters: { stage: "archived" } }
        : current;
  try {
    await navigate(next, action === "save" && !fields.id ? "push" : "replace");
  } catch (err) {
    if (!token) throw err;
    report.stale = true;
    draw();
    showNotice("savedStale");
    return;
  }
  const status = document.createElement("div");
  status.className = "notice";
  status.role = "status";
  status.innerHTML =
    t("saved") +
    (action !== "undo"
      ? " " + btn("undoOrder", t("undo"), () => organize("undo", {}, saved.order_revision))
      : "");
  view.prepend(status);
  status.scrollIntoView({ block: "nearest" });
}
async function reviewChanges() {
  const { kind, source } = draftEditor;
  const latest = await request(
    "/api",
    kind === "edit" || kind === "threads"
      ? { op: "orders", value: source.id }
      : kind === "people" || kind === "orders"
        ? { op: "letters", filters: { id: source.id } }
        : current,
  );
  if (kind !== "new" && latest.selected?.id !== source.id) {
    $(".editError").textContent = label("missing", lang);
    return;
  }
  if (kind === "threads" || kind === "orders") {
    draftEditor.source = latest.selected;
    await findLinks(0);
  }
  $(".editError").innerHTML = t("reviewDraft") + evidence(latest.selected || latest.related_orders || []);
  draftEditor.revision = latest.order_revision;
}
function relatedOrders(d) {
  return (
    '<div class="orderLinks">' +
    report.related_orders
      .map((o) =>
        orderJump(
          o.id,
          esc(o.id) + " · " + esc(o.brief) + " · " + stageName(o.archived ? "archived" : o.stage),
        ),
      )
      .join("") +
    btn("planOrder", "+ " + t("planOrder"), () => editPrivate("new", { title: d.title, questions: [d] })) +
    "</div>"
  );
}
function relationText(p) {
  if (!p) return t("unassigned");
  return (
    (p.lead ? t("possible") + " · " : "") +
    t(p.relation) +
    (p.distance == null
      ? ""
      : "<small> " + counted(p.distance, "Link") + " " + esc(report.root.name) + "</small>")
  );
}
function familyPath(p) {
  const steps = p.steps
    .map(
      (s) =>
        "<li>" +
        personLink(s.id, s.name, {}, "pathPerson") +
        "<small>" +
        t(s.role || "rootPerson") +
        "</small></li>",
    )
    .join("");
  const records = p.steps
    .slice(1)
    .map(
      (s) =>
        "<li>" +
        esc(s.name) +
        s.records
          .map((r) => "<p>" + joinText([r.title, r.id, label(r.confidence, lang), r.summary]) + "</p>")
          .join("") +
        "</li>",
    )
    .join("");
  return (
    '<div class="connection"><b>' +
    esc(p.name) +
    " · " +
    relationText(p) +
    "</b>" +
    (p.lead
      ? hint(
          t(p.lead.role) +
            " · " +
            personLink(p.lead.id, p.lead.name) +
            " · " +
            joinText([p.lead.relative, ...p.lead.records]),
        )
      : "") +
    (steps ? '<ol class="path">' + steps + "</ol>" : "") +
    (records
      ? "<details><summary>" + t("pathRecords") + "</summary><ol>" + records + "</ol></details>"
      : "") +
    "</div>"
  );
}
function branchBody(d, g) {
  return (
    '<article class="taskBody" tabindex="-1"><div class="splitTask"><div><h2>' +
    esc(d.title) +
    "</h2>" +
    '<div class="tags">' +
    statusLabel(t(d.status), d.status) +
    personChips(d) +
    (g.key === "unassigned" ? "" : chip(groupName(g))) +
    "</div><p>" +
    esc(d.next_step || label("plan", lang)) +
    "</p>" +
    "<label>" +
    t("yourPriority") +
    ' <select id="taskPriority">' +
    ["", "high", "normal", "low"].map((p) => option(p, t(p || "unset"), p === d.priority)).join("") +
    "</select></label>" +
    jump("question", t("assessment") + arrow, { value: d.id }, "link threadLink", "taskQuestion") +
    (report.task
      ? jump("queue", t("queue") + " · " + t(report.task.status) + arrow)
      : d.status === "ai" && !report.stale
        ? editor(d, "add")
        : "") +
    "</div><div><h3>" +
    t("connectionTo") +
    " " +
    (esc(report.root?.name) || t("noRoot")) +
    "</h3>" +
    (report.paths.map(familyPath).join("") || hint(t("unassigned"))) +
    "</div></div>" +
    head("orders") +
    relatedOrders(d) +
    head("threads") +
    (d.letters.map(threadJump).join("") || hint(t("noThreads"))) +
    chunk("letters", d.totals.letters) +
    btn("closeTask", t("closeTask"), async () => {
      const row = $(".taskRow[aria-expanded=true]");
      const index = [...view.querySelectorAll(".taskRow")].indexOf(row);
      await navigate({ ...current, value: "" }, "replace");
      view.querySelectorAll(".taskRow")[index]?.focus();
    }) +
    "</article>"
  );
}
function taskGroup(g) {
  const expanded = !(current.closed || []).includes(g.key);
  const turn = (at) => navigate({ ...current, starts: { ...current.starts, [g.key]: at }, value: "" });
  const rows = g.rows
    .map((row) => {
      const active = row.id === current.value && current.group === g.key;
      const p = row.closest;
      const body =
        '<span class="chev">' +
        arrow +
        "</span><span><b>" +
        esc(row.next_step || row.title) +
        "</b><small>" +
        [
          p && esc(p.name),
          !row.next_step && t("plan"),
          row.participants > 1 ? "+" + (row.participants - 1) : "",
        ]
          .filter(Boolean)
          .join(" · ") +
        "</small></span>" +
        "<span>" +
        relationText(p) +
        "</span><span>" +
        statusLabel(t(row.status), row.status) +
        "<small>" +
        t("priority") +
        " · " +
        t(row.priority || "unset") +
        "</small></span>";
      return (
        btn(
          "taskRow",
          body,
          async () => {
            await navigate({ ...current, group: g.key, value: active ? "" : row.id, history_offset: 0 });
            if (!active) {
              $(".taskBody")?.focus({ preventScroll: true });
              $(".taskRow[aria-expanded=true]")?.scrollIntoView({ block: "start" });
            }
          },
          "taskRow",
          'aria-expanded="' + active + '"',
        ) +
        (p ? ev.icons(p.id) : "") +
        (active && report.detail ? branchBody(report.detail, g) : "")
      );
    })
    .join("");
  return (
    '<div class="house">' +
    btn(
      "toggleHouse",
      '<span class="chev">' +
        arrow +
        "</span><b>" +
        (g.key === "unassigned" ? t("unassigned") : groupName(g)) +
        '</b><span class="space"></span><small>' +
        counted(g.total, "Task") +
        (g.high ? " · " + n(g.high) + " " + t("highCount") : "") +
        "</small>",
      () => {
        const set = new Set(current.closed);
        if (expanded) set.add(g.key);
        else set.delete(g.key);
        current.closed = [...set];
        draw();
        document.querySelectorAll(".houseBar")[report.page.rows.indexOf(g)].focus({ preventScroll: true });
      },
      "houseBar",
      'aria-expanded="' + expanded + '"',
    ) +
    (expanded
      ? rows +
        (g.offset ? btn("prevGroup", t("previous"), () => turn(g.offset - 12)) : "") +
        (g.total > g.offset + 12 ? btn("nextGroup", t("next"), () => turn(g.offset + 12)) : "")
      : "") +
    "</div>"
  );
}
function branchTasks() {
  const f = current.filters || {};
  const controls = Object.entries({
    "": "all",
    direct: "directLine",
    other: "otherKin",
    unlinked: "noLink",
    uncited: "uncited",
  })
    .map(([v, k]) =>
      btn(
        "relation-" + k,
        t(k) + " " + n(report.page.counts[v || "all"] || 0),
        () => go("branchTasks", { filters: { ...f, relation: v } }),
        "",
        'aria-pressed="' + (v === (f.relation || "")) + '"',
      ),
    )
    .join("");
  return (
    '<div class="action branchControls">' +
    searchForm() +
    branchPicker() +
    "</div>" +
    '<div class="tabs">' +
    controls +
    "</div>" +
    (f.relation === "uncited" ? hint(t("citationGap")) : "") +
    '<div class="action branchControls"><b>' +
    t("branchRoot") +
    " · " +
    (esc(report.root?.name) || t("noRoot")) +
    '</b><span class="space"></span>' +
    btn("collapseAll", t("collapseAll"), () => {
      current.closed = report.page.rows.map((g) => g.key);
      draw();
    }) +
    btn("expandAll", t("expandAll"), () => {
      current.closed = [];
      draw();
    }) +
    "<label>" +
    t("sortGroup") +
    ' <select id="taskSort">' +
    option("", t("yourPriority"), !f.sort) +
    option("closest", t("closest"), f.sort === "closest") +
    "</select></label></div>" +
    hint(t("tasks") + " · " + n(report.page.count) + " · " + t("taskOverlap")) +
    report.page.rows.map(taskGroup).join("") +
    pager(report.page.total)
  );
}

function letter(row) {
  return card(
    esc(row.title || row.source_id || row.id),
    [
      row.recipient || row.id,
      localDate(row.sent_date),
      row.due && label("due", lang) + " " + localDate(row.due),
      row.channel?.kind,
      label(row.plan, lang),
      row.overdue && label("overdue", lang),
    ]
      .filter(Boolean)
      .map(esc)
      .join(" · "),
    row.warnings.map((w) => '<p class="warning">' + esc(w) + "</p>").join("") +
      linkedPeople(row, { finding: row.title || row.source_id, question: row.item_ids[0] }) +
      questionLinks(row.item_ids) +
      details("history", row),
  );
}
function caseRow(row) {
  return card(
    esc(row.subject || row.id),
    esc(row.notes),
    linkedPeople(row, { finding: row.subject }) +
      questionLinks(row.item_ids) +
      evidence({ candidates: row.candidates, tasks: row.tasks }) +
      details("details", row.anchors),
  );
}
function filters() {
  const f = current.filters || {};
  const tab = (key, filter = {}) =>
    btn(
      key,
      t(key),
      () => go(current.op, { filters: filter, linked: current.linked }),
      "",
      'aria-pressed="' +
        (JSON.stringify(filter) ===
          JSON.stringify(Object.fromEntries(Object.entries(f).filter(([key]) => key !== "search")))) +
        '"',
    );
  let tabs = tab("all");
  if (current.op === "questions") {
    tabs += ["open", ...statuses, "answered", "closed"].map((status) => tab(status, { status })).join("");
    tabs += ["vycerpano", "odlozeno", "vyloucena"]
      .map((reason) => tab(reason, { status: "closed", reason }))
      .join("");
    if (!Object.keys(scope()).length) tabs += tab("unassigned", { unassigned: "yes" });
  }
  return (
    '<div class="tabs">' +
    tabs +
    "</div>" +
    (f.id || f.case_id || f.actor ? hint(esc(f.id || f.case_id || f.actor)) : "")
  );
}
function listing() {
  const op = current.op;
  if (op === "cases") return filters() + cards(caseRow);
  if (op === "researchers")
    return (
      hint(t("byActor")) +
      cards((r) =>
        entry("actor", actorName(r.actor), localDate(r.date), n(r.count), () =>
          go("questions", { filters: { actor: r.actor } }),
        ),
      )
    );
  if (op === "activity") return cards(questionRow);
  const list =
    report.page.rows
      .map((r) =>
        btn(
          "selectQuestion",
          "<b>" +
            esc(r.title) +
            "</b><small>" +
            joinText([r.next_step, label(r.status, lang), r.priority && label(r.priority, lang)]) +
            "</small>",
          () =>
            r.id === report.detail?.id
              ? $(".finding").scrollIntoView({ block: "nearest" })
              : navigate({ ...current, question: r.id, history_offset: 0 }),
          "choice",
          'aria-pressed="' + (r.id === report.detail?.id) + '"',
        ),
      )
      .join("") + pager(report.page.total);
  const active = current.filters?.status || current.filters?.reason || current.filters?.actor;
  return (
    jump("branchTasks", t("branchTasks") + arrow, {}, "secondary") +
    focusTabs() +
    '<details class="other"><summary>' +
    t("moreFilters") +
    (active ? " · " + t(active) : "") +
    "</summary>" +
    filters() +
    "</details>" +
    searchForm() +
    '<div class="work"><aside>' +
    list +
    "</aside><div>" +
    (report.detail ? question() : "") +
    "</div></div>"
  );
}
function editor(row, action) {
  const release = action === "release";
  return (
    '<form class="editor" data-item="' +
    esc(row.item_id || row.id) +
    '" data-claim="' +
    esc(row.claim_id) +
    '" data-op="' +
    action +
    '"><label>' +
    t(release ? "reason" : "instruction") +
    '<textarea required maxlength="8000">' +
    (release ? "" : esc(row.instruction)) +
    '</textarea></label><button data-action="' +
    action +
    '" class="primary">' +
    t(action) +
    "</button></form>"
  );
}
function questionFocus(d) {
  return (
    '<div class="finding"><h2>' +
    esc(d.title) +
    "</h2>" +
    linkedPeople(d, { question: d.id }) +
    (d.next_step ? "<b>" + t("next_step") + "</b><p>" + esc(d.next_step) + "</p>" : hint(t("plan"))) +
    hint(
      [t(d.engine_status), d.due ? t("due") + " " + esc(localDate(d.due)) : "", d.overdue ? t("overdue") : ""]
        .filter(Boolean)
        .join(" · "),
    ) +
    d.letters.map(threadJump).join("") +
    relatedOrders(d) +
    (d.stalled ? hint(t("stalled")) : "") +
    "</div>"
  );
}
function decisionForm(d) {
  const a = d.assessment || {},
    sources = d.sources.filter((s) => !s.missing);
  const select = (key, values, v) =>
    "<label>" +
    t(key) +
    '<select id="' +
    key +
    '" name="' +
    key +
    '">' +
    values.map((x) => option(x, t(x || (key === "decision" ? "unknown" : "unset")), x === v)).join("") +
    "</select></label>";
  const area = (key, v) =>
    '<label data-field="' +
    key +
    '">' +
    t(key) +
    '<textarea name="' +
    key +
    '" maxlength="6000">' +
    esc(v) +
    "</textarea></label>";
  return (
    '<form id="decisionForm"><div class="action">' +
    select(
      "decision",
      [...(a.status && a.status !== "unknown" ? [] : [""]), "ai", "manual", "waiting", "exhausted"],
      a.status === "unknown" ? "" : a.status || "",
    ) +
    select("priority", ["", "high", "normal", "low"], d.priority) +
    "</div>" +
    '<label data-field="source">' +
    t("sources") +
    '<select id="source" name="source"><option value="">—</option>' +
    sources.map((s) => option(s.id, esc(s.name || s.id), a.source === s.id)).join("") +
    "</select></label>" +
    '<p class="warning" id="sourceAccess" role="status" hidden></p>' +
    '<label data-field="manualSource">' +
    t("manualSource") +
    '<input name="manualSource" value="' +
    esc(a.status === "manual" ? a.source : "") +
    '"></label>' +
    (!sources.length ? hint(t("noSource")) : "") +
    area("instruction", a.instruction) +
    area("reason", a.status === "ai" ? "" : a.reason) +
    area("references", a.references?.join("\n")) +
    area("reopen", a.reopen) +
    '<div class="action"><button class="primary" data-action="saveDecision">' +
    t("saveDecision") +
    '</button></div><p role="status" id="feedback"></p></form>' +
    hint(t("separate")) +
    (d.assessment
      ? btn("withdrawDecision", t("withdrawDecision"), () => {
          $("#withdrawForm").hidden = false;
          $("#withdrawForm textarea").focus();
        }) +
        '<form hidden id="withdrawForm"><label>' +
        t("withdrawReason") +
        '<textarea required maxlength="6000"></textarea></label><div class="action"><button type="submit" class="secondary" data-action="confirmWithdrawal">' +
        t("confirmWithdrawal") +
        "</button>" +
        btn("cancelWithdrawal", t("cancel"), () => {
          $("#withdrawForm").reset();
          $("#withdrawForm").hidden = true;
          $('[data-action="withdrawDecision"]').focus();
        }) +
        "</div></form>"
      : "")
  );
}
function showFields() {
  const form = $("#decisionForm");
  if (!form) return;
  const status = $("#decision").value;
  const reason = report.detail.sources.find((s) => s.id === form.elements.source.value)?.access_reason;
  const warning = $("#sourceAccess");
  warning.hidden = status !== "ai" || !reason;
  warning.textContent = warning.hidden ? "" : label(reason, lang);
  if (status === "manual" && !form.elements.manualSource.value)
    form.elements.manualSource.value = form.elements.source.value;
  const show = {
    source: !!status && status !== "manual",
    manualSource: status === "manual",
    instruction: status === "ai",
    reason: !!status && status !== "ai",
    references: status === "exhausted" || status === "ai",
    reopen: status === "exhausted",
  };
  for (const el of form.querySelectorAll("[data-field]")) el.hidden = !show[el.dataset.field];
}
function decisions(d) {
  const task = report.task;
  let html = hint(
    [
      t(d.status),
      d.priority ? t(d.priority) : "",
      d.access_reason && t(d.access_reason),
      d.stale ? t("staleDecision") : "",
    ]
      .filter(Boolean)
      .join(" · "),
  );
  if (d.assessment)
    html +=
      "<details><summary>" +
      t("savedDecision") +
      " · " +
      joinText([localDate(d.assessment.date), d.assessment.actor]) +
      "</summary>" +
      evidence(d.assessment) +
      "</details>";
  if (!["answered", "closed"].includes(d.status)) html += report.stale ? hint(t("stale")) : decisionForm(d);
  if (task)
    html +=
      jump("queue", t("queue") + " · " + t(task.status) + arrow) +
      "<p>" +
      esc(task.instruction) +
      "</p>" +
      (task.status === "claimed"
        ? ""
        : "<details><summary>" + t("edit") + "</summary>" + editor(task, "edit") + "</details>");
  else if (d.status === "ai" && !report.stale) html += editor(d, "add");
  return panel("assessment", html);
}
function historyPanels(d) {
  const show = (key, rows, render) =>
    rows.length ? panel(key, rows.map(render).join("") + chunk(key, d.totals[key])) : "";
  const sources = d.sources
    .map((s) =>
      card(
        esc(s.name || s.id),
        joinText([s.status && label(s.status, lang), s.next_step, s.missing && label("unavailable", lang)]),
        details("details", s),
      ),
    )
    .join("");
  return (
    '<div class="historyPanels">' +
    (sources || d.source_errors?.length ? panel("sources", sources + evidence(d.source_errors)) : "") +
    (current.op === "person" ? "" : show("letters", d.letters, letter)) +
    show("cases", d.cases, caseRow) +
    (current.op === "person"
      ? ""
      : show("logs", d.logs, (log) =>
          card(
            esc(log.volume_id || log.id),
            joinText([localDate(log.date), log.match, log.outcome]),
            esc(log.text) + details("details", log),
          ),
        )) +
    (current.op === "person" ? ["events", "history"] : ["events", "history", "records"])
      .map((k) =>
        d[k].length
          ? details(
              k === "records" ? "questionRecords" : k,
              d[k],
              current.filters?.history === k,
              d.totals[k],
            ) + chunk(k, d.totals[k])
          : "",
      )
      .join("") +
    "</div>"
  );
}
function question() {
  const d = report.detail;
  return questionFocus(d) + decisions(d) + historyPanels(d);
}
async function decide(form, withdraw) {
  const d = report.detail,
    a = d.assessment,
    data = Object.fromEntries(new FormData(form));
  const { decision, priority, source, reason, instruction, reopen, references } = data;
  const fields = {
    source: decision === "manual" ? data.manualSource.trim() : source,
    reason: reason.trim(),
    instruction: instruction.trim(),
    reopen: reopen.trim(),
    references: references
      .split("\n")
      .map((v) => v.trim())
      .filter(Boolean),
  };
  const same =
    a &&
    decision === a.status &&
    [...form.elements]
      .filter((el) => el.name && el.name !== "priority")
      .every((el) =>
        el.tagName === "SELECT"
          ? el.value === ([...el.options].find((o) => o.defaultSelected)?.value ?? "")
          : el.value === el.defaultValue,
      );
  const status = withdraw
    ? "withdraw"
    : (same && (!d.stale || priority !== d.priority)) || !decision
      ? "priority"
      : decision;
  if (withdraw) fields.reason = $("#withdrawForm textarea").value.trim();
  if (status === "ai") fields.reason = "";
  else fields.instruction = "";
  if (status !== "exhausted") fields.reopen = "";
  if (!["ai", "exhausted"].includes(status)) fields.references = [];
  try {
    const result = await request("/api", {
      op: "decide",
      revision: report.revision,
      item_id: d.id,
      fingerprint: d.fingerprint,
      priority: withdraw ? d.priority : priority,
      status,
      ...fields,
    });
    const next = ["person", "questions"].includes(current.op) ? { ...current, question: d.id } : current;
    await navigate(next, "replace");
    showNotice(result.stale ? "savedStale" : report.detail?.id === d.id ? "saved" : "changedList");
  } catch (err) {
    if (!token) throw err;
    $("#feedback").textContent = label(
      err.message === "conflict"
        ? "changed"
        : err.message === "invalidDecision"
          ? "invalidDecision"
          : "error",
      lang,
    );
    $("#feedback").scrollIntoView({ block: "nearest" });
  }
}
function showNotice(key, undo = false) {
  const el = document.createElement("div");
  el.className = "notice";
  el.setAttribute("role", "status");
  el.innerHTML = t(key) + (undo ? " " + btn("undo", t("undo"), () => write("undo")) : "");
  const anchor = $("#decisionForm") || view;
  anchor.prepend(el);
  el.scrollIntoView({ block: "nearest" });
}
function job(row, index) {
  const position = (current.offset || 0) + index;
  const move = (k, at) => btn(k, t(k), () => write("move", { item_id: row.item_id, position: at }));
  const tools =
    row.status === "claimed"
      ? editor(row, "release")
      : "<details><summary>" +
        t("instruction") +
        "</summary>" +
        editor(row, "edit") +
        '</details><div class="action">' +
        (position ? move("up", position - 1) : "") +
        (position < report.queued - 1 ? move("down", position + 1) : "") +
        btn("remove", t("remove"), () => write("remove", { item_id: row.item_id })) +
        "</div>";
  return (
    '<div class="job"><span class="pos">' +
    n(position + 1) +
    "</span><div>" +
    jump("question", esc(row.title || row.item_id), { value: row.item_id }) +
    "<small>" +
    relationText(row.closest) +
    (row.closest ? ev.icons(row.closest.id) : "") +
    " · " +
    esc(row.branches.join(", ")) +
    "</small><small>" +
    [label(row.status, lang), row.source, row.session, row.claimed_at, row.reason]
      .filter(Boolean)
      .map(esc)
      .join(" · ") +
    "</small><p>" +
    esc(row.instruction) +
    "</p>" +
    tools +
    "</div></div>"
  );
}
function queue() {
  const tasks = report.page.rows.map(job).join("") + pager(report.page.total);
  const history =
    report.history.rows
      .map((h) =>
        card(
          t(h.action) + " · " + esc(h.item_id || h.session),
          n(h.revision) + " · " + time(h.at),
          esc(h.result || h.reason) + details("details", h),
        ),
      )
      .join("") + pager(report.history.total, "history_offset");
  return pair(
    panel("queue", tasks, report.can_undo ? btn("undo", t("undo"), () => write("undo")) : ""),
    panel("history", history),
  );
}
let ev, profileView;
function draw() {
  ev = eventControls({ t, esc, btn, n, report, request, go, current, localDate });
  actions = [];
  draftEditor = null;
  const op = current.op;
  document.documentElement.lang = lang;
  const icon =
    '<svg viewBox="0 0 24 24" fill="none" stroke="#f0be72" stroke-width="1.7" aria-hidden="true"><path d="M5 8v4h14V8M12 12v5"/><rect x="2" y="2" width="6" height="6" rx="1"/><rect x="16" y="2" width="6" height="6" rx="1"/><rect x="9" y="17" width="6" height="5" rx="1"/></svg>';
  $("header").innerHTML =
    icon +
    "<strong>" +
    esc(report.project) +
    "</strong><small>" +
    t("private") +
    '</small><span class="space"></span>' +
    jump("people", t("people"), {}, "") +
    jump("queue", t("queue") + " · " + n(report.queued), {}, "");
  $("nav").classList.remove("expanded");
  $("nav").innerHTML =
    routes
      .map((k, i) =>
        jump(
          k,
          t(k),
          k === "tree"
            ? { scope: {} }
            : k === "branches"
              ? { by: "branch" }
              : k === "questions"
                ? { filters: { status: "open" } }
                : {},
          i >= 8 ? "extra secondaryNav" : i >= 3 ? "extra" : "",
          k,
          k === op ? 'aria-current="page"' : "",
        ),
      )
      .join("") +
    btn(
      "more",
      t("more"),
      () => {
        const on = $("nav").classList.toggle("expanded");
        const button = $('[data-action="more"]');
        button.textContent = label(on ? "less" : "more", lang);
        button.setAttribute("aria-expanded", on);
      },
      "more",
      'aria-expanded="false"',
    );
  $("#session").innerHTML =
    "<span>" +
    t("snapshot") +
    " · " +
    time(report.as_of) +
    (report.stale ? ' · <b class="warning">' + t("stale") + "</b>" : "") +
    "</span>" +
    btn("refresh", t("refresh"), refresh) +
    '<select id="lang" aria-label="' +
    t("language") +
    '">' +
    Object.keys(languages)
      .map((k) => option(k, languages[k], k === lang))
      .join("") +
    "</select>" +
    btn("signout", t("signout"), signout);
  const tree =
    op === "tree" &&
    explorer({
      ev,
      current,
      report,
      btn,
      t,
      n,
      esc,
      option,
      jump,
      groupName,
      run,
      navigate,
      request,
      hint,
      counted,
    });
  const page =
    {
      tree: () => tree.html,
      home: dashboard,
      branches: dashboard,
      person,
      people: () => searchForm("find") + cards(profile),
      quality,
      ontology,
      fs,
      question,
      queue,
      letters: readingPane,
      orders: readingPane,
      branchTasks,
    }[op] || listing;
  const title =
    op === "person"
      ? personName(report.person.full_name, report.person.name_status).html
      : op === "question"
        ? esc(report.detail.title)
        : t(op === "home" ? "overview" : op);
  view.innerHTML =
    '<div class="cap"><h1 tabindex="-1">' +
    title +
    "</h1>" +
    (position
      ? btn("back", "← " + (op === "person" ? t(pages[position - 1].next.op) : t("back")), () =>
          history.back(),
        )
      : "") +
    "</div>" +
    (op === "tree" || (op === "home" && !Object.keys(scope()).length)
      ? ""
      : op === "person" && !Object.keys(scope()).length
        ? ""
        : scopeBar()) +
    page();
  const evidenceReady = ev.mount(view);
  if (op === "person") profileView.mount();
  if (tree) tree.mount();
  if (op === "home" && !Object.keys(scope()).length)
    view
      .querySelector(".cap")
      .insertAdjacentHTML(
        "beforeend",
        jump("branches", t("whole") + arrow, { by: "branch" }, "secondary", "scope"),
      );
  if (["quality", "ontology", "fs"].includes(op)) view.querySelector(".pair")?.classList.add("resultsFirst");
  showFields();
  return evidenceReady;
}
function reset() {
  draftEditor = null;
  token = lang = current = report = profileView = ev = null;
  pages = [];
  position = 0;
  actions = [];
  $("#login").hidden = false;
  $("#app").hidden = true;
  for (const el of [view, $("header"), $("nav"), $("#session")]) el.replaceChildren();
  $("#key").value = "";
  $("#key").focus();
}
async function request(path, data) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = "Bearer " + token;
  const response = await fetch(path, {
    method: "POST",
    headers,
    body: JSON.stringify(data),
    redirect: "error",
    cache: "no-store",
  });
  if (response.status === 401) {
    const expired = !!token;
    reset();
    throw new Error(expired ? "expired" : "auth");
  }
  if (!response.ok) throw new Error("error");
  const result = await response.json();
  if (result.error) throw new Error(result.error);
  return result;
}
async function run(fn) {
  if (busy) return;
  busy = true;
  $("main").setAttribute("aria-busy", "true");
  $("#error").hidden = true;
  try {
    await fn();
  } catch (err) {
    $("#error").hidden = false;
    $("#error").textContent = label(
      ["auth", "expired", "conflict", "orderConflict", "refreshFailed"].includes(err.message)
        ? err.message
        : "error",
      lang || "en",
    );
    if (err.message === "expired")
      $("#error").insertAdjacentHTML(
        "beforeend",
        btn("reopen", t("reopenSession"), () => location.reload(), "secondary"),
      );
    $("#error").scrollIntoView();
  } finally {
    busy = false;
    $("main").setAttribute("aria-busy", "false");
    if (pendingBack) restoreLocation();
  }
}
history.scrollRestoration = "manual";
function remember() {
  const entry = pages[position];
  if (!entry) return;
  const active = document.activeElement;
  entry.y = window.scrollY;
  entry.x = $(".tablewrap")?.scrollLeft;
  entry.index = active?.dataset.idx;
  entry.action = active?.dataset.action;
  entry.text = active?.textContent;
  entry.open = [...view.querySelectorAll("details")].map((el) => el.open);
}
async function navigate(next, mode = "push", result = null) {
  if (mode === "push") remember();
  const {
    finding,
    rule,
    explanation,
    closed,
    chosen,
    group,
    viewport,
    picker,
    pickerOffset,
    childOffset,
    familyPage,
    openEvent,
    tab,
    record,
    recordKind,
    logId,
    ...query
  } = next;
  const data = result || (await request("/api", query));
  if (pendingBack && mode === "push") return;
  // Only opaque navigation IDs enter browser history. All search terms stay in memory.
  if (mode === "push") {
    if (current) position++;
    pages.splice(position);
    const id = crypto.randomUUID();
    if (current) history.pushState(id, "");
    else history.replaceState(id, "");
    pages.push({ id, next });
  } else pages[position].next = next;
  if (next.op === "tree") {
    next.kind = data.mode;
    next.filters = data.filters;
    if (data.moved_tree) {
      next.offset = data.graph?.offset ?? data.page?.offset ?? 0;
      if (data.mode !== "graph") delete next.value;
    }
  }
  current = next;
  report = data;
  const locale = data.locale?.slice(0, 2);
  lang ??= Object.hasOwn(languages, locale) ? locale : "en";
  await draw();
  $("#login").hidden = true;
  $("#app").hidden = false;
  if (data.moved) {
    view.insertAdjacentHTML("afterbegin", '<p role="status">' + t("threadMoved") + "</p>");
    const target = next.chosen ? $(".reader") : $(".readRow");
    (target || $("h1")).focus();
    return;
  }
  const restored = mode === "restore" && pages[position];
  if (restored) {
    view.querySelectorAll("details").forEach((el, i) => (el.open = !!restored.open?.[i]));
    const choices = [...document.querySelectorAll("[data-idx]")].filter(
      (el) => el.dataset.action === restored.action,
    );
    const target =
      choices.find((el) => el.textContent === restored.text && el.dataset.idx === restored.index) ||
      choices.find((el) => el.textContent === restored.text) ||
      choices.find((el) => el.dataset.idx === restored.index) ||
      choices[0];
    if (restored.action && (!target || target.textContent !== restored.text))
      view.insertAdjacentHTML("afterbegin", '<p role="status">' + t("updated") + "</p>");
    (target || view.querySelector("h1")).focus({ preventScroll: true });
    target?.classList.add("returned");
    if ($(".tablewrap")) $(".tablewrap").scrollLeft = restored.x || 0;
    window.scrollTo(0, restored.y || 0);
  } else if (mode === "push" && next.op === "tree") {
    const result = view.querySelector(".treeNode[aria-pressed=true]") || view.querySelector(".treeResults");
    result.focus({ preventScroll: true });
    if (pages[position - 1]?.next.op !== "tree") window.scrollTo(0, 0);
    else if (result.getBoundingClientRect().top > innerHeight || result.getBoundingClientRect().bottom < 0)
      result.scrollIntoView({ block: "nearest" });
  } else if (mode === "push" && next.filters?.history && $(".historyPanels details[open]")) {
    $(".historyPanels details[open] summary").focus();
  } else if (mode === "push" && pages[position - 1]?.next.op === next.op && next.op !== "person") {
    const target = $("button.stepRow") || $(".choice") || $("tbody button") || $(".box button");
    if (target) {
      target.focus({ preventScroll: true });
      target.scrollIntoView({ block: "nearest" });
    }
  } else if (mode === "push") {
    view.querySelector("h1").focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
}
function go(op, opts = {}) {
  return navigate({ op, scope: scope(), ...opts });
}
function restoreLocation() {
  // A second Back can arrive while the first profile is still loading.
  pendingBack = busy;
  if (busy) return;
  const index = pages.findIndex((p) => p.id === history.state);
  if (!token || index < 0) return reset();
  run(async () => {
    remember();
    position = index;
    await navigate(pages[index].next, "restore");
  });
}
window.addEventListener("popstate", restoreLocation);
async function refresh() {
  if (draftEditor) {
    await request("/api", { op: "refresh" });
    return reviewChanges();
  }
  const draft =
    $("#decisionForm") && $("#feedback")?.textContent
      ? Object.fromEntries(new FormData($("#decisionForm")))
      : null;
  const previous = report.detail?.id;
  const button = $('[data-action="refresh"]');
  button.disabled = true;
  button.textContent = label("refreshing", lang);
  try {
    const updated = await request("/api", { op: "refresh" });
    if (
      current.op === "home" &&
      !Object.keys(scope()).length &&
      !current.filters &&
      !current.by &&
      !current.sort &&
      !current.offset
    ) {
      await navigate(current, "replace", updated);
      $("#session span").prepend(label("updated", lang) + " · ");
      return;
    }
  } finally {
    button.disabled = false;
    button.textContent = label("refresh", lang);
  }
  try {
    delete current.familyPage;
    await navigate(current, "replace");
  } catch {
    await navigate({ op: "home" }, "replace");
  }
  if (draft && $("#decisionForm") && previous === report.detail?.id) {
    for (const [key, value] of Object.entries(draft))
      $("#decisionForm").elements.namedItem(key).value = value;
    showFields();
    showNotice("reviewDraft");
  }
  $("#session span").prepend(label("updated", lang) + " · ");
}
async function write(op, payload = {}) {
  const data = await request("/api", { op, ...payload, revision: report.revision });
  if (current.op === "queue")
    return navigate(
      {
        op: "queue",
        scope: scope(),
        offset: Math.min(current.offset || 0, Math.max(0, Math.floor((data.queued - 1) / 12) * 12)),
      },
      "replace",
    );
  await navigate(current, "replace");
  showNotice("saved", op !== "undo" && data.can_undo);
}
async function signout() {
  const logout = request("/logout", {});
  reset();
  await logout;
}
$("main").addEventListener("click", (event) => {
  const cell = event.target.closest("table:not(.historyTable) tbody td");
  if (cell)
    cell.parentElement.querySelectorAll("button").forEach((b) => (b.tabIndex = b === event.target ? 0 : -1));
  const button = event.target.closest("[data-idx]");
  if (button) run(actions[button.dataset.idx]);
});
$("main").addEventListener("keydown", (event) => {
  if (event.key === "Escape" && draftEditor && !busy) {
    cancelEdit();
    return;
  }
  const row = event.target.closest(".readRow,.taskRow");
  if (row && ["ArrowUp", "ArrowDown"].includes(event.key)) {
    event.preventDefault();
    const rows = [...view.querySelectorAll(".readRow,.taskRow")];
    rows[rows.indexOf(row) + (event.key === "ArrowUp" ? -1 : 1)]?.focus();
    return;
  }
  const cell = event.target.closest("table:not(.historyTable) tbody td");
  if (!cell || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
  const target = (
    event.key === "ArrowLeft" ? cell.previousElementSibling : cell.nextElementSibling
  )?.querySelector("button");
  if (target) {
    event.preventDefault();
    event.target.tabIndex = -1;
    target.tabIndex = 0;
    target.focus();
  }
});
$("main").addEventListener("change", (event) => {
  const el = event.target;
  if (el.id === "decision" || el.id === "source") showFields();
  if (el.id === "lang")
    run(() => {
      lang = el.value;
      draw();
    });
  if (el.id === "taskSort") run(() => go("branchTasks", { filters: { ...current.filters, sort: el.value } }));
  if (el.id === "taskPriority")
    run(async () => {
      const d = report.detail;
      try {
        const answer = await request("/api", {
          op: "decide",
          status: "priority",
          item_id: d.id,
          priority: el.value,
          fingerprint: d.fingerprint,
          revision: report.revision,
        });
        await navigate(current, "replace");
        showNotice(answer.stale ? "savedStale" : report.detail ? "saved" : "changedList");
      } catch (err) {
        el.value = d.priority;
        throw err;
      }
    });
  if (el.id === "group") run(() => navigate({ ...current, by: el.value, offset: 0 }));
});
$("main").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.target;
  run(async () => {
    if (form.id === "login") {
      const key = $("#key").value;
      $("#key").value = "";
      token = (await request("/session", { key })).token;
      return navigate({ op: "home" });
    }
    if (form.id === "privateForm") return submitPrivate(form);
    if (form.id === "withdrawForm") return decide($("#decisionForm"), true);
    if (form.id === "decisionForm") return decide(form, false);
    if (form.id === "search")
      return go(current.op, {
        linked: current.linked,
        filters: { ...current.filters, id: undefined, search: form.querySelector("input").value },
      });
    const { op, item, claim } = form.dataset;
    const text = form.querySelector("textarea").value;
    return write(op, {
      item_id: item,
      ...(op === "release" ? { claim_id: claim, reason: text } : { instruction: text }),
    });
  });
});
