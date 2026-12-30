// Private profile sections share the current visit. Only the selected record loads media.
export function profileSections({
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
}) {
  const { person: p, searches } = report;
  let viewer, returnTo;
  const parts = { life: "lifeTab", records: "records", checks: "checksTab", searches: "researchTab" };
  const sourceTitle = (r) => esc(r.title || r.volume || t("records"));
  const when = (value) => esc(localDate(value));
  const refLabel = (r) => sourceTitle(r) + (r.scan ? " · " + t("historyScan") + " " + esc(r.scan) : "");
  function tabs(life, checks) {
    const content = { life, checks, records: '<section id="viewer"></section>', searches: historyTable() };
    return (
      '<div class="profileNav">' +
      Object.entries(parts)
        .map(([id, k]) =>
          btn(
            "profile-" + id,
            t(k) +
              (id === "records"
                ? " · " + n(report.record_count)
                : id === "searches"
                  ? " · " + n(searches.total)
                  : ""),
            () => select(id),
            "profileTab",
            `aria-controls="panel-${id}"`,
          ),
        )
        .join("") +
      "</div>" +
      Object.entries(content)
        .map(([id, body]) => `<div id="panel-${id}" hidden>${body}</div>`)
        .join("")
    );
  }
  async function select(id, initial = false) {
    current.tab = id;
    for (const key of Object.keys(parts)) {
      document.querySelector("#panel-" + key).hidden = key !== id;
      document
        .querySelector("[data-action=profile-" + key + "]")
        .setAttribute("aria-pressed", String(key === id));
    }
    if (id === "records" && !viewer.childElementCount) await load(current.record);
    if (!initial && id === "searches" && returnTo?.isConnected) {
      returnTo.focus();
      returnTo = null;
    }
  }
  function mount() {
    viewer = document.querySelector("#viewer");
    return select(current.tab || "life", true);
  }
  function sourceLink(r, kind, action = "historySource") {
    return btn(action, refLabel(r), async () => {
      returnTo = document.activeElement;
      viewer.replaceChildren();
      current.record = r.id;
      current.recordKind = kind;
      await select("records", true);
      viewer.querySelector(".recordSlide")?.focus();
    });
  }
  function inspectSearch(log = searches.warning) {
    if (!log) return "";
    return btn("inspectSearch", t("historyReview"), async () => {
      if (!searches.rows.some((r) => r.id === log)) {
        await navigate(
          { ...current, tab: "searches", filters: { ...current.filters, section: "searches", log } },
          "replace",
        );
      } else await select("searches", true);
      const target = [...document.querySelectorAll(".findingRow")].find((el) => el.dataset.log === log);
      target?.focus();
    });
  }
  function timeline() {
    return (
      (report.timeline
        .map(
          (e) => `<div class="lifeEntry">
 <b>${ev.mark(e.state)} ${ev.title(e.kind)}</b><span>${ev.fact(e)}<small>${ev.status(e.state)}</small>
 ${e.records.map((r) => sourceLink(r, e.kind, "lifeSource")).join(" · ")}</span></div>`,
        )
        .join("") || empty()) + chunk("timeline", report.timeline_total, "section")
    );
  }
  const purposes = {
    birth: "treeBirth",
    marriage: "treeMarriage",
    death: "treeDeath",
    parents: "treeParentField",
  };
  const types = {
    register: "historyRegister",
    index: "treeIndex",
    catalog: "historyCatalog",
    compiled: "historyCompiled",
  };
  function comparison(ref) {
    const tree = ref.tree,
      value = ref.date || ref.year;
    if (!tree?.date || !value) return "";
    const dates = [String(tree.date), String(value)].sort((a, b) => a.length - b.length);
    if (dates[0] === dates[1] || (/^\d{4}(-\d{2})?$/.test(dates[0]) && dates[1].startsWith(dates[0] + "-")))
      return "";
    return (
      `<div class="dates"><div>${t("historyTree")}<b>${when(tree.date)}</b></div><div>${t("historyEntry")}<b><em>${when(value)}</em></b></div></div>` +
      tree.records.map((r) => sourceLink(r, ref.kind)).join(" · ")
    );
  }
  function historyRow(row) {
    const { coverage, references, volume } = row;
    const possible = row.match === "possible";
    const title = row.multiple
      ? t("historyMany")
      : [
          ...new Set(
            coverage
              .flatMap((c) => c.purpose || [])
              .map((k) => purposes[k])
              .filter(Boolean),
          ),
        ]
          .map(t)
          .join(", ") || t("search");
    const event =
      `<b>${title}</b><span>${esc(p.full_name)}</span>` +
      coverage.map((c) => `<span>${joinText([c.collection, c.years])}</span>`).join("");
    const source =
      joinText([volume?.archive, volume?.title, row.scans && t("historyScan") + " " + row.scans]) +
      (coverage
        .map(
          (c) =>
            `<span>${joinText([c.repository, c.ref, types[c.checked] && t(types[c.checked]), c.pages && t("historyPages") + " " + c.pages])}</span>`,
        )
        .join("") || hint(t("historyMissing"))) +
      references.map((r) => (r.linked ? sourceLink(r, r.kind) : `<span>${refLabel(r)}</span>`)).join(" ");
    const outcome = row.negative
      ? "historyNegative"
      : row.multiple
        ? "historyUnknown"
        : {
            found: "historyFound",
            limited: "historyLimited",
            mixed: "historyMixed",
            found_elsewhere: "historyElsewhere",
            not_found: row.searched ? "historyLimited" : "historyUnknown",
          }[row.outcome] || "historyUnknown";
    const note = [row.result, row.text].filter(Boolean).map(esc).join("\n");
    const excerpt =
      !row.multiple && !possible && row.searched && row.text
        ? esc(row.text.slice(0, 160)) + (row.text.length > 160 ? "…" : "")
        : "";
    const result =
      `<strong>${t(outcome)}</strong>` +
      (possible ? `<span class="unclear">${t("historyLimit")}</span>` : "") +
      coverage
        .map(
          (c) =>
            `<span>${joinText([c.access === "blocked" && t("historyBlocked"), c.gaps, !row.multiple && c.note])}</span>`,
        )
        .join("") +
      (row.multiple ? "" : references.map(comparison).join("")) +
      (excerpt ? `<span>${excerpt}</span>` : "") +
      (note && excerpt !== note
        ? `<details class="original"><summary>${t("historyNote")}</summary><p>${note}</p></details>`
        : "");
    return `<tr class="findingRow" tabindex="-1" data-log="${esc(row.id)}"><th scope="row">${event}</th><td>${source}</td><td>${result}</td><td class="logged" data-label="${t("historyDate")}">${when(row.date) || "—"}</td></tr>`;
  }
  function historyTable() {
    if (!searches.total) return empty();
    const groups = ["confirmed", "possible"]
      .map((match) => {
        const rows = searches.rows.filter((r) => r.match === match);
        const mentions = match === "possible";
        return rows.length
          ? `<tbody><tr class="group${mentions ? " mentions" : ""}"><th colspan="4" scope="rowgroup">${t(mentions ? "historyPossible" : "historyLinked")} · ${n(rows.length)}</th></tr>${rows.map(historyRow).join("")}</tbody>`
          : "";
      })
      .join("");
    return `<section id="history"><table class="historyTable"><caption>${t("historyTitle")}</caption>
 <colgroup><col style="width:22%"><col style="width:31%"><col><col class="logcol"></colgroup>
 <thead><tr>${["historyEvent", "historySource", "historyResult", "historyDate"].map((k) => `<th scope="col" class="${k === "historyDate" ? "logged" : ""}">${t(k)}</th>`).join("")}</tr></thead>${groups}</table>
 ${chunk("searches", searches.total, "section")}${details("historyTech", searches.rows)}</section>`;
  }

  const roles = {
    principal: "treePrincipal",
    bride: "treeBride",
    groom: "treeGroom",
    witness: "treeAsWitness",
    godparent: "treeAsGodparent",
    household_head: "treeHead",
    resident: "treeResident",
    mentioned: "historyPossible",
  };
  const button = (key, text, attrs = "") =>
    `<button type="button" class="secondary" data-action="${key}" ${attrs}>${text}</button>`;
  async function load(id = "", offset = 0) {
    const host = viewer;
    try {
      const data = await request("/api", { op: "record", value: p.id, filters: { record: id }, offset });
      if (!host.isConnected) return;
      if (!data.record) {
        host.innerHTML = empty();
        return;
      }
      if (current.record !== data.record.id) delete current.recordKind;
      current.record = data.record.id;
      render(data);
    } catch (error) {
      if (!host.isConnected) return;
      host.innerHTML =
        hint(t("recordUnavailable")) +
        button("retryRecord", t("eventRetry")) +
        button("firstRecord", t("recordPick"));
      host.querySelector("button").onclick = () => run(() => load(id, offset));
      host.querySelector("button:last-child").onclick = () => run(() => load());
    }
  }
  function render({ record: r, rows, start, offset, total }) {
    const options = rows
      .map((entry, i) => option(entry.id, n(start + i + 1) + " · " + refLabel(entry), entry.id === r.id))
      .join("");
    const orig = r.orig_text || "";
    const unique = (text) => text && orig.includes(text) && orig.indexOf(text) === orig.lastIndexOf(text);
    const passages = r.marks.filter(
      (m) => unique(m.text) && r.marks.filter((x) => x.text === m.text).length === 1,
    );
    // A trade can share an event's date. Match the occupational wording itself.
    const candidates = (f) =>
      (f.kind === "occupation" ? [f.detail] : [f.original, f.date, f.year]).filter(Boolean).map(String);
    const facts = r.facts.map((f) => {
      const value = candidates(f).find(
        (text) => unique(text) && r.facts.every((other) => other === f || !candidates(other).includes(text)),
      );
      const match = Boolean(value);
      const region = match
        ? passages.filter((m) => m.text.includes(value) && (!m.person_id || m.person_id === p.id))
        : [];
      return {
        kind: f.kind,
        text: region.length === 1 ? region[0].text : match ? value : "",
        mark: region.length === 1 ? region[0] : null,
        label: ev.title(f.kind) + " · " + joinText([localDate(f.date) || f.year, f.place, f.detail]),
      };
    });
    const choices = [...facts, ...passages.map((mark) => ({ text: mark.text, mark, label: esc(mark.text) }))];
    const reading = (k, value) => (value ? `<h3>${t(k)}</h3><p class="reading">${esc(value)}</p>` : "");
    const metadata = joinText([
      localDate(r.date) || r.year,
      ...new Set(r.facts.map((f) => f.place)),
      r.archive,
      r.volume,
      r.scan && t("historyScan") + " " + r.scan,
    ]);
    const media = r.image
      ? `<div class="scanTools">
 ${button("smallerRecord", "−", `aria-label="${t("treeOut")}"`)}
 ${button("resetRecord", "100%", `aria-label="${t("recordReset")}"`)}
 ${button("zoomRecord", "+", `aria-label="${t("treeIn")}"`)}</div>
 <div class="scanWindow" tabindex="0"><div class="scanPaper"><img alt="${sourceTitle(r)}" draggable="false"><i hidden></i></div></div>`
      : hint(t("recordNoScan"));
    viewer.innerHTML = `<div class="slideBar">
 ${button("previousRecord", t("previous"), offset ? "" : "disabled")}<b aria-live="polite">${n(offset + 1)} / ${n(total)}</b>
 ${button("nextRecord", t("next"), offset + 1 >= total ? "disabled" : "")}
 <select aria-label="${t("recordPick")}">${options}</select>
 ${button("fullRecord", t("recordFull"))}</div>
 <article class="recordSlide" tabindex="-1">
 <h2>${sourceTitle(r)}</h2>${hint(metadata)}${r.roles.length ? t("role") + " · " + r.roles.map((v) => t(roles[v] || v)).join(" · ") : ""}${r.relationships.length ? hint(t("recordRelationship") + " · " + r.relationships.map(t).join(", ")) : ""}
 <div class="readingGrid"><div class="passages">
 ${choices
   .map(
     ({ label, mark }, i) =>
       (i === facts.length ? `<h3>${t("recordPassages")}</h3>` : "") +
       button(
         i < facts.length ? "recordFact" : "passage",
         label + (mark?.uncertain ? " · " + t("recordUncertain") : ""),
         `data-choice="${i}"`,
       ),
   )
   .join("")}
 <div class="readingHint" role="status"></div></div>
 <div>${media}<h3>${t("recordText")}</h3><p class="reading originalText"></p>
 ${reading("recordTranslation", r.translation_text)}${reading("recordSummary", r.summary)}
 ${reading("recordUncertain", r.reading_note)}</div></div></article>`;
    const find = (key) => viewer.querySelector("[data-action=" + key + "]");
    const slide = viewer.querySelector(".recordSlide"),
      paper = viewer.querySelector(".scanPaper");
    const selectRecord = viewer.querySelector("select");
    let zoom = 1;
    function scale(next) {
      zoom = Math.max(1, Math.min(next, 5));
      paper.style.width = zoom * 100 + "%";
      find("resetRecord").textContent = zoom * 100 + "%";
      find("smallerRecord").disabled = zoom === 1;
      find("zoomRecord").disabled = zoom === 5;
    }
    if (paper) {
      const img = paper.querySelector("img");
      img.onerror = () => {
        paper.parentElement.innerHTML = hint(t("recordNoScan"));
        viewer.querySelector(".scanTools").hidden = true;
      };
      img.src = "data:image/jpeg;base64," + r.image;
      find("zoomRecord").onclick = () => scale(zoom + 0.5);
      find("smallerRecord").onclick = () => scale(zoom - 0.5);
      find("resetRecord").onclick = () => scale(1);
      scale(1);
    }
    const controls = viewer.querySelectorAll("[data-choice]");
    function choose(index) {
      const { mark, text, kind } = choices[index] || {};
      current.recordKind = kind;
      controls.forEach((b, i) => b.setAttribute("aria-pressed", String(index === i)));
      const at = text ? orig.indexOf(text) : -1;
      viewer.querySelector(".originalText").innerHTML =
        at < 0
          ? esc(orig) || t("recordNoText")
          : esc(orig.slice(0, at)) + "<mark>" + esc(text) + "</mark>" + esc(orig.slice(at + text.length));
      viewer.querySelector(".readingHint").innerHTML = mark ? esc(mark.note) : t("recordNoMark");
      if (!paper) return;
      const box = paper.querySelector("i");
      box.hidden = !mark;
      if (mark) {
        const [x, y, right, bottom] = mark.box;
        box.className = "scanBox";
        Object.assign(box.style, {
          left: x * 100 + "%",
          top: y * 100 + "%",
          width: (right - x) * 100 + "%",
          height: (bottom - y) * 100 + "%",
        });
        if (zoom > 1) box.scrollIntoView({ block: "nearest", inline: "nearest" });
      }
    }
    controls.forEach((b, i) => (b.onclick = () => choose(i)));
    choose(
      Math.max(
        0,
        facts.findIndex((f) => f.kind === current.recordKind),
      ),
    );
    const move = (step) => {
      if (offset + step < 0 || offset + step >= total) return;
      run(async () => {
        await load("", offset + step);
        viewer.querySelector(".recordSlide")?.focus({ preventScroll: true });
      });
    };
    find("previousRecord").onclick = () => move(-1);
    find("nextRecord").onclick = () => move(1);
    selectRecord.onchange = () =>
      run(async () => {
        await load(selectRecord.value);
        viewer.querySelector("select")?.focus();
      });
    slide.onkeydown = (e) => {
      if (zoom > 1 || !["ArrowLeft", "ArrowRight"].includes(e.key)) return;
      e.preventDefault();
      move(e.key === "ArrowLeft" ? -1 : 1);
    };
    let touch;
    slide.addEventListener(
      "touchstart",
      (e) => {
        touch = zoom === 1 && e.touches.length === 1 ? e.touches[0] : null;
      },
      { passive: true },
    );
    slide.addEventListener("touchend", (e) => {
      if (!touch || zoom !== 1) return;
      const dx = e.changedTouches[0].clientX - touch.clientX,
        dy = e.changedTouches[0].clientY - touch.clientY;
      if (Math.abs(dx) > Math.max(55, Math.abs(dy) * 2)) move(dx > 0 ? -1 : 1);
      touch = null;
    });
    find("fullRecord").onclick = () => {
      const dialog = document.createElement("dialog");
      dialog.className = "recordFull";
      dialog.innerHTML = button("closeRecord", t("eventClose"));
      viewer.append(dialog);
      dialog.append(slide);
      dialog.querySelector("button").onclick = () => dialog.close();
      dialog.onclose = () => {
        viewer.append(slide);
        dialog.remove();
      };
      dialog.showModal();
    };
  }
  return { tabs, mount, timeline, inspectSearch };
}
