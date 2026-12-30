const roles = {
  residence: "treeResidence",
  birth: "treeBirth",
  baptism: "treeBaptism",
  marriage: "treeMarriage",
  witness: "treeWitness",
};
const fields = {
  surname: ["treeSurname", "treeAllNames", "treeNoName"],
  branch: ["treeBranch", "allBranches"],
  area: ["treeArea", "treeAllAreas", "treeNoArea"],
  place: ["treePlace", "treeAllPlaces", "treeUnplaced"],
  role: ["treeRole", "treeAny"],
};
const tabs = { groups: "treeGroups", branches: "branches", places: "treePlaces", index: "treeIndex" };
const $ = (sel) => document.querySelector(sel);
const years = (p) => `${p.birth ?? "?"} – ${p.death ?? "?"}`;

function miniature(families) {
  const dated = families.map((h) => h.year).filter(Boolean);
  return `<svg viewBox="0 0 256 106" aria-hidden="true">${families
    .map((h, i) => {
      const y = h.year
        ? 10 +
          Math.round(
            (26 * (h.year - Math.min(...dated))) / Math.max(1, Math.max(...dated) - Math.min(...dated)),
          )
        : 22;
      const x = 32 + 64 * i,
        kids = Math.min(5, h.children),
        parents = Math.min(2, h.adults);
      const dot = (x, y) => `<circle cx="${x}" cy="${y}" r="4.3"/>`;
      const line = (d) => `<path d="${d}" stroke="currentColor" fill="none" stroke-width="2"/>`;
      const row = (size, y) =>
        Array.from({ length: size }, (_, j) =>
          dot(x + (j - (size - 1) / 2) * (size === 2 ? 30 : 11), y),
        ).join("");
      const bar = kids === 2 ? 15 : (kids - 1) * 5.5;
      return `<g class="treeTone${i}">${parents === 2 ? line(`M${x - 15},${y}h30`) : ""}${parents && kids ? line(`M${x},${y}v21 M${x - bar},${y + 21}h${bar * 2}`) + Array.from({ length: kids }, (_, j) => line(`M${x + (j - (kids - 1) / 2) * (kids === 2 ? 30 : 11)},${y + 21}v14`)).join("") : ""}${row(parents, y) + row(kids, parents ? y + 35 : y)}${h.children > 5 ? `<text x="${x}" y="${y + 54}" text-anchor="middle">+${h.children - 5}</text>` : ""}</g>`;
    })
    .join("")}</svg>`;
}

