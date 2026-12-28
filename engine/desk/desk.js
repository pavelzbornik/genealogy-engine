import { label, languages } from "./labels.js";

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
  "branches",
  "quality",
  "ontology",
  "fs",
  "questions",
  "cases",
  "letters",
  "activity",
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
  busy = false;
const t = (key) => esc(label(key, lang));
const n = (value) => (value == null ? "—" : value.toLocaleString(lang));
const time = (value) => new Date(value).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" });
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
    btn(key, t(key), () => navigate({ ...current, [field]: at }), "secondary", disabled ? "disabled" : "");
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
    "</span></div>"
  );
}
function table() {
  const by = current.by || "connection",
    sort = current.sort || "people",
    desc = current.desc !== false;
  const cols = ["label", "people", "birth_year", "birth_place", "parents", "source", "flags", "open", "ai"];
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
            'aria-label="' + groupName(row) + ", " + title(k) + " " + content + '"',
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
    '</div><div class="tablewrap" tabindex="0"><table><thead><tr>' +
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
              (full && key === (current.value || "birth_place") && (!current.kind || current.kind === "missing")) +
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
  if (c.status === "full")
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
        t("eligible") +
        " · " +
        (f.last_sync ? t("last") + " " + esc(f.last_sync) : t("noSync")),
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
function questionRow(row) {
  const detail = [
    row.date,
    actorName(row.actor),
    row.activity && label(row.activity.kind, lang),
    row.instruction || row.access_reason,
  ]
    .filter(Boolean)
    .join(" · ");
  return entry("question", row.title, detail, label(row.status, lang), () => go("question", { value: row.id }));
}
function dashboard() {
  const s = report.summary,
    q = report.questions;
  const totals = {
    people: s.people,
    ...(Object.keys(scope()).length ? {} : { events: s.events, records: s.records }),
    unlinked: s.unlinked,
    open: q.open,
  };
  let html =
    '<div class="totals">' +
    Object.entries(totals)
      .map(([k, v]) => "<span><b>" + n(v) + "</b>" + t(k === "open" ? "openQuestions" : k) + "</span>")
      .join("") +
    "</div>";
  const hard = s.ontology.hard;
  const warning =
    hard == null
      ? jump("ontology", t(s.ontology.status))
      : hard
        ? jump("ontology", t("review") + " (" + n(hard) + ").", { value: "hard" }, "warning")
        : t("clean");
  html +=
    '<div class="summary">' +
    jump("questions", t("can") + " (" + n(q.ai) + ")", { filters: { status: "ai" } }, "summaryLink", "ai") +
    " · " +
    ["manual", "waiting", "unknown"].map((k) => t(k) + " (" + n(q[k]) + ")").join(" · ") +
    ". " +
    warning +
    "</div>" +
    table();
  const cases = panel(
    "cases",
    report.cases.rows
      .map((c) => entry("case", c.subject || c.id, c.notes, "", () => go("cases", { filters: { case_id: c.id } })))
      .join("") || hint(t("noCases")),
    jump("cases", t("all") + " " + n(report.cases.total) + arrow),
  );
  if (current.op === "branches") return html + pair(cases, remaining()) + pair(coverage(), checks());
  const letters = panel(
    "letters",
    report.letters.rows
      .map((l) =>
        entry(
          "letter",
          l.title || l.source_id || l.id,
          l.sent_date || l.source_id,
          label(l.overdue ? "overdue" : l.plan, lang),
          () => go("letters", { filters: { id: l.id } }),
        ),
      )
      .join("") || hint(t("noMail")),
    jump("letters", t("allMail") + arrow),
  );
  const recent = panel(
    "latest",
    report.activity.rows.map(questionRow).join("") || hint(t("noActivity")),
    jump("activity", t("logLink") + arrow),
  );
  const queue = panel(
    "queue",
    report.tasks
      .map((r, i) =>
        entry("task", i + 1 + ". " + r.title, r.instruction, label(r.status, lang), () => go("queue")),
      )
      .join("") || hint(t("noQueue")),
    jump("queue", t("queueLink") + arrow),
  );
  return (
    html +
    pair(coverage(), checks()) +
    pair(remaining(), letters) +
    pair(familySearch(), cases) +
    pair(recent, queue)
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
function details(key, value) {
  return (
    "<details><summary>" +
    t(key) +
    (Array.isArray(value) ? " · " + n(value.length) : "") +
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
function profile(row) {
  return card(
    esc(row.full_name || row.name || row.id),
    [row.id, row.birth_year, row.birth_place].filter(Boolean).map(esc).join(" · "),
    details("details", row),
  );
}
function detailRow(row) {
  if (row.person)
    return card(
      esc(row.person.full_name),
      esc(row.group),
      questionLinks(row.items.map((i) => i.id)) + details("details", row),
    );
  if (row.child)
    return card(
      esc(row.child.full_name) + " → " + esc(row.parent.full_name),
      t("direct") + " · " + n(row.ancestors_behind),
      details("details", row),
    );
  if (row.rule_id || row.code)
    return card(
      esc(row.message),
      t(row.level || (row.severity === "error" ? "hard" : row.severity)) + " · " + esc(row.rule_id || row.code),
      esc(row.exception_reason) + details("details", row),
    );
  return profile(row);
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
          t(field) + " · " + t("filled") + " " + n(s.fields[field]) + " / " + n(s.people) + " · " + t(definition),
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
    panel("ontology", hint(value.split(":").map(t).join(" · ")) + cards(detailRow), jump("ontology", t("all"))),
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
            esc(row.name || row.id),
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
function letter(row) {
  return card(
    esc(row.title || row.source_id || row.id),
    [row.id, row.sent_date, row.channel?.kind, label(row.plan, lang), row.overdue && label("overdue", lang)]
      .filter(Boolean)
      .map(esc)
      .join(" · "),
    row.warnings.map((w) => '<p class="warning">' + esc(w) + "</p>").join("") +
      questionLinks(row.item_ids) +
      details("history", row),
  );
}
function caseRow(row) {
  return card(
    esc(row.subject || row.id),
    esc(row.notes),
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
      () => go(current.op, { filters: filter }),
      "",
      'aria-pressed="' +
        (JSON.stringify(filter) ===
          JSON.stringify(Object.fromEntries(Object.entries(f).filter(([key]) => key !== "search")))) +
        '"',
    );
  let tabs = tab("all");
  if (current.op === "letters")
    tabs += ["send_now", "sent", "blocked", "replied", "closed", "unclear"]
      .map((plan) => tab(plan, { plan }))
      .join("");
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
  if (op === "letters") return filters() + cards(letter);
  if (op === "cases") return filters() + cards(caseRow);
  if (op === "researchers")
    return (
      hint(t("byActor")) +
      cards((r) =>
        entry("actor", actorName(r.actor), r.date, n(r.count), () =>
          go("questions", { filters: { actor: r.actor } }),
        ),
      )
    );
  return (
    (op === "questions" ? filters() : "") +
    '<form class="filters" id="search"><input aria-label="' +
    t("search") +
    '" value="' +
    esc(current.filters?.search) +
    '" type="search"><button class="secondary">' +
    t("search") +
    "</button></form>" +
    cards(questionRow)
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
function question() {
  const d = report.detail,
    r = report.task;
  let task = "";
  if (r)
    task = panel(
      "queue",
      hint(t(r.status) + " · " + esc(r.source)) +
        (r.status === "claimed" ? esc(r.instruction) : editor(r, "edit")),
      jump("queue", t("queue") + arrow),
    );
  else if (d.status === "ai" && !report.stale) task = panel("queue", hint(esc(d.source)), editor(d, "add"));
  const assessment = d.assessment
    ? evidence({
        actor: d.assessment.actor,
        date: d.assessment.date,
        source: d.assessment.source,
        reason: d.assessment.reason,
        references: d.assessment.references,
        reopen: d.assessment.reopen,
      })
    : hint(t("unknown"));
  const summary = panel(
    "assessment",
    "<b>" +
      t(d.status) +
      "</b>" +
      hint([d.engine_status, d.reason, d.next_step, d.access_reason].filter(Boolean).map(esc).join(" · ")) +
      (d.stale ? hint(t("stale")) : "") +
      assessment,
  );
  const people = d.people.map((p) => esc(p.name) + " · " + esc(p.id)).join("<br>");
  const searches = d.logs
    .map((log) =>
      card(
        esc(log.volume_id || log.id),
        [log.date, log.match, log.outcome].filter(Boolean).map(esc).join(" · "),
        esc(log.text) + details("details", log),
      ),
    )
    .join("");
  return pair(
    "<div>" +
      summary +
      task +
      panel("people", people + details("records", d.records)) +
      panel("letters", d.letters.map(letter).join("") || empty()) +
      "</div>",
    "<div>" +
      panel("sources", evidence(d.sources) + evidence(d.source_errors)) +
      panel("logs", (d.stalled ? hint(t("stalled")) : "") + (searches || empty())) +
      panel("cases", d.cases.map(caseRow).join("") || empty()) +
      panel("history", details("events", d.events) + details("history", d.history)) +
      "</div>",
  );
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
  return (
    pair(
      panel("queue", tasks, report.can_undo ? btn("undo", t("undo"), () => write("undo")) : ""),
      panel("history", history),
    )
  );
}
function draw() {
  actions = [];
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
    jump("queue", t("queue") + " · " + n(report.queued), {}, "");
  $("nav").innerHTML = routes
    .map((k) =>
      jump(k, t(k), k === "branches" ? { by: "branch" } : {}, "", k, k === op ? 'aria-current="page"' : ""),
    )
    .join("");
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
  const page =
    { home: dashboard, branches: dashboard, people: () => cards(profile), quality, ontology, fs, question, queue }[
      op
    ] || listing;
  const title = op === "question" ? esc(report.detail.title) : t(op === "home" ? "overview" : op);
  view.innerHTML =
    '<div class="cap"><h1 tabindex="-1">' +
    title +
    "</h1>" +
    (position ? btn("back", "← " + t("back"), () => history.back()) : "") +
    "</div>" +
    scopeBar() +
    page();
}
function reset() {
  token = lang = current = report = null;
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
    reset();
    throw new Error("auth");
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
      ["auth", "conflict", "refreshFailed"].includes(err.message) ? err.message : "error",
      lang || "en",
    );
    $("#error").scrollIntoView();
  } finally {
    busy = false;
    $("main").setAttribute("aria-busy", "false");
  }
}
async function navigate(next, mode = "push", result = null) {
  const data = result || (await request("/api", next));
  // Only opaque navigation IDs enter browser history. All search terms stay in memory.
  if (mode === "push") {
    if (current) position++;
    pages.splice(position);
    const id = crypto.randomUUID();
    if (current) history.pushState(id, "");
    else history.replaceState(id, "");
    pages.push({ id, next });
  } else pages[position].next = next;
  current = next;
  report = data;
  const locale = data.locale?.slice(0, 2);
  lang ??= Object.hasOwn(languages, locale) ? locale : "en";
  draw();
  $("#login").hidden = true;
  $("#app").hidden = false;
  view.querySelector("h1").focus({ preventScroll: true });
  window.scrollTo(0, 0);
}
function go(op, opts = {}) {
  return navigate({ op, scope: scope(), ...opts });
}
window.addEventListener("popstate", (event) => {
  const index = pages.findIndex((p) => p.id === event.state);
  if (!token || index < 0) return reset();
  run(async () => {
    position = index;
    await navigate(pages[index].next, "replace");
  });
});
async function refresh() {
  const button = $('[data-action="refresh"]');
  button.disabled = true;
  button.textContent = label("refreshing", lang);
  try {
    const updated = await request("/api", { op: "refresh" });
    if (current.op === "home" && !Object.keys(scope()).length && !current.by && !current.sort && !current.offset) {
      await navigate(current, "replace", updated);
      $("#session span").prepend(label("updated", lang) + " · ");
      return;
    }
  } finally {
    button.disabled = false;
    button.textContent = label("refresh", lang);
  }
  try {
    await navigate(current, "replace");
  } catch {
    await navigate({ op: "home" }, "replace");
  }
  $("#session span").prepend(label("updated", lang) + " · ");
}
async function write(op, payload = {}) {
  const data = await request("/api", { op, ...payload, revision: report.revision });
  await navigate({ op: "queue", scope: scope() }, current.op === "queue" ? "replace" : "push", data);
}
async function signout() {
  const logout = request("/logout", {});
  reset();
  await logout;
}
$("main").addEventListener("click", (event) => {
  const button = event.target.closest("[data-idx]");
  if (button) run(actions[button.dataset.idx]);
});
$("main").addEventListener("change", (event) => {
  const el = event.target;
  if (el.id === "lang")
    run(() => {
      lang = el.value;
      draw();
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
    if (form.id === "search")
      return go(current.op, { filters: { ...current.filters, search: form.querySelector("input").value } });
    const { op, item, claim } = form.dataset;
    const text = form.querySelector("textarea").value;
    return write(op, {
      item_id: item,
      ...(op === "release" ? { claim_id: claim, reason: text } : { instruction: text }),
    });
  });
});
