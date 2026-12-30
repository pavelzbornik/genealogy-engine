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
  const filter = (key, value, target = "groups") => {
    const next = { ...base, [key]: value };
    if (key === "area" && value && f.place && r.selected_area !== value) delete next.place;
    return visit(["graph", "homes"].includes(target) ? "groups" : target, next);
  };
  const clear = () => btn("clearTree", t("treeClear"), () => visit("groups", {}));
  const label = (k, v, row) => {
    if (k === "branch" && ["unknown", "uncertain"].includes(r.branch_kind))
      return t(r.branch_kind === "unknown" ? "treeNoName" : "uncertainName");
    if (k === "branch") return groupName(row || { key: f.branch, label: v, kind: r.branch_kind });
    return v === "?" ? t(fields[k][2]) : esc(v);
  };
  function selector(k) {
    const [title, all] = fields[k];
    let choices;
    if (k === "role")
      choices = Object.entries(roles)
        .map(([v, key]) => option(v, t(key), f[k] === v))
        .join("");
    else {
      const { rows, total } = r.options[k];
      choices = rows.map((o) => option(o.key, label(k, o.label, o), f[k] === o.key)).join("");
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
  const counts = (v, k) => {
    const noun = {
      people: "TreePerson",
      treeHouseholds: "TreeFamily",
      treeSurname: "TreeName",
      treePlaces: "TreePlace",
    }[k];
    return noun ? `<span>${ui.counted(v, noun)}</span>` : `<span>${t(k)} · <b>${n(v)}</b></span>`;
  };
  function groups() {
    return `<div class="treeGroups">${page.rows
      .map((g) =>
        btn(
          "treeGroup",
          `<span class="groupTitle"><b>${label("surname", g.label)}</b> · ${label("place", g.town)}</span>` +
            miniature(g.preview) +
            `<span class="treeStats">${counts(g.count, "people")}<span>${ui.counted(g.households, "TreeFamily")} →</span></span><small>${t("treeGaps")} · ${n(g.gaps)}</small>`,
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
      .map(
        (g) =>
          btn(
            "treeBranchRow",
            `<b>${g.parent ? "↳ " : ""}${groupName(g)}</b><span>${counts(g.count, "people")} · ${counts(g.surnames, "treeSurname")} · ${counts(g.places, "treePlaces")}</span><small>${t("treeGaps")} · ${n(g.gaps)} →</small>`,
            () => filter("branch", g.key),
            "treeLine",
          ) +
          "<details><summary>" +
          t("eventCover") +
          "</summary>" +
          ui.ev.coverage(g.coverage) +
          "</details>",
      )
      .join("");
  }
  function places() {
    const dots = r.markers
      .map((m) => {
        const title = m.towns === 1 ? esc(m.label) : ui.counted(m.towns, "TreePlace");
        return btn(
          "treeMarker",
          `${n(m.count)}<span>${title}</span>`,
          () => (m.towns === 1 ? filter("place", m.place) : visit("places", { ...base, cluster: m.place })),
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
            "treeLine treePlace",
          )
        );
      })
      .join("");
    return `<div class="treeGeo"><div class="treeMap" role="group" aria-label="${t("treeMap")}">${dots || hint(t("treeNoMap"))}</div><div>${r.cluster ? btn("allPlaces", t("treeAllPlaces"), () => visit("places")) : ""}${list}</div></div>${hint(t("treeGeo"))}`;
  }
  function index() {
    const max = Math.max(1, ...page.rows.flatMap((row) => row.cells.map((cell) => cell.count)));
    return (
      `<div class="tablewrap" role="region" aria-label="${t("treeIndex")}" tabindex="0"><table class="treeMatrix"><thead><tr><th>${t("treeSurname")}</th>${r.columns.map((place) => `<th scope="col">${label("place", place.label)}</th>`).join("")}</tr></thead><tbody>${page.rows.map((row) => `<tr><th scope="row">${label("surname", row.label)}</th>` + row.cells.map((cell, i) => `<td style="--pct:${Math.round(32 * Math.sqrt(cell.count / max))}%">${cell.count ? btn("treeCell", `${counts(cell.count, "people")}<small>${ui.counted(cell.households, "TreeFamily")}</small>`, () => openGroup(row.key, r.columns[i].key)) : "—"}</td>`).join("") + "</tr>").join("")}</tbody></table></div>` +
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
      .map(
        (p) =>
          btn(
            "treeHit",
            `<b>${esc(p.name)}</b><span>${years(p)} · ${label("place", p.place)} · ${esc(p.id)} →</span>`,
            () => openPerson(p.id),
            "treeLine",
          ) + ui.ev.icons(p.id),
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
        () => filter(k, "", mode),
        "secondary treeRemove",
      ),
    )
    .join("");
  const initial = mode === "groups" && !Object.keys(base).length;
  const pickerState = c.picker || { tier: "main" };
  const tierNames = { main: "mainFamilies", az: "familyAz", other: "familyOthers" };
  function ancestor(row, root) {
    if (!row) return "";
    if (row.reason) return hint(t(row.reason));
    if (!row.path.length) return "<strong>" + esc(root) + "</strong>" + hint(t("familyRootAnchor"));
    const steps = row.path.map(
      (step) =>
        `<li class="${step.cited ? "" : "uncitedStep"}"><small>${t(step.cited ? "treeCited" : "treeUncited")}</small>${esc(step.name)} · ${t(step.role)}</li>`,
    );
    return `<strong>${t("rootPerson")} · ${esc(root)}</strong><ol>${steps.join("")}</ol>`;
  }
  async function familyPicker(state = {}, offset = 0, childOffset = null) {
    const target = $("#familyBox");
    const query = state.query || "";
    const tier = state.tier || "main";
    const data = await request("/api", {
      op: "tree",
      kind: "picker",
      filters: { ...state, tier, query },
      offset,
    });
    c.picker = { ...state, tier, query };
    c.pickerOffset = offset;
    if (childOffset != null) {
      const children = await request("/api", {
        op: "tree",
        kind: "picker",
        filters: { ...c.picker, tier: "children" },
        offset: childOffset,
      });
      for (const field of ["children", "child_offset", "child_total"]) data[field] = children[field];
    }
    c.childOffset = childOffset;
    if (!target?.isConnected) return;
    c.familyPage = data;
    renderPicker(data, c.picker);
    const focus = $("#familyBox [aria-expanded=true].familyRow") || $("#familyQuery");
    focus?.focus({ preventScroll: true });
  }
  function renderPicker(data, state) {
    const box = $("#familyBox"),
      { tier = "main", expand, query = "", letter = "" } = state;
    const opened = tier === "main" && data.rows.find((v) => v.slug === expand);
    const path = ancestor(opened, data.root);
    const choose = (row, html, key = "branch") =>
      btn(
        key === "branch" ? "familyBranch" : "familyName",
        `<b>${html}</b><span>${n(row.count)} ›</span>`,
        () => filter(key, row.key, mode),
        "familyChoice",
        `data-family-key="${esc(row.key)}"`,
      );
    const groupTitle = (key) =>
      btn(
        "family-" + key,
        `<b>${tier === key ? "⌄" : "›"}　${t(tierNames[key])}</b><span>${n(data[key])}</span>`,
        () => familyPicker({ tier: key, query }),
        "familySection",
        `aria-expanded="${tier === key}"`,
      );
    function children(row) {
      const choices = data.children
        .map((o) => {
          const text = ["line", "twig", "rest"].includes(o.kind) ? t(o.kind) : esc(o.label);
          const description = esc(o.parent);
          const heading =
            o.kind === "unlinked" &&
            (data.children.indexOf(o) === 0 ||
              data.children[data.children.indexOf(o) - 1].kind !== "unlinked")
              ? "<h4>" + t("unlinked") + "</h4>"
              : "";
          return heading + choose(o, text + (description ? `<small>${description}</small>` : ""));
        })
        .join("");
      const move = (step, key) =>
        btn(key, t(step > 0 ? "next" : "previous"), () =>
          familyPicker(state, data.offset, data.child_offset + step),
        );
      return `<div class="familyChildren">
       ${row.path.length ? `<small>${t("familyCitations")} · ${n(row.path.filter((x) => x.cited).length)} / ${n(row.path.length)}</small>` : ""}
       <details class="mobilePath"><summary>${t("familyPath")}</summary>${path}</details>
       ${row.count ? choose(row, t("familyAll")) : ""}${choices || hint(t("empty"))}
       ${data.child_total > data.branch_limit ? `<small>${n(data.child_offset + 1)}–${n(Math.min(data.child_total, data.child_offset + data.branch_limit))} / ${n(data.child_total)}</small>` : ""}
       ${data.child_offset ? move(-data.branch_limit, "prevBranches") : ""}
       ${data.child_total > data.child_offset + data.branch_limit ? move(data.branch_limit, "nextBranches") : ""}</div>`;
    }
    const headings = `<div class="familyRow familyHeading"><span>${t("familyList")}</span><span>${t("familyRelation")}</span><span>${t("branches")}</span><span>${t("people")}</span></div>`;
    const rows = data.rows
      .map((row) => {
        if (tier === "az") return choose(row, esc(row.label), "surname");
        if (tier === "other")
          return choose(
            row,
            t({ unknown: "treeNoName", uncertain: "uncertainName", unmatched: "unmatched" }[row.kind]),
          );
        const side = row.path[0]?.role;
        const desc = (side ? t(side + "Side") + " · " : "") + t(row.reason || row.relation);
        return (
          btn(
            "expandFamily",
            `<b>${esc(row.label)}</b><span>${desc}</span><span>${n(row.branches)}</span><span>${n(row.count)}　${row === opened ? "⌄" : "›"}</span>`,
            () => familyPicker({ ...state, expand: row === opened ? "" : row.slug }, data.offset),
            "familyRow",
            `aria-expanded="${row === opened}"`,
          ) + (row === opened ? children(row) : "")
        );
      })
      .join("");
    const letters =
      tier === "az" && !query
        ? `<div class="familyLetters">${["", ...data.letters].map((k) => btn("pickLetter", esc(k) || t("all"), () => familyPicker({ tier, letter: k }), "link", `aria-pressed="${letter === k}"`)).join("")}</div>`
        : "";
    const body =
      letters +
      (tier === "main" ? headings : "") +
      (rows || hint(t("empty"))) +
      pagination(data.offset, data.total, data.limit, (at) => familyPicker(state, at));
    box.innerHTML = `<div class="familyPicker"><div>
       <form id="familyFind"><input id="familyQuery" type="search" placeholder="${t("familyQuery")}" aria-label="${t("familyQuery")}" value="${esc(query)}"><button class="secondary">${t("search")}</button></form>
       ${Object.keys(tierNames)
         .map((key) => groupTitle(key) + (key === tier ? body : ""))
         .join("")}
       ${
         initial
           ? ""
           : btn("closePicker", t("eventClose"), () => {
               box.replaceChildren();
               delete c.picker;
               $("#tree-family").focus();
             })
       }
       </div><aside><h3>${opened ? esc(opened.label) + " · " + t("familyPath") : t("familyPath")}</h3>
       ${path || t("familyGuide")}${hint(t("familyCaution"))}</aside></div>`;
    $("#familyFind").onsubmit = (e) => {
      e.preventDefault();
      e.stopPropagation();
      run(async () => {
        const query = $("#familyQuery").value.trim();
        await familyPicker({ tier: "main", query });
        if (query && !$("#familyBox .familyRow[aria-expanded]")) await familyPicker({ tier: "az", query });
      });
    };
  }
  const bar = `<div class="treeTop"><div class="tabs">${nav}</div><form id="treeSearch"><input type="search" value="${esc(f.search)}" placeholder="${t("treeSearch")}" aria-label="${t("treeSearch")}"><button class="secondary">${t("search")}</button></form></div>
 ${
   mode === "graph"
     ? btn(
         "toggleTreeFilters",
         t("moreFilters"),
         () => {
           const el = $(".treeFields");
           const open = el.classList.toggle("showFields");
           $('[data-action="toggleTreeFilters"]').setAttribute("aria-expanded", open);
         },
         "treeToggle link",
         'aria-expanded="false"',
       )
     : ""
 }<div class="treeFields${initial ? " initialFilters" : ""}">${initial ? "" : btn("pickFamily", t("familyList") + " ›", () => familyPicker(), "secondary", 'id="tree-family"')}${["area", "place", "role"].map(selector).join("")}</div>
 <div id="treeChoices"></div><div id="familyBox"></div>
 ${chips ? `<div class="action">${chips}${clear()}</div>` : ""}
 <div class="treeStats treeCount" aria-live="polite" data-count="${r.size}"><b>${n(r.size)} / ${ui.counted(r.population, "TreePerson")}</b>${counts(r.households, "treeHouseholds")}${r.unplaced ? btn("treeUnplaced", n(r.unplaced) + " " + t("treeUnplaced") + " →", () => visit("people", { ...base, place: "?" })) : ""}</div>`;
  const crumb = r.group_label
    ? `<div class="action">${btn("upGroups", t("treeGroups"), () => visit("groups"))} › ${btn("upHomes", label("surname", r.group_label[0]) + " · " + label("place", r.group_label[1]), () => openGroup(f.gs, f.gp))}</div>`
    : "";
  const diagram = mode === "graph" && familyGraph(ui, pagination, openPerson);
  const views = { groups, homes, branches, places, index, people, graph: () => diagram.html };
  const content = initial
    ? ""
    : page?.total === 0
      ? `<p class="treeEmpty">${t("empty")} · ${clear()}</p>`
      : views[mode]();
  const html = `<div class="tree ${mode === "graph" ? "treeGraph" : ""}">${bar}${r.moved_tree ? `<p role="status">${t("treeMoved")}</p>` : ""}<div class="treeResults" tabindex="-1">${crumb}${["groups", "index", "branches"].includes(mode) ? hint(t("treeOverlap")) : ""}${mode === "index" && r.columns.length > 1 ? `<small class="treeScroll">${t("treeScroll")}</small>` : ""}${content}${page && !initial ? pagination(page.offset, page.total, mode === "places" ? 12 : 8, (offset) => navigate({ ...c, offset })) : ""}</div>${mode === "groups" && !initial ? hint(t("treeHelp")) : ""}</div>`;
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
        .map((o) =>
          btn("treeChoose", label(field, o.label, o), () => filter(field, o.key, mode), "secondary"),
        )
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
    if (diagram) diagram.mount();
    if (c.picker && c.familyPage) renderPicker(c.familyPage, c.picker);
    else if (c.picker) runPicker();
    else if (initial) renderPicker(r.picker, pickerState);
    async function runPicker() {
      try {
        await familyPicker(c.picker, c.pickerOffset, c.childOffset);
      } catch {
        if ($("#familyBox")) $("#familyBox").innerHTML = hint(t("eventError"));
      }
    }
    for (const k of ["area", "place", "role"])
      $("#tree-" + k).onchange = (e) => {
        const v = e.target.value;
        e.target.value = f[k] || "";
        run(async () => {
          if (v === "::more::") return picker(k);
          await filter(k, v, mode);
          $("#tree-" + k)?.focus({ preventScroll: true });
        });
      };
    $("#treeSearch").onsubmit = (e) => {
      e.preventDefault();
      e.stopPropagation();
      run(() => visit("people", { ...base, search: e.target.querySelector("input").value.trim() }));
    };
  }
  return { html, mount };
}
function layout(graph) {
  const rows = new Map();
  for (const node of graph.nodes) {
    if (!rows.has(node.level)) rows.set(node.level, []);
    rows.get(node.level).push(node);
  }
  const width = Math.max(2, ...Array.from(rows.values(), (row) => row.length)) * 207 + 50;
  const levels = Array.from(rows.keys()).sort((a, b) => a - b);
  const positions = new Map();
  levels.forEach((level, i) => {
    const row = rows.get(level);
    row.forEach((person, j) =>
      positions.set(person.id, {
        ...person,
        x: width / 2 + (j - (row.length - 1) / 2) * Math.min(214, width / row.length),
        y: 66 + i * 147,
      }),
    );
  });
  return { positions, width, height: 132 + (levels.length - 1) * 147 };
}

function familyGraph(ui, pagination, openPerson) {
  const { current: c, report: r, t, n, btn, jump, esc, hint, navigate } = ui;
  const { graph: g, person: p } = r;
  const { positions, width, height } = layout(g);
  const { home, center } = g;
  const select = (id) =>
    positions.has(id)
      ? navigate({
          ...c,
          openEvent: c.openEvent?.pid === id ? c.openEvent : null,
          filters: { ...c.filters, home, center },
          value: id,
          history_offset: 0,
          viewport: { ...c.viewport },
        })
      : openPerson(id);
  const step = (target, name, title) =>
    target ? btn(name, t(title), () => openPerson(target.id, target.home), "secondary") : "";
  const next = r.next_home
    ? btn(
        "nextHome",
        t("treeNextHome") + " →",
        () => openPerson(r.next_home.focus, r.next_home.key),
        "secondary",
      )
    : "";
  const path = (edge) => {
    const a = positions.get(edge.a),
      b = positions.get(edge.b);
    const midpoint = (a.y + b.y) / 2;
    const anchor = b.x + Math.sign(a.x - b.x) * 26;
    let d = `M${a.x},${a.y} V${midpoint} H${anchor} V${b.y}`;
    if (a.y === b.y)
      d = Math.abs(a.x - b.x) <= 235 ? `M${a.x},${a.y} H${b.x}` : `M${a.x},${a.y} v-52 H${b.x} v52`;
    return `<path d="${d}" class="${edge.cited ? "documented" : "uncited"}"/>`;
  };
  const nodes = Array.from(positions.values());
  const node = (v) =>
    `<div class="treeCard" style="top:${v.y}px;left:${v.x}px">` +
    btn(
      "treeNode",
      `<b>${esc(v.name)}</b><span>${years(v)}</span>`,
      () => select(v.id),
      "treeNode",
      `aria-pressed="${v.id === p.id}" title="${esc(v.name)} · ${esc(v.id)}"`,
    ) +
    ui.ev.icons(v.id) +
    "</div>";
  const text = nodes
    .map((v) => btn("treeJump", esc(v.name) + " · " + years(v), () => select(v.id)))
    .join(" · ");
  const endpoint = (id) => btn("treeEndpoint", esc(positions.get(id).name), () => select(id));
  const links = g.links
    .map(
      (edge) =>
        `<div>${endpoint(edge.a)} ${edge.couple ? "↔" : "→"} ${endpoint(edge.b)} · ${t(edge.cited ? "treeCited" : "treeUncited")}</div>`,
    )
    .join("");
  const control = (name, title, sign, handler) =>
    btn(name, sign, handler, "", `aria-label="${t(title)}" title="${t(title)}"`);
  const controls =
    control("zoomIn", "treeIn", "+", () => zoom(1.25)) +
    control("zoomOut", "treeOut", "−", () => zoom(0.8)) +
    control("panLeft", "treeLeft", "←", () => pan(-74, 0)) +
    control("panRight", "treeRight", "→", () => pan(74, 0)) +
    control("panUp", "treeUp", "↑", () => pan(0, -74)) +
    control("panDown", "treeDown", "↓", () => pan(0, 74));
  const siblingPager = pagination(
    g.offset,
    g.siblings,
    8,
    (offset) =>
      navigate({
        ...c,
        filters: { ...c.filters, home, center },
        offset,
        value: center,
        history_offset: 0,
        viewport: null,
      }),
    t("treeChildren"),
  );
  const papers = (records) =>
    records
      .map((id) => esc(r.citation_titles[id] || p.sources.find((s) => s.id === id)?.title))
      .filter(Boolean)
      .join(", ");
  const record = (row) =>
    `<p><b>${esc(row.title || row.id || row.record_id)}</b><br>${[row.id || row.record_id, row.volume_id, row.scan, row.confidence].filter(Boolean).map(esc).join(" · ")}<br>${esc(row.summary)}</p>`;
  const leads = r.leads
    .map(
      (lead) =>
        `<div class="treeLead"><b>${t("possible")} · ${esc(lead.person.name)}</b><p>${t(lead.role)} · ${esc(lead.guest)} ${t("treeShared")}</p>${hint(t("treeLead"))}<details><summary>${t("treeViewRecords")}</summary>${lead.evidence.map(record).join("")}</details>${btn("treeLead", esc(lead.person.name) + " →" + (lead.outside ? " · " + t("treeOutside") : ""), () => openPerson(lead.person.id))}</div>`,
    )
    .join("");
  const site = `<div class="treeChart"><div class="treeSurface" role="group" aria-label="${t("tree")}">
  <div class="treeCanvas" style="width:${width}px;height:${height}px"><svg aria-hidden="true" width="${width}" height="${height}">${g.links.map(path).join("")}</svg>${nodes.map(node).join("")}</div>
  <div class="treeTools">${controls}</div></div>
  <div class="action treeLegend"><span>${t("treeCited")}</span><span>${t("treeUncited")}</span>${btn("fitTree", t("treeFit"), fit)}</div>
  <div class="action">${step(r.earlier, "earlierTree", "treeEarlier")}${step(r.later, "laterTree", "treeLater")}</div>${siblingPager}${g.missing_parent ? hint(t("treeParent")) : ""}
  <details><summary>${t("treeText")} · ${n(nodes.length)}</summary>${text}<h3>${t("treeConnections")}</h3>${links}</details></div>`;
  const relatives = r.relatives.rows
    .map((v) =>
      btn(
        "treeRelative",
        `${t(v.role)} · ${esc(v.name)} ›<small>${v.records.length ? [t("treeCited"), papers(v.records)].filter(Boolean).join(" · ") : t("treeUncited")}${v.outside ? " · " + t("treeOutside") : ""}</small>`,
        () => select(v.id),
      ),
    )
    .join("");
  const relativePage = pagination(c.history_offset || 0, r.relatives.total, 8, (history_offset) =>
    navigate({ ...c, history_offset }),
  );
  const questions = r.questions.rows
    .map(
      (q) =>
        `<div class="treeQuestion">${jump("question", esc(q.title), { value: q.id }, "link", "treeOpenQuestion")}<small>${t(q.status)}${q.next_step ? " · " + esc(q.next_step) : ""}</small></div>`,
    )
    .join("");
  const records = p.sources.map(record).join("");
  const eventLabel = (k) =>
    t(
      {
        principal: "treePrincipal",
        resident: "treeResident",
        household_head: "treeHead",
        census: "treeCensus",
        bride: "treeBride",
        groom: "treeGroom",
        witness: "treeAsWitness",
        godparent: "treeAsGodparent",
        spouse: "couple",
        residence: "treeResidence",
        birth: "treeBirth",
        baptism: "treeBaptism",
        marriage: "treeMarriage",
        death: "treeDeath",
        burial: "treeBurial",
      }[k] || k,
    );
  const events = r.events
    .map(
      (e) =>
        `<p>${esc(e.year ?? "?")} · ${esc(e.place)} ${esc(e.address)}<br>${eventLabel(e.kind)} · ${eventLabel(e.role)}<br>${papers(e.records)}</p>`,
    )
    .join("");
  const gaps = p.missing.map((k) =>
    t(k === "parents" ? "treeParentField" : k === "source" ? "treeSourceField" : k),
  );
  if (r.uncited) {
    const missing = r.relatives.rows
      .filter((v) => !v.records.length)
      .map((v) => t(v.role) + " · " + esc(v.name));
    gaps.push([t("treeUncited"), ...missing].join(" · "));
  }
  const detail = `<aside class="treeDetail" aria-label="${t("treeSelected")}"><h2>${esc(p.display_name)}</h2>
  <div>${p.birth_year ?? "?"} – ${p.death_year ?? "?"}</div>
  ${ui.ev.icons(p.id)}${ui.ev.legend()}<div class="eventPane"></div>
  ${r.events.length ? hint([r.events[0].place, r.events[0].address].filter(Boolean).map(esc).join(" · ") + " · " + eventLabel(r.events[0].role)) : ""}
  ${r.outside ? hint(t("treeOutside")) : ""}
  ${relatives ? `<h3>${t("treeRelative")}</h3>${relatives}${relativePage}` : ""}
  <h3>${t("treeEvidence")}</h3>${gaps.length ? `<p class="treeGap">${p.missing.length ? t("treeMissing") + " · " : ""}${gaps.join(", ")}</p>` : ""}
  ${records || events ? `<details class="treeEvidence"><summary>${t("treeViewRecords")}</summary>${records}${events ? "<h3>" + t("treeEvents") + "</h3>" + events : ""}</details>` : ""}
  ${questions ? `<h3>${t("openQuestions")} · ${n(r.questions.total)}</h3>${questions}` : ""}
  ${jump("person", t("treeProfile") + " →", { value: p.id }, "primary", "treePerson")}</aside>`;
  const html = `<div class="treeHeading"><h2>${[r.household.title, r.household.address, r.household.year].filter(Boolean).map(esc).join(" · ")}</h2>${next}</div><div class="treeSplit">${site}${detail}${leads ? "<div class=treeLeads>" + leads + "</div>" : ""}</div>`;
  let surface, canvas;
  function paint() {
    const v = c.viewport;
    canvas.style.transform = `translate(${v.x}px,${v.y}px) scale(${v.z})`;
  }
  function fit() {
    const z = Math.min(1.08, (surface.clientWidth - 12) / width, (surface.clientHeight - 54) / height);
    c.viewport = {
      z,
      x: (surface.clientWidth - width * z) / 2,
      y: 23 + (surface.clientHeight - height * z) / 2,
    };
    paint();
  }
  function pan(x, y) {
    c.viewport.x += x;
    c.viewport.y += y;
    paint();
  }
  function zoom(multiplier) {
    const v = c.viewport;
    const z = Math.max(0.08, Math.min(3, v.z * multiplier));
    const x = surface.clientWidth / 2,
      y = surface.clientHeight / 2;
    c.viewport = { x: x + ((v.x - x) * z) / v.z, y: y + ((v.y - y) * z) / v.z, z };
    paint();
  }
  function mount() {
    surface = $(".treeSurface");
    canvas = $(".treeCanvas");
    if (c.viewport?.z) paint();
    else {
      fit();
      const selected = positions.get(p.id);
      if (c.viewport.z < 0.78 && selected) {
        const z = Math.min(0.9, (surface.clientWidth - 10) / 390);
        const row = selected.y > height / 2 ? 0.72 : 0.34;
        c.viewport = {
          z,
          x: surface.clientWidth / 2 - selected.x * z,
          y: surface.clientHeight * row - selected.y * z,
        };
        paint();
      }
    }
    let drag;
    surface.onpointerdown = (e) => {
      if (e.target.closest(".treeTools") || !e.isPrimary || e.button !== 0) return;
      drag = { x: e.clientX, y: e.clientY, id: e.pointerId };
    };
    surface.onpointermove = (e) => {
      if (!drag || drag.id !== e.pointerId || !e.buttons) return;
      const dx = e.clientX - drag.x,
        dy = e.clientY - drag.y;
      if (!surface.hasPointerCapture(e.pointerId)) {
        if (Math.hypot(dx, dy) < 6) return;
        surface.setPointerCapture(e.pointerId);
      }
      pan(dx, e.pointerType === "touch" ? 0 : dy);
      drag.x = e.clientX;
      drag.y = e.clientY;
    };
    surface.onpointerup =
      surface.onpointercancel =
      surface.onlostpointercapture =
        () => {
          drag = null;
        };
    surface.onwheel = (e) => {
      if (e.ctrlKey || e.metaKey || !e.shiftKey) return;
      e.preventDefault();
      zoom(e.deltaY < 0 ? 1.12 : 1 / 1.12);
    };
    canvas.onfocusin = (e) => {
      const node = e.target.getBoundingClientRect(),
        box = surface.getBoundingClientRect();
      if (node.left < box.left || node.right > box.right || node.top < box.top || node.bottom > box.bottom)
        pan(
          box.left + box.width / 2 - node.left - node.width / 2,
          box.top + box.height / 2 - node.top - node.height / 2,
        );
    };
  }
  return { html, mount };
}
