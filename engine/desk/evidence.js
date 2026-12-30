const svg = (d) => '<svg viewBox="0 0 24 24" aria-hidden="true">' + d + "</svg>";
const line = (d) => '<path d="' + d + '"/>';
const eventTypes = {
  birth: svg('<circle cx="12" cy="12" r="9"/>' + line("M9 10h.2M15 10h.2M9 15q3 3 6 0M11 3q5 3 1 4")),
  death: svg(line("M5 21V10a7 7 0 0 1 14 0v11M3 21h18M12 7v9M9 10h6")),
  baptism: svg(line("M12 2Q5 11 5 14a7 7 0 0 0 14 0q0-3-7-12M9 14q0 3 3 3")),
  marriage: svg(
    '<circle cx="8" cy="13" r="6.3"/><circle cx="16" cy="13" r="6.3"/>' + line("M13 4l3-2 3 2-3 3z"),
  ),
  burial: svg(
    line("M2 19q10-4 20 0M12 16V9M12 15q-6 0-7-5 5 0 7 5M12 14q6 0 7-5-5 0-7 5") +
      '<circle cx="12" cy="6" r="3"/>',
  ),
  census: svg('<rect x="3" y="3" width="18" height="18" rx="2"/>' + line("M3 8h18M9 8v13M3 14h18")),
  residence: svg(line("M2 11L12 3l10 8M5 9v12h14V9M10 21v-7h4v7")),
  occupation: svg('<rect x="2" y="7" width="20" height="14" rx="2"/>' + line("M8 7V3h8v4M2 13h20M12 12v3")),
};