export function explorer(ui) {
  const { current: c, report: r, btn, t, n, esc, option, groupName, run, navigate, request, hint } = ui;
  const f = r.filters,
    mode = r.mode,
    page = r.page;
  const base = Object.fromEntries(
    [...Object.keys(fields), "search"].filter((k) => f[k]).map((k) => [k, f[k]]),
  );
  const visit = (kind, filters = base, other = {}) =>
    navigate({ op: "tree", kind, filters, scope: {}, ...other });
  const filter = (key, value) => {
    const next = { ...base, [key]: value };
    if (key === "area" && value && f.place && r.selected_area !== value) delete next.place;
    return visit(next.search ? "people" : "groups", next);
  };
  const clear = () => btn("clearTree", t("treeClear"), () => visit("groups", {}));
  const label = (k, v) =>
    v === "?" ? t(fields[k][2]) : k === "branch" && v === "Unmatched" ? t("unmatched") : esc(v);
  function selector(k) {
    const [title, all] = fields[k];
    let choices;
    if (k === "role")
      choices = Object.entries(roles)
        .map(([v, key]) => option(v, t(key), f[k] === v))
        .join("");
    else {
      const { rows, total } = r.options[k];
      choices = rows.map((o) => option(o.key, label(k, o.label), f[k] === o.key)).join("");
      if (f[k] && !rows.some((o) => o.key === f[k])) choices += option(f[k], label(k, r.active[k]), true);
      if (rows.length < total) choices += option("::more::", t("treeMore"), false);
    }
    return `<label>${t(title)}<select id="tree-${k}" class="${f[k] ? "applied" : ""}">${option("", t(all), !f[k])}${choices}</select></label>`;
  }
  function pagination(start, total, limit, move, title = "") {
    if (total <= limit) return "";
    return `<div class="treePager">${title}${start ? btn("treePrevious", "← " + t("previous"), () => move(Math.max(0, start - limit))) : ""}<span>${n(start + 1)}–${n(Math.min(start + limit, total))} / ${n(total)}</span>${start + limit < total ? btn("treeNext", t("next") + " →", () => move(start + limit)) : ""}</div>`;
  }
  const openGroup = (gs, gp) => visit("homes", { ...base, gs, gp });
  const openPerson = (id, home = "") =>
    visit("graph", home ? { ...f, home, center: id } : base, { value: id });
  const counts = (v, k) =>
    `<span><b>${n(v)}</b> ${t(v === 1 && k === "people" ? "treePerson" : v === 1 && k === "treeHouseholds" ? "treeHousehold" : k)}</span>`;
  function groups() {
    return `<div class="treeGroups">${page.rows
      .map((g) =>
        btn(
          "treeGroup",
          `<span class="groupTitle"><b>${label("surname", g.label)}</b> · ${label("place", g.town)}</span>` +
            miniature(g.preview) +
            `<span class="treeStats">${counts(g.count, "people")}<span>${n(g.households)} ${t("treeHouseholds")} →</span></span><small>${t("treeGaps")} · ${n(g.gaps)}</small>`,
          () => openGroup(g.surname, g.place),
          "treeGroup",
        ),
      )
      .join("")}</div>`;
  }
  function homes() {
    return page.rows
      .map((h) =>
        btn(
          "treeHome",
          `<span><b>${esc(h.title)}</b> · ${h.year ?? "?"}<small>${esc(h.address || "")}</small></span><span>${counts(h.count, "treeMatched")} · ${counts(h.total, "treeMembers")} →</span>`,
          () => openPerson(h.focus, h.key),
          "treeLine treeHome",
        ),
      )
      .join("");
  }
  function branches() {
    return page.rows
      .map((g) =>
        btn(
          "treeBranchRow",
          `<b>${g.parent ? "↳ " : ""}${groupName(g)}</b><span>${counts(g.count, "people")} · ${counts(g.surnames, "treeSurname")} · ${counts(g.places, "treePlaces")}</span><small>${t("treeGaps")} · ${n(g.gaps)} →</small>`,
          () => filter("branch", g.key),
          "treeLine",
        ),
      )
      .join("");
  }
  function places() {
    const dots = r.markers
      .map((m) => {
        const title = m.towns === 1 ? esc(m.label) : n(m.towns) + " " + t("treePlaces");
        return btn(
          "treeMarker",
          `${n(m.count)}<span>${title}</span>`,
          () =>
            m.towns === 1
              ? filter("place", m.place)
              : visit("places", base, { offset: m.offset, marker: m.place }),
          "treeMarker",
          `style="left:${10 + 80 * m.x}%;top:${14 + 72 * m.y}%" title="${title}"`,
        );
      })
      .join("");
    const list = page.rows
      .map((v, i) => {
        const area =
          v.area && v.area !== page.rows[i - 1]?.area
            ? btn(
                "treeArea",
                `<b>${label("area", v.area)}</b><b>${n(v.area_count)} ›</b>`,
                () => filter("area", v.area),
                "treeLine treeArea",
              )
            : "";
        return (
          area +
          btn(
            "treePlace",
            `<span>${label("place", v.label)} ${v.mapped || v.key === "?" ? "" : `<small>${t("treeUnmapped")}</small>`}</span><b>${n(v.count)} ›</b>`,
            () => filter("place", v.key),
            "treeLine treePlace" + (v.key === c.marker ? " returned" : ""),
          )
        );
      })
      .join("");
    return `<div class="treeGeo"><div class="treeMap" role="group" aria-label="${t("treeMap")}">${dots || hint(t("treeNoMap"))}</div><div>${list}</div></div>${hint(t("treeGeo"))}`;
  }
  function index() {
    const max = Math.max(1, ...page.rows.flatMap((row) => row.cells.map((cell) => cell.count)));
    return (
      `<div class="tablewrap" tabindex="0"><table class="treeMatrix"><thead><tr><th>${t("treeSurname")}</th>${r.columns.map((place) => `<th scope="col">${label("place", place.label)}</th>`).join("")}</tr></thead><tbody>${page.rows.map((row) => `<tr><th scope="row">${label("surname", row.label)}</th>` + row.cells.map((cell, i) => `<td style="--pct:${Math.round(32 * Math.sqrt(cell.count / max))}%">${cell.count ? btn("treeCell", `${counts(cell.count, "people")}<small>${n(cell.households)} ${t("treeHouseholds")}</small>`, () => openGroup(row.key, r.columns[i].key)) : "—"}</td>`).join("") + "</tr>").join("")}</tbody></table></div>` +
      pagination(
        r.column_start,
        r.column_count,
        6,
        (history_offset) => navigate({ ...c, history_offset }),
        t("treeColumns"),
      )
    );
  }
  function people() {
    return page.rows
      .map((p) =>
        btn(
          "treeHit",
          `<b>${esc(p.name)}</b><span>${years(p)} · ${label("place", p.place)} · ${esc(p.id)} →</span>`,
          () => openPerson(p.id),
          "treeLine",
        ),
      )
      .join("");
  }
  const nav = Object.entries(tabs)
    .map(([key, title]) =>
      btn(
        "tree-" + key,
        t(title),
        () => visit(key),
        "",
        `aria-pressed="${key === (["homes", "graph"].includes(mode) ? "groups" : mode)}"`,
      ),
    )
    .join("");
  const chips = Object.keys(base)
    .map((k) =>
      btn(
        "remove-" + k,
        (k === "role" ? t(roles[f[k]]) : k === "search" ? esc(f[k]) : label(k, r.active[k])) + " ×",
        () => filter(k, ""),
        "secondary treeRemove",
      ),
    )
    .join("");
  const bar = `<div class="treeTop"><div class="tabs">${nav}</div><form id="treeSearch"><input type="search" value="${esc(f.search)}" placeholder="${t("treeSearch")}" aria-label="${t("treeSearch")}"><button class="secondary">${t("search")}</button></form></div>
 <div class="treeFields">${Object.keys(fields).map(selector).join("")}</div>
 <div id="treeChoices"></div>
 ${chips ? `<div class="action">${chips}${clear()}</div>` : ""}
 <div class="treeStats treeCount" aria-live="polite" data-count="${r.size}"><b>${n(r.size)} / ${n(r.population)} ${t("people")}</b>${counts(r.households, "treeHouseholds")}${r.unplaced ? btn("treeUnplaced", n(r.unplaced) + " " + t("treeUnplaced") + " →", () => visit("people", { ...base, place: "?" })) : ""}</div>`;
  const crumb = r.group_label
    ? `<div class="action">${btn("upGroups", t("treeGroups"), () => visit("groups"))} › ${btn("upHomes", label("surname", r.group_label[0]) + " · " + label("place", r.group_label[1]), () => openGroup(f.gs, f.gp))}</div>`
    : "";
  const views = { groups, homes, branches, places, index, people };
  const content = page?.total === 0 ? `<p class="treeEmpty">${t("empty")} · ${clear()}</p>` : views[mode]();
  const html = `<div class="tree">${bar}${r.moved_tree ? `<p role="status">${t("treeMoved")}</p>` : ""}<div class="treeResults" tabindex="-1">${crumb}${content}${page ? pagination(page.offset, page.total, mode === "places" ? 12 : 8, (offset) => navigate({ ...c, offset })) : ""}</div>${hint(t("treeHelp"))}</div>`;
  async function picker(field, search = "", offset = 0) {
    const data = await request("/api", {
      op: "tree",
      kind: "choices",
      value: field,
      filters: { area: f.area || "", search },
      offset,
    });
    const box = $("#treeChoices");
    box.innerHTML =
      `<form><input type="search" aria-label="${t(fields[field][0])}" value="${esc(search)}"><button class="secondary">${t("search")}</button></form>` +
      (data.rows
        .map((o) => btn("treeChoose", label(field, o.label), () => filter(field, o.key), "secondary"))
        .join(" ") || hint(t("empty"))) +
      pagination(offset, data.total, 40, (start) => picker(field, search, start)) +
      btn("treeCancel", t("cancel"), () => {
        box.replaceChildren();
        $("#tree-" + field).focus();
      });
    box.querySelector("form").onsubmit = (e) => {
      e.preventDefault();
      e.stopPropagation();
      run(() => picker(field, e.target.querySelector("input").value));
    };
    box.querySelector("input").focus();
  }
  function mount() {
    for (const k of Object.keys(fields))
      $("#tree-" + k).onchange = (e) => {
        const v = e.target.value;
        e.target.value = f[k] || "";
        run(() => (v === "::more::" ? picker(k) : filter(k, v)));
      };
    $("#treeSearch").onsubmit = (e) => {
      e.preventDefault();
      e.stopPropagation();
      run(() => visit("people", { ...base, search: e.target.querySelector("input").value.trim() }));
    };
  }
  return { html, mount };
}