const states = {
  ok: ["eventOk", "✓"],
  partial: ["eventPartial", "!"],
  absent: ["eventAbsent", "×"],
  na: ["eventNa", "–"],
};
export function eventLabel(t, k) {
  return t(k === "occupation" ? "eventJob" : "tree" + k[0].toUpperCase() + k.slice(1));
}
function mark(state) {
  return `<i aria-hidden="true" class="eventMark ev-${state}">${states[state][1]}</i>`;
}
export function eventControls({ t, esc, btn, n, report, request, go, current, localDate }) {
  const status = (s) => t(states[s][0]);
  const title = (k) => eventLabel(t, k);
  function legend() {
    return `<div class="eventLegend">${Object.keys(states)
      .map((s) => `<span>${mark(s)} ${status(s)}</span>`)
      .join("")}</div>`;
  }
  function icons(pid) {
    const item = report.states?.[pid];
    if (!item) return "";
    return `<span class="eventIcons">${Object.keys(eventTypes)
      .filter((k) => item[k])
      .map((k) => {
        const state = item[k],
          text = title(k) + " · " + status(state);
        return btn(
          "eventIcon",
          eventTypes[k] + mark(state),
          () => inspect(pid, k),
          "eventIcon ev-" + state,
          `data-person="${esc(pid)}" data-kind="${k}" aria-label="${text}"`,
        );
      })
      .join("")}</span>`;
  }
  function coverage(data) {
    if (!data) return "";
    return `<div class="eventCoverage">${legend()}${Object.entries(data)
      .map(([k, counts]) => {
        const yes = counts.ok + counts.partial + counts.absent,
          total = yes + counts.na;
        return `<details><summary><span>${title(k)}</span><span class="eventBar" aria-hidden="true">${Object.keys(
          states,
        )
          .map((s) => `<i class="ev-${s}" style="width:${(100 * counts[s]) / (total || 1)}%"></i>`)
          .join("")}</span><b>${yes ? n(counts.ok) + " / " + n(yes) : "—"}</b></summary><p>${Object.keys(
          states,
        )
          .map((s) => status(s) + " · " + n(counts[s]))
          .join(" · ")}</p></details>`;
      })
      .join("")}<small>${t("eventRate")}</small></div>`;
  }
  const cached = new Map();
  function load(pid, kind, offset) {
    const key = JSON.stringify([pid, kind, offset]);
    if (!cached.has(key))
      cached.set(
        key,
        request("/api", { op: "event", value: pid, filters: { event: kind }, offset }).catch((e) => {
          cached.delete(key);
          throw e;
        }),
      );
    return cached.get(key);
  }
  const fact = (e) =>
    [
      localDate(e.date_iso || "") || e.orig_date || e.year,
      e.place,
      e.kind === "occupation" ? e.occupation : e.detail,
      e.conflict_note,
    ]
      .filter(Boolean)
      .map(esc)
      .join(" · ");
  const recordLabel = (r) =>
    [r.title || r.volume || r.volume_id || t("records"), r.scan].filter(Boolean).map(esc).join(" · ");
  function brief(data, k) {
    return `<strong>${esc(data.name)} · ${title(k)}</strong><div>${mark(data.states[k])} ${status(data.states[k])}</div>`;
  }
  let dismiss;
  function mount(view) {
    const tip = document.createElement("div");
    tip.className = "eventTip";
    tip.setAttribute("role", "tooltip");
    tip.hidden = true;
    view.append(tip);
    let active, timer;
    function hide() {
      active = null;
      clearTimeout(timer);
      tip.hidden = true;
    }
    function show(e) {
      const b = e.target.closest(".eventIcon");
      if (!b || active === b) return;
      hide();
      active = b;
      timer = setTimeout(async () => {
        const k = b.dataset.kind;
        try {
          const data = await load(b.dataset.person, k, 0);
          if (active !== b || !b.isConnected) return;
          const item = data.events.rows.find((row) => row.state === data.states[k]) || data.events.rows[0];
          const question = data.questions.rows[0];
          tip.innerHTML =
            brief(data, k) +
            (item ? `<div>${fact(item)}</div>${item.records.slice(0, 2).map(recordLabel).join(" · ")}` : "") +
            (question ? `<div>${t("question")} · ${esc(question.title)}</div>` : "");
          tip.hidden = false;
          const r = b.getBoundingClientRect();
          tip.style.left = Math.max(6, Math.min(innerWidth - tip.offsetWidth - 7, r.left - 60)) + "px";
          tip.style.top =
            Math.max(4, r.top > tip.offsetHeight + 6 ? r.top - tip.offsetHeight - 6 : r.bottom + 6) + "px";
        } catch {
          hide();
        }
      }, 160);
    }
    view.onmouseover = show;
    view.onfocusin = show;
    view.onmouseout = (e) => {
      if (active && !active.contains(e.relatedTarget)) hide();
    };
    view.onfocusout = hide;
    view.onkeydown = (e) => {
      if (e.key === "Escape") {
        hide();
        if (e.target.closest(".eventPane,.eventIcon")) dismiss?.();
      }
    };
    view.onpointerdown = hide;
    view.onclick = hide;
    if (current.openEvent && view.querySelector(".eventPane")) {
      const { pid, k, offset } = current.openEvent;
      return inspect(pid, k, offset, true);
    }
  }
  async function inspect(pid, k, offset = 0, restore = false) {
    const pane = document.querySelector(".treeDetail .eventPane");
    const trigger = [...document.querySelectorAll(".eventIcon")].filter(
      (b) => b.dataset.person === pid && b.dataset.kind === k,
    );
    const origin = trigger.find((b) => b === document.activeElement) || trigger[0];
    const data = await load(pid, k, offset).catch(() => null);
    if (pane && !pane.isConnected) return;
    const old = document.querySelector("dialog.eventInfo");
    if (old) old.close();
    const box = document.createElement(pane ? "div" : "dialog");
    if (pane) {
      current.openEvent = { pid, k, offset };
      document.querySelectorAll(".eventIcon[aria-pressed]").forEach((b) => b.removeAttribute("aria-pressed"));
      trigger.forEach((b) => b.setAttribute("aria-pressed", true));
      box.tabIndex = -1;
      box.setAttribute("role", "region");
      dismiss = () => {
        delete current.openEvent;
        pane.replaceChildren();
        dismiss = null;
        trigger.forEach((b) => b.removeAttribute("aria-pressed"));
        origin?.focus({ preventScroll: true });
      };
    }
    const close = () => (pane ? dismiss() : box.close());
    box.className = "eventInfo";
    box.setAttribute("aria-label", title(k));
    const open = (tab, record) => {
      if (!pane) box.close();
      return go("person", { value: pid, tab, record, recordKind: k });
    };
    box.innerHTML = !data
      ? t("eventError") +
        " " +
        btn("retryEvent", t("eventRetry"), () => inspect(pid, k, offset)) +
        btn("dismissEvent", t("eventClose"), close)
      : `<div class="cap"><h2>${brief(data, k)}</h2>${btn("dismissEvent", t("eventClose"), close)}</div>` +
        data.events.rows
          .map(
            (e) =>
              `<div class="eventFact">${mark(e.state)} ${fact(e)}<div>${e.records.map((r) => btn("eventSource", recordLabel(r), () => open("records", r.id))).join(" ")}</div></div>`,
          )
          .join("") +
        (offset ? btn("earlierEvent", t("previous"), () => inspect(pid, k, offset - 12)) : "") +
        (offset + 12 < data.events.total
          ? btn("laterEvent", t("next"), () => inspect(pid, k, offset + 12))
          : "") +
        (data.questions.rows.length
          ? `<h3>${t("eventQuestions")}</h3>` +
            data.questions.rows.map((q) => `<p>${esc(q.title)}<br>${esc(q.next_step)}</p>`).join("")
          : "") +
        btn("eventProfile", t("treeProfile"), () => open("life"), "secondary");
    if (pane) {
      pane.replaceChildren(box);
      if (!restore) box.focus({ preventScroll: innerWidth > 850 });
      return;
    }
    document.querySelector("#view").append(box);
    box.onclose = () => box.remove();
    box.showModal();
  }
  return { icons, legend, coverage, mount, mark, status, title, fact };
}
