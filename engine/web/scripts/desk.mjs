// Run from the repository root with node --test engine/web/scripts/desk.mjs.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { once } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { chromium } from "playwright";

function workspace(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "desk-"));
  const key = randomBytes(32).toString("hex");
  const env = {
    ...process.env,
    GENEALOGY_DESK_KEY: key,
    GENEALOGY_DESK_FAMILY_ORIGIN: "https://family.invalid",
  };
  delete env.GENEALOGY_ENGINE_DB;
  const cli = ["-I", "-X", "utf8", "cli.py", "--root", root];
  const run = (...args) => execFileSync("python3", [...cli, ...args], { env, encoding: "utf8" });
  const write = (file, data) => {
    fs.mkdirSync(path.dirname(path.join(root, file)), { recursive: true });
    fs.writeFileSync(path.join(root, file), JSON.stringify(data));
  };
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return { root, run, write, key, start: () => startDesk(t, cli, env) };
}

async function startDesk(t, cli, env) {
  const server = spawn("python3", [...cli, "desk", "serve"], { env, stdio: ["ignore", "pipe", "inherit"] });
  t.after(async () => {
    if (server.kill()) await once(server, "exit");
  });
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("Desk startup timed out")), 90000);
    server.once("exit", (code) => {
      clearTimeout(timer);
      reject(new Error("Desk failed " + code));
    });
    server.stdout.on("data", (chunk) => {
      const url = chunk.toString().match(/http:\/\/127\.0\.0\.1:\d+/);
      if (url) {
        clearTimeout(timer);
        resolve(url[0]);
      }
    });
  });
}

test("refresh replaces a cached question mark on missing birthplace cards and profiles", async (t) => {
  const { run, write, key, start } = workspace(t);
  write("project.json", { id: "sample", locale: "en", layout: "english" });
  // Use the canonical shard for p_child so the CLI can correct the name.
  write("data/persons/4.json", {
    p_child: { id: "p_child", full_name: "?" },
    p_unknown: { id: "p_unknown", name_status: { kind: "unknown" }, living_override: false },
    p_other: { id: "p_other", name_status: { kind: "unknown" }, living_override: false },
    p_partial: {
      id: "p_partial",
      surname: "Elm",
      full_name: "Elm",
      name_status: { kind: "unknown" },
      living_override: false,
    },
    p_relative: { id: "p_relative", full_name: "Reed ?", living_override: false },
  });
  write("data/volumes.json", { book: { id: "book", portal: "archive" } });
  write("data/records/book.json", { r: { id: "r", volume_id: "book", title: "Birth register" } });
  write("data/events/unlinked/b.json", {
    b: {
      id: "b",
      kind: "birth",
      date: { year: 1873, precision: "year" },
      participants: [{ person_id: "p_child", role: "principal" }],
      evidence: [{ record_id: "r", confidence: "doc" }],
      birth_outcome: { kind: "stillborn", record_id: "r" },
    },
  });
  const base = await start();
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage();
  page.setDefaultTimeout(5000);
  await page.goto(base);
  await page.fill("input[type=password]", key);
  await page.getByRole("button", { name: "Sign in" }).click();
  const act = async (action) => {
    await page.locator(`[data-action="${action}"]`).first().click();
    await page.locator("main[aria-busy=false]").waitFor();
  };
  await act("quality");
  run("person", "set-name", "p_child", "--surname", "Reed", "--name-status", "never_named", "--record", "r");
  const snapshot = page.waitForResponse((res) => res.url() === base + "/api");
  await act("gap-birth_place");
  const stale = await (await snapshot).json();
  assert.equal(stale.page.rows.find((row) => row.id === "p_child").full_name, "?");
  const card = (id) => page.locator("article.box").filter({ hasText: id });
  const child = card("p_child");
  if (process.env.DESK_NAMES)
    await page.screenshot({ path: process.env.DESK_NAMES + "-stale.png", fullPage: true });
  assert.equal(await child.locator("h3").innerText(), "Name unknown");
  await act("refresh");
  if (process.env.DESK_NAMES)
    await page.screenshot({ path: process.env.DESK_NAMES + "-fresh.png", fullPage: true });
  assert.equal(await page.locator("article.box").count(), 5);
  assert.equal(await card("p_partial").locator(".name-status").innerText(), "Given name unknown");
  assert.equal(await card("p_unknown").locator("h3").innerText(), "Name unknown");
  assert.equal(await page.getByRole("button", { name: "Name unknown, list position 2" }).count(), 1);
  assert.equal(await card("p_relative").locator("h3").innerText(), "Reed ?");
  assert.equal(await child.locator(".name-status").innerText(), "Never named");
  assert.match(await child.locator(".caption").innerText(), /p_child · 1873 · Stillborn/);
  await child.locator('.eventIcon[data-kind="birth"]').click();
  assert.match(await page.locator("dialog.eventInfo .eventFact").innerText(), /1873/);
  await page.locator('dialog.eventInfo [data-action="dismissEvent"]').click();
  await page.selectOption("#lang", "fr");
  assert.equal(await child.locator(".name-status").innerText(), "Aucun prénom donné");
  assert.equal(await child.locator(".outcome").innerText(), "Enfant mort-né");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.selectOption("#lang", "cs");
  await child.getByRole("button", { name: /Reed.*Bez uděleného jména/ }).press("Enter");
  await page.locator("#view h1 .name-status").waitFor();
  if (process.env.DESK_NAMES)
    await page.screenshot({ path: process.env.DESK_NAMES + "-phone.png", fullPage: true });
  assert.match(await page.locator("#view h1").innerText(), /Reed\s+Bez uděleného jména/);
  assert.equal(await page.locator("#view .outcome").first().innerText(), "Mrtvě narozené dítě");
  assert.match(await page.locator("#view .caption:has(.outcome)").innerText(), /1873/);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.goBack();
  await child.waitFor();
  await card("p_unknown")
    .getByRole("button", { name: /Jméno neznámé/ })
    .click();
  await page.locator("#view h1 .name-status").waitFor();
  assert.equal(await page.locator("#view h1").innerText(), "Jméno neznámé");
  await act("people");
  assert.equal(await child.locator(".name-status").innerText(), "Bez uděleného jména");
});

test("private workspace, from a local assessment to a persisted handoff", async (t) => {
  const { root, run, write, key, start } = workspace(t);
  write("project.json", {
    id: "sample",
    name: "Vale family",
    locale: "en",
    layout: "english",
    root_person_id: "p1",
    lineages: [
      { slug: "vale", name: "Vale", anchor_person_id: "p1", forms: ["Vale"] },
      { slug: "wells", name: "Wells", anchor_person_id: "p8", forms: ["Wells"] },
    ],
  });
  const people = {},
    links = {},
    events = {},
    records = {},
    snapshots = {};
  const items = {
    q1: { id: "q1", title: "Where was Ada baptized?", source_ids: ["local"], person_ids: ["p1"] },
  };
  const born = (i) =>
    i <= 511
      ? 1900 - 25 * Math.floor(Math.log2(i))
      : i <= 3500
        ? born(Math.floor(i / 10)) + 25
        : 1790 + Math.floor((i - 1) / 100) + (i % 100 === 1 ? 0 : 30);
  for (let i = 1; i <= 10000; i++) {
    const id = "p" + i,
      name = ["", "Ada", "Leon", "Rosa", "Edwin", "Clara", "Oscar", "Mary"][i] || "Profile " + i,
      fsid = i === 1 ? "AB1-234" : "TEST-" + i;
    people[id] = {
      id,
      full_name: name + " Vale",
      surname: "Vale",
      living_override: false,
      external_ids: i % 3 ? { familysearch: fsid } : {},
    };
    if (i % 3 && i % 5) snapshots[fsid] = [];
    const parent = (number, role) => {
      links[role + i] = { from_person_id: "p" + number, to_person_id: id, role };
    };
    if (i <= 255) {
      parent(i * 2, "father");
      parent(i * 2 + 1, "mother");
    }
    if (i > 511 && i <= 3500) parent(Math.floor(i / 10), "father");
    if (i > 3500 && i % 100 !== 1) parent(i - (i % 100) + (i % 100 ? 1 : -99), "father");
    if (i % 7 !== 0) {
      const record_id = "r" + i;
      if (i % 4) records[record_id] = { id: record_id, title: "Register entry " + i };
      events["b" + i] = {
        id: "b" + i,
        kind: "birth",
        date: {
          year: born(i),
          precision: "year",
        },
        participants: [{ person_id: id, role: "principal" }],
        place_id: i % 5 ? "town" : null,
        evidence: i % 4 ? [{ record_id, confidence: "doc" }] : [],
      };
    }
    if (i % 3)
      events["d" + i] = {
        id: "d" + i,
        kind: "death",
        date: { year: born(i) + (i === 8 ? -1 : 62), precision: "year" },
        participants: [{ person_id: id, role: "principal" }],
        place_id: i % 4 ? "town" : null,
      };
    if (i % 41 === 0)
      items["q" + i] = { id: "q" + i, title: "Identify the witness in entry " + i, person_ids: [id] };
  }
  for (const id of ["father1", "mother2", "father5", "father10", "mother20"])
    links[id].evidence = [{ record_id: "r1", confidence: "doc" }];
  for (let i = 3601; i < 9801; i++) {
    const surname = ["Reed", "Brook", "Hall", "Brook", "Lane"][Math.floor(i / 100) % 5];
    people["p" + i].surname = surname;
    people["p" + i].full_name = "Profile " + i + " " + surname;
    if (i % 3 === 1 && events["b" + i]) events["b" + i].place_id = "quay";
  }
  Object.assign(people.p8, { surname: "Wells", full_name: "Henry Wells" });
  links.father4.evidence = [{ record_id: "r1", confidence: "doc" }];
  people.p1.name_variants = [{ name: "Adelaide Vale" }];
  write("data/persons/p.json", people);
  write("data/relationships/r.json", links);
  write("data/places.json", {
    town: { id: "town", name: "Milltown", region: "River Valley", lat: 50, lon: 12 },
    quay: { id: "quay", name: "Miller's Quay", region: "Coast", lat: 51, lon: 11 },
  });
  events.b82.place_id = "quay";
  for (const id of ["b1", "b82"]) events[id].participants.push({ person_id: "p91", role: "witness" });
  write("data/volumes.json", { book: { title: "Milltown births", archive: "River Archive" } });
  Object.assign(records.r1, {
    volume_id: "book",
    kind: "birth",
    date: { year: 1900, precision: "year" },
    scan: "42",
    transcription: { orig: "Ada Vale, born in Milltown in 1900. Father Leon Vale." },
    marks: [
      { id: "entry", box: [0.02, 0.12, 0.92, 0.43], text: "Ada Vale, born in Milltown in 1900" },
      { id: "father", box: [0.02, 0.5, 0.6, 0.9], text: "Father Leon Vale", uncertain: true },
    ],
  });
  records.death = {
    id: "death",
    kind: "death",
    title: "Certificate",
    date: { year: 1962 },
    transcription: "Ada died on 3 January 1962. Miller.",
  };
  records.index = { id: "index", kind: "birth", title: "Birth index", date: { year: 1902 }, scan: "8" };
  records.house = { id: "house", kind: "census", title: "Household", date: { year: 1920 } };
  events.d1.date = { year: 1962, iso: "1962-01-03", orig_text: "3 January 1962", precision: "exact" };
  events.d1.participants[0].occupation = "Miller";
  events.d1.evidence = [{ record_id: "death", confidence: "doc" }];
  events.house = {
    id: "house",
    kind: "census",
    date: { year: 1920 },
    participants: [{ person_id: "p1", role: "child" }],
    evidence: [{ record_id: "house", confidence: "doc" }],
  };
  write("data/events/unlinked/b.json", events);
  write("data/records/book.json", records);
  const target = [{ id: "p1", role: "searched", how: "id" }],
    mention = [{ id: "p1", role: "mentioned", how: "name" }];
  const checked = {
    repository: "River Archive",
    collection: "Milltown births",
    ref: "B 8",
    years: "1899–1901",
    pages: "84–117",
    purpose: ["birth"],
    access: "script",
    checked: "register",
  };
  fs.mkdirSync(path.join(root, "data/log"));
  fs.writeFileSync(
    path.join(root, "data/log/month.jsonl"),
    [
      { id: "attemptDirect", date: "2026-03-01", persons: target, outcome: "not_found", coverage: [checked] },
      {
        id: "attemptLimited",
        date: "2026-03-02",
        persons: target,
        outcome: "limited",
        text: "Check the parish boundary.",
      },
      {
        id: "hintIndex",
        date: "2026-03-03",
        persons: mention,
        outcome: "found",
        coverage: [{ ...checked, years: "1902", checked: "index" }],
        record_ids: ["index", "death"],
      },
      {
        id: "hintMany",
        date: "2026-03-04",
        persons: [...mention, { id: "p2", role: "mentioned", how: "id" }],
        text: "Another Ada appears in the register for the same household. Review the witnesses.",
      },
    ]
      .map((row) => JSON.stringify(row))
      .join("\n") + "\n",
  );
  write("work/fs_sync/snapshot-one.json", { sources: snapshots });
  write("data/research/sources.json", {
    local: { id: "local", name: "Local copies", kind: "local" },
    office: { id: "office", name: "Town archive" },
    registry: { id: "registry", name: "Northbank Registry" },
    reading: { id: "reading", name: "County Reading Room" },
    history: { id: "history", name: "Eastbank History Society" },
  });
  items.q1.next_step = "Read the second register";
  items.q41.next_step = "Follow up with Milltown";
  items.q82.next_step = "Review the local index";
  items.q82.source_ids = ["local", "office"];
  write("data/research/items.json", items);
  fs.writeFileSync(
    path.join(root, "data/research/events.jsonl"),
    JSON.stringify({
      id: "sent",
      date: "2001-02-01",
      kind: "odeslani",
      item_ids: ["q41"],
      request_id: "letter",
      text: "Could you send a scan of the baptism register and the address index?",
    }) + "\n",
  );
  write("data/research/requests.json", {
    marriage: {
      id: "marriage",
      title: "Marriage certificate and witnesses",
      item_ids: ["q82"],
      source_id: "registry",
    },
    shelf: { id: "shelf", title: "Index reference and shelf mark", item_ids: ["q41"], source_id: "reading" },
    household: { id: "household", title: "A second Vale household", item_ids: [], source_id: "history" },
    letter: { id: "letter", title: "Milltown register copies", item_ids: ["q41"], source_id: "office" },
  });
  for (const [id, kind, request_id, date, text] of [
    ["ask", "odeslani", "shelf", "2001-01-01", "Which volume covers the north parish?"],
    ["answer", "odpoved", "shelf", "2001-01-02", "The shelf mark is P/17. Please use that reference."],
    ["draft", "koncept", "marriage", "2001-01-03", "Can you include the witnesses on the certificate?"],
  ])
    fs.appendFileSync(
      path.join(root, "data/research/events.jsonl"),
      JSON.stringify({
        id,
        kind,
        request_id,
        date,
        text,
        item_ids: [request_id === "shelf" ? "q41" : "q82"],
      }) + "\n",
    );
  for (let i = 0; i < 17; i++)
    fs.appendFileSync(
      path.join(root, "data/research/events.jsonl"),
      JSON.stringify({
        id: "attempt-" + i,
        date: "2000-01-" + String(i + 1).padStart(2, "0"),
        kind: "pokus",
        item_ids: ["q41"],
      }) + "\n",
    );
  write("assessment.json", {
    item_id: "q1",
    status: "ai",
    actor: "Researcher",
    source: "local",
    instruction: "Check the second register.",
    references: ["Register B"],
  });
  run("desk", "state");
  const started = performance.now();
  const base = await start();
  t.diagnostic(
    "10,000 profiles, startup including snapshot " + Math.round(performance.now() - started) + " ms",
  );
  const headers = { "Content-Type": "application/json", Origin: base };
  const post = async (path, payload) => {
    const start = performance.now();
    const response = await fetch(base + path, { method: "POST", headers, body: JSON.stringify(payload) });
    assert.equal(response.status, 200);
    const bytes = await response.arrayBuffer();
    if (path === "/api") {
      t.diagnostic(
        [payload.op, payload.kind, payload.filters?.section].filter(Boolean).join(" ") +
          " " +
          (performance.now() - start).toFixed(1) +
          " ms, " +
          bytes.byteLength +
          " bytes",
      );
      assert.ok(bytes.byteLength < 64000);
    }
    return JSON.parse(Buffer.from(bytes).toString());
  };
  headers.Authorization = "Bearer " + (await post("/session", { key })).token;
  const legacy = await post("/api", { op: "home" });
  assert.equal(legacy.questions.unknown, legacy.questions.open);
  assert.equal(legacy.questions.steps, 3);
  assert.equal(legacy.questions.plan, legacy.questions.open - 3);
  assert.equal(legacy.page.rows[0].next_step, "Follow up with Milltown");
  assert.equal(legacy.queued, 0);
  run("desk", "assess", path.join(root, "assessment.json"));
  run(
    "desk",
    "assess",
    JSON.stringify({
      item_id: "q41",
      status: "manual",
      source: "office",
      actor: "Archivist",
      reason: "The archive requires a signature.",
    }),
  );
  const home = await post("/api", { op: "refresh" });
  assert.equal(home.size, 10000);
  assert.equal(home.groups.rows.length, 3);
  assert.equal(home.summary.ontology.status, "full");
  const groups = await post("/api", { op: "branches", by: "branch" });
  assert.equal(groups.groups.rows.length, 12);
  const scope = { branch: groups.groups.rows.find((g) => g.kind === "unlinked").key };
  const group = await post("/api", { op: "home", scope });
  assert.equal(group.size, 100);
  const pageOfPeople = await post("/api", { op: "people", scope, offset: 12 });
  assert.equal(pageOfPeople.page.rows.length, 12);
  assert.equal(pageOfPeople.page.total, 100);
  assert.equal((await post("/api", { op: "fs", scope })).fs.eligible, 100);
  assert.equal(home.questions.steps, 3);
  assert.equal(home.questions.overdue, 1);
  assert.equal((await post("/api", { op: "people", filters: { search: "Ada Vale" } })).page.total, 1);
  const reading = await post("/api", { op: "record", value: "p1", filters: { record: "r1" } });
  assert.equal(reading.record.marks.length, 2);
  assert.equal(reading.total, 3);
  assert.deepEqual(reading.record.relationships, ["father"]);
  const person = await post("/api", { op: "person", value: "p1" });
  assert.equal(person.person.related.length, 2);
  assert.ok(person.person.sources.some((r) => r.title === "Register entry 1"));
  assert.equal(person.searches.total, 4);
  assert.deepEqual(person.person.variants, ["Adelaide Vale"]);
  assert.equal(person.searches.rows[2].references[0].linked, false);
  await post("/api", { op: "person", value: "p1", filters: { section: "searches", log: "hintIndex" } });
  await post("/api", { op: "tree", kind: "picker", filters: { expand: "vale" } });
  const inbox = await post("/api", { op: "letters", filters: { search: "Milltown" } });
  assert.equal(inbox.selected.id, "letter");
  const branches = await post("/api", { op: "branchTasks" });
  assert.equal(branches.page.count, home.questions.open);
  const expanded = await post("/api", { op: "branchTasks", value: "q41", filters: { search: "q41" } });
  assert.equal(expanded.paths[0].distance, 5);
  const tree = (kind, fields = {}) => post("/api", { op: "tree", kind, ...fields });
  const graph = await tree("graph", { value: "p1" });
  assert.ok(graph.graph.nodes.length <= 24);
  assert.equal(graph.leads[0].person.id, "p82");
  const all = await tree("groups");
  assert.equal(all.population, 10000);
  assert.ok(all.page.rows.length <= 8 && all.page.total >= 8);
  const filters = { surname: "vale", area: "River Valley", branch: scope.branch };
  const subset = await tree("groups", { filters });
  assert.ok(subset.size > 0 && subset.size <= 100);
  assert.equal((await tree("places", { filters })).size, subset.size);
  assert.ok((await tree("places")).markers.length >= 2);
  assert.equal((await tree("index", { filters })).size, subset.size);
  assert.equal((await tree("branches", { filters })).size, subset.size);
  assert.equal((await tree("people", { filters })).size, subset.size);
  await post("/logout", {});
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const jpeg = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 680;
    canvas.height = 170;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#f5e6ca";
    ctx.fillRect(0, 0, 680, 170);
    ctx.font = "italic 32px Georgia";
    ctx.fillStyle = "#452f21";
    ctx.fillText("Ada Vale, born in Milltown in 1900.", 24, 60);
    ctx.fillText("Father Leon Vale.", 24, 130);
    return canvas.toDataURL("image/jpeg").split(",")[1];
  });
  fs.mkdirSync(path.join(root, "crops"), { recursive: true });
  fs.writeFileSync(path.join(root, "crops/r1.jpg"), Buffer.from(jpeg, "base64"));
  const capture = async (name) => {
    if (process.env.DESK_NAV)
      await page.screenshot({ path: path.join(process.env.DESK_NAV, name + ".png"), fullPage: true });
  };
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (req) => assert.equal(new URL(req.url()).origin, base));
  const open = async () => {
    await page.goto(base);
    assert.doesNotMatch(await page.content(), /Ada Vale|Vale family/);
    await page.fill("input[type=password]", key);
    await page.getByRole("button", { name: "Sign in" }).click();
    await page.getByRole("heading", { name: "Research overview" }).waitFor();
  };
  const act = async (name) => {
    const hidden = page.locator('nav [data-action="' + name + '"]');
    if ((await hidden.count()) && !(await hidden.isVisible()))
      await page.locator('[data-action="more"]').click();
    await page
      .locator('[data-action="' + name + '"]')
      .first()
      .click();
    await page.locator('main[aria-busy="false"]').waitFor();
  };
  await open();
  await act("tree");
  assert.match(await page.locator(".familyPicker").innerText(), /Main families/);
  await act("expandFamily");
  assert.equal(await page.locator(".treeCount").getAttribute("data-count"), "10000");
  assert.match(await page.locator(".familyChildren").innerText(), /Main line/);
  assert.match(await page.locator(".familyPicker aside").innerText(), /Ada Vale/);
  assert.ok((await page.locator(".familyChildren .familyChoice").count()) <= 7);
  await page.locator(".familyRow").filter({ hasText: "Wells" }).click();
  await page.getByText("Cited links · 2 / 3", { exact: true }).first().waitFor();
  assert.match(await page.locator(".familyPicker aside").innerText(), /Henry Wells/);
  assert.equal(await page.locator(".familyPicker aside .uncitedStep").count(), 1);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator(".mobilePath summary").click();
  await capture("path-390");
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.setViewportSize({ width: 1280, height: 900 });
  if (process.env.DESK_TREE) await page.screenshot({ path: process.env.DESK_TREE, fullPage: true });
  await act("expandFamily");
  await page.selectOption("#lang", "cs");
  assert.doesNotMatch(
    await page.locator(".familyChildren").innerText(),
    /Main line|Small offshoots|Unplaced/,
  );
  await page.selectOption("#lang", "en");
  await act("tree-places");
  await act("treeArea");
  const selectTree = async (field, value) => {
    await page.selectOption("#tree-" + field, value);
    await page.locator("main[aria-busy=false]").waitFor();
  };
  await selectTree("area", "River Valley");
  await act("tree-places");
  await act("pickFamily");
  await act("expandFamily");
  const branch = page.locator("[data-family-key]");
  while (
    !(await branch.evaluateAll((els, key) => els.some((el) => el.dataset.familyKey === key), scope.branch))
  ) {
    await act("nextBranches");
  }
  await branch.evaluateAll(
    (els, key) => els.find((el) => el.dataset.familyKey === key).click(),
    scope.branch,
  );
  await page.locator("main[aria-busy=false]").waitFor();
  assert.equal(await page.locator(".treeGeo").count(), 1);
  await act("tree-index");
  await act("pickFamily");
  await page.fill("#familyQuery", "Vale");
  await page.press("#familyQuery", "Enter");
  await act("family-az");
  await act("familyName");
  assert.equal(await page.locator(".treeMatrix").count(), 1);
  assert.equal(await page.locator("#tree-surname").count(), 0);
  for (const mode of ["branches", "places", "index", "groups"]) {
    await act("tree-" + mode);
    assert.equal(Number(await page.locator(".treeCount").getAttribute("data-count")), subset.size);
    assert.equal(await page.locator(".treeRemove").count(), 3);
  }
  await act("treeGroup");
  await page.locator(".treeHome").first().waitFor();
  await act("remove-branch");
  await selectTree("role", "residence");
  await page.locator(".treeEmpty").waitFor();
  await act("clearTree");
  assert.equal(await page.locator(".treeRemove").count(), 0);
  const findAda = async () => {
    await act("tree");
    await page.fill("#treeSearch input", "Ada Vale 1900");
    await page.locator("#treeSearch input").press("Enter");
    await page.locator("[data-action=treeHit]").first().press("Enter");
    await page.locator(".treeNode[aria-pressed=true]").waitFor();
  };
  await findAda();
  assert.ok((await page.locator(".treeCanvas .eventIcon").count()) >= 6);
  const beforeEvent = await page.locator(".treeCanvas").getAttribute("style");
  await page.locator(".treeDetail .eventIcon").first().click();
  await page.locator(".eventInfo").waitFor();
  assert.match(await page.locator(".eventInfo").innerText(), /1900/);
  assert.equal(await page.locator(".treeDetail .eventInfo").count(), 1);
  assert.equal(await page.locator(".treeCanvas").getAttribute("style"), beforeEvent);
  assert.match(await page.locator(".treeDetail .eventInfo").innerText(), /Register entry 1/);
  await page.locator("#treeSearch input").press("Escape");
  assert.equal(await page.locator(".treeDetail .eventInfo").count(), 1);
  await page.locator(".treeNode").filter({ hasText: "Leon Vale" }).click();
  await page.locator("main[aria-busy=false]").waitFor();
  assert.match(await page.locator(".treeDetail h2").first().innerText(), /Leon Vale/);
  assert.equal(await page.locator(".treeDetail .eventInfo").count(), 0);
  await page.goBack();
  await page.locator(".treeDetail .eventInfo").waitFor();
  await capture("inline");
  await act("eventSource");
  await page.locator(".recordSlide mark").waitFor();
  await page.goBack();
  await page.locator(".treeDetail .eventInfo [data-action=eventSource]:focus").waitFor();
  await page.keyboard.press("Escape");
  assert.ok(
    await page.locator(".treeCanvas > svg").evaluate((el) => el.clientWidth > 200 && el.clientHeight > 120),
  );
  assert.ok((await page.locator("[data-action=treeEndpoint]").count()) >= 2);
  await page.locator(".treeCanvas .documented").first().waitFor({ state: "attached" });
  await page.locator(".treeCanvas .uncited").first().waitFor({ state: "attached" });
  assert.ok(
    await page.locator(".treeTools").evaluate((el) => {
      const a = el.getBoundingClientRect();
      return [...document.querySelectorAll(".treeNode")].every((node) => {
        const b = node.getBoundingClientRect();
        return a.right <= b.left || a.left >= b.right || a.bottom <= b.top || a.top >= b.bottom;
      });
    }),
  );
  if (process.env.DESK_GRAPH) await page.screenshot({ path: process.env.DESK_GRAPH, fullPage: true });
  assert.match(await page.locator(".treeHeading").innerText(), /Leon Vale/);
  assert.match(await page.locator(".treeLead b").first().innerText(), /Profile 82 Vale/);
  await page.locator(".treeLead summary").first().click();
  assert.match(await page.locator(".treeLead").first().innerText(), /Register entry 82/);
  await act("zoomIn");
  await act("panRight");
  await page.locator(".treeEvidence summary").first().click();
  const transform = await page.locator(".treeCanvas").getAttribute("style");
  await act("treeLead");
  assert.match(await page.locator(".treeDetail").innerText(), /Profile 82 Vale/);
  await page.goBack();
  await page.locator(".treeEvidence[open]").first().waitFor();
  assert.equal(await page.locator(".treeCanvas").getAttribute("style"), transform);
  assert.equal(await page.locator("#treeSearch input").inputValue(), "Ada Vale 1900");
  await act("fitTree");
  await act("earlierTree");
  assert.match(await page.locator(".treeDetail h2").innerText(), /(Leon|Rosa) Vale/);
  await act("laterTree");
  assert.match(await page.locator(".treeDetail h2").innerText(), /Ada Vale/);
  await act("treePerson");
  await page.locator(".fact").first().waitFor();
  await page.locator("#view .eventLegend").first().waitFor();
  await capture("life");
  const mediaResponse = page.waitForResponse(
    (response) => response.url() === base + "/api" && response.request().postDataJSON()?.op === "record",
  );
  const mediaStart = performance.now();
  await act("profile-records");
  await page.locator(".recordSlide").waitFor();
  const media = await (await mediaResponse).body();
  t.diagnostic(
    "record with fictional scan " +
      (performance.now() - mediaStart).toFixed(1) +
      " ms, " +
      media.byteLength +
      " bytes",
  );
  assert.match(await page.locator(".recordSlide mark").innerText(), /Ada Vale, born/);
  await page.locator("[data-action=passage]").last().click();
  assert.match(await page.locator(".recordSlide mark").innerText(), /Father Leon/);
  await page.locator(".scanBox").waitFor();
  assert.match(await page.locator(".recordSlide").innerText(), /River Archive · Milltown births/);
  await capture("records");
  await act("zoomRecord");
  assert.ok(await page.locator(".scanWindow").evaluate((el) => el.scrollWidth > el.clientWidth));
  const swipe = async () =>
    page.locator(".recordSlide").evaluate((el) => {
      const touch = (type, x) =>
        el.dispatchEvent(
          new TouchEvent(type, {
            touches:
              type === "touchstart"
                ? [new Touch({ identifier: 1, target: el, clientX: x, clientY: 100 })]
                : [],
            changedTouches: [new Touch({ identifier: 1, target: el, clientX: x, clientY: 100 })],
          }),
        );
      touch("touchstart", 280);
      touch("touchend", 50);
    });
  await swipe();
  assert.equal(await page.inputValue("#viewer select"), "r1");
  await act("resetRecord");
  await act("fullRecord");
  await page.locator("dialog .scanBox").waitFor();
  await page.keyboard.press("Escape");
  await page.locator("dialog.recordFull").waitFor({ state: "detached" });
  await swipe();
  await page.getByText("No transcription available.", { exact: true }).waitFor();
  await page.selectOption("#viewer select", "r1");
  await page.locator(".scanBox").waitFor();
  await act("nextRecord");
  await page.getByText("No transcription available.", { exact: true }).waitFor();
  await page.locator(".recordSlide").press("ArrowRight");
  await page.locator(".originalText").filter({ hasText: "Ada died on" }).waitFor();
  assert.equal(await page.locator(".recordSlide mark").innerText(), "3 January 1962");
  await page.locator("[data-action=recordFact]").filter({ hasText: "Miller" }).click();
  assert.equal(await page.locator(".recordSlide mark").innerText(), "Miller");
  await act("profile-searches");
  assert.equal(await page.locator(".historyTable .findingRow").count(), 4);
  await capture("history");
  assert.equal(await page.locator(".historyTable .dates").count(), 1);
  const tableText = await page.locator(".historyTable").innerText();
  assert.match(tableText, /Check the parish boundary/);
  assert.match(tableText, /1900/);
  assert.match(tableText, /1902/);
  assert.match(tableText, /84–117/);
  assert.doesNotMatch(tableText, /hintMany|not_found|Another Ada/);
  await page.locator(".historyTable .original summary").last().click();
  assert.match(await page.locator(".historyTable").innerText(), /Another Ada/);
  await act("profile-checks");
  await capture("checks");
  await act("inspectSearch");
  assert.equal(await page.locator(".historyTable .findingRow:focus").count(), 1);
  await page.locator(".historyTable [data-action=historySource]").first().click();
  await page.locator(".recordSlide mark").waitFor();
  await act("profile-searches");
  await page.locator(".historyTable [data-action=historySource]:focus").waitFor();
  await act("treeProfile");
  await page.locator(".treeDetail").waitFor();
  await act("letters");
  assert.doesNotMatch(await page.locator(".reader").innerText(), /odeslano/);
  assert.equal(await page.locator(".reader .mailStatus.warning").count(), 1);
  assert.equal(await page.locator("[data-action=show-unclear]").count(), 0);
  await act("branchPicker");
  await act("chooseBranch");
  await act("letters");
  await act("planOrder");
  await page.fill('[name="brief"]', "Two register scans");
  await page.fill('[name="quote"]', "48.00");
  await page.fill('[name="due"]', "2031-01-04");
  await page.selectOption('[name="stage"]', "quoted");
  await page.fill(".picker input[type=search]", "q82");
  await act("findLinks");
  await page.locator(".matches input[value=q82]").check();
  await act("saveOrder");
  await act("linkMail");
  await page.fill(".picker input[type=search]", "shelf");
  await act("findLinks");
  await act("bind");
  assert.match(await page.locator(".reader").innerText(), /Index reference/);
  const api = async (payload) => {
    headers.Authorization = "Bearer " + (await post("/session", { key })).token;
    const data = await post("/api", payload);
    await post("/logout", {});
    return data;
  };
  const registry = await api({ op: "orders" });
  assert.equal(registry.selected.questions.length, 2);
  assert.equal(registry.selected.threads.length, 2);
  assert.match(await page.locator(".reader").innerText(), /€48/);
  assert.match(await page.locator(".reader").innerText(), /Milltown register copies/);
  await act("letters");
  assert.doesNotMatch(await page.locator(".reader").innerText(), /odeslano/);
  assert.match(await page.locator(".nextAction").innerText(), /Open order R-1/);
  if (process.env.DESK_INBOX) await page.screenshot({ path: process.env.DESK_INBOX, fullPage: true });
  await act("editPeople");
  await page.fill(".picker input[type=search]", "Ada Vale");
  await act("findLinks");
  await page.locator(".matches input").first().check();
  await act("savePeople");
  await act("openOrder");
  if (process.env.DESK_REGISTER) await page.screenshot({ path: process.env.DESK_REGISTER, fullPage: true });
  await act("editOrder");
  await page.fill('[name="result"]', "Index confirmed");
  await act("saveOrder");
  assert.match(await page.locator(".reader").innerText(), /Index confirmed/);
  await act("editOrder");
  await page.fill('[name="provider"]', "My edit");
  const recent = await api({ op: "orders" });
  await api({ op: "organize", action: "save", order_revision: recent.order_revision, brief: "Second plan" });
  await act("saveOrder");
  assert.equal(await page.inputValue('[name="provider"]'), "My edit");
  await act("reviewChanges");
  await act("saveOrder");
  await act("archiveOrder");
  await act("undoOrder");
  await act("openThread");
  await act("chooseOrder");
  await act("bind");
  assert.match(await page.locator(".reader .commission").first().innerText(), /R-\d+/);
  assert.doesNotMatch(await page.locator(".reader .commission").first().innerText(), /R-1$/);
  await act("undoOrder");
  assert.match(await page.locator(".reader .commission").first().innerText(), /R-1$/);
  await act("orders");
  await act("newOrder");
  await page.fill('[name="brief"]', "Future plan");
  await act("saveOrder");
  await act("archiveOrder");
  await act("remove");
  await act("undoOrder");
  assert.match(await page.locator(".reader").innerText(), /Future plan/);
  await act("branchTasks");
  await page.fill("#search input", "baptized");
  await page.locator("#search button").click();
  await page.locator("main[aria-busy=false]").waitFor();
  await act("taskRow");
  assert.equal(await page.locator(".taskBody [data-action=add]").count(), 1);
  await act("closeTask");
  assert.equal(await page.evaluate(() => document.activeElement.dataset.action), "taskRow");
  await page.fill("#search input", "q41");
  await page.locator("#search button").click();
  await page.locator("main[aria-busy=false]").waitFor();
  await act("collapseAll");
  assert.equal(await page.locator(".taskRow").count(), 0);
  await act("toggleHouse");
  assert.match(await page.locator(".taskRow").first().innerText(), /5 links to Ada Vale/);
  assert.match(await page.locator(".houseBar").first().innerText(), /2 tasks\b/);
  await act("taskRow");
  if (process.env.DESK_TASKS) await page.screenshot({ path: process.env.DESK_TASKS, fullPage: true });
  assert.match(await page.locator(".taskBody").innerText(), /Profile 41 Vale/);
  await act("openOrder");
  await page.goBack();
  await page.locator(".taskBody").waitFor();
  await page.locator(".connection summary").click();
  assert.match(await page.locator(".connection").innerText(), /Register entry 1/);
  assert.equal(await page.locator(".houseBar[aria-expanded=true]").count(), 1);
  await page.selectOption("#taskPriority", "high");
  await page.locator("main[aria-busy=false]").waitFor();
  assert.equal(await page.inputValue("#taskPriority"), "high");
  assert.equal(JSON.parse(run("desk", "state")).tasks.length, 0);
  await page.selectOption("#taskPriority", "");
  await page.locator("main[aria-busy=false]").waitFor();
  await open();
  await page.mouse.move(1, 1);
  assert.match(await page.locator(".metric").last().innerText(), /Hard errors · [1-9]/);
  const bars = await page
    .locator(".pair .measure .track")
    .evaluateAll((els) => els.map((e) => e.getBoundingClientRect().x));
  assert.ok(bars.length >= 2 && new Set(bars).size === 1, "branch bars must have a common baseline");
  if (process.env.DESK_SCREENSHOT)
    await page.screenshot({ path: process.env.DESK_SCREENSHOT, fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  const firstStep = page.locator("button.stepRow").first();
  const firstBox = await firstStep.boundingBox();
  assert.ok(firstBox.y >= 0 && firstBox.y + firstBox.height <= 844);
  if (process.env.DESK_PHONE) await page.screenshot({ path: process.env.DESK_PHONE, fullPage: true });
  await act("focus-overdue");
  await act("step");
  await page.getByRole("heading", { name: "Profile 41 Vale", exact: true }).waitFor();
  if (process.env.DESK_PROFILE) await page.screenshot({ path: process.env.DESK_PROFILE, fullPage: true });
  await act("relative");
  await page.getByRole("heading", { name: "Profile 82 Vale", exact: true }).waitFor();
  await page.goBack();
  await page.getByRole("heading", { name: "Profile 41 Vale", exact: true }).waitFor();
  await act("profile-checks");
  await page
    .locator(".historyPanels summary")
    .filter({ hasText: /^Events/ })
    .click();
  await page.locator(".historyPanels [data-action=next]").first().click();
  await page.locator('main[aria-busy="false"]').waitFor();
  assert.ok(
    await page
      .locator(".historyPanels details[open] summary")
      .filter({ hasText: /^Events/ })
      .count(),
    "paging history must keep the selection open",
  );
  await page.goBack();
  await page.locator(".historyPanels .returned[data-action=next]").waitFor();
  assert.ok(await page.locator(".historyPanels details[open]").count());
  await page.goBack();
  await page.locator('[data-action="focus-overdue"][aria-pressed=true]').waitFor();
  assert.equal(await page.evaluate(() => document.activeElement.dataset.action), "step");
  await act("ontology");
  await page.locator(".resultsFirst [data-action=person]").first().click();
  await page.locator(".finding h2").first().waitFor();
  await act("people");
  await page.fill("#search input", "No such profile");
  await page.press("#search input", "Enter");
  await page.locator(".empty").first().waitFor();
  await page.fill("#search input", "Profile 82 Vale");
  await page.press("#search input", "Enter");
  await page.getByRole("button", { name: "Profile 82 Vale", exact: true }).click();
  await act("profile-checks");
  await page.locator("#decision").waitFor();
  assert.match(await page.locator("#view .cap .caption").first().innerText(), /Miller's Quay/);
  assert.match(await page.locator("a.family").getAttribute("href"), /^https:\/\/family[.]invalid\//);
  assert.equal(await page.locator("a.family").getAttribute("rel"), "noopener noreferrer");
  assert.equal(await page.locator("a.family").getAttribute("referrerpolicy"), "no-referrer");
  await act("profile-life");
  await act("relative");
  await act("relative");
  const pending = Promise.withResolvers();
  await page.route(
    "**/api",
    async (route) => {
      await pending.promise;
      await route.continue();
    },
    { times: 1 },
  );
  await page.goBack();
  await page.locator('main[aria-busy="true"]').waitFor();
  await page.goBack();
  pending.resolve();
  await page.locator('main[aria-busy="false"]').waitFor();
  await page.getByRole("heading", { name: "Profile 82 Vale", exact: true }).waitFor();
  await act("profile-checks");
  await page.selectOption("#priority", "high");
  await page.selectOption("#decision", "ai");
  await page.selectOption("#source", "office");
  assert.match(await page.locator("#decisionForm").innerText(), /Unknown archive access/);
  await page.selectOption("#source", "local");
  assert.doesNotMatch(await page.locator("#decisionForm").innerText(), /Unknown archive access/);
  await page.fill("#decisionForm [name=instruction]", "Inspect the index");
  await act("saveDecision");
  await page.locator('[data-action="add"]').waitFor();
  assert.equal(await page.inputValue("#priority"), "high");
  assert.equal(JSON.parse(run("desk", "state")).tasks.length, 0);
  await act("add");
  await page.selectOption("#priority", "low");
  await page.route(
    "**/api",
    async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), stale: true } });
    },
    { times: 1 },
  );
  await act("saveDecision");
  assert.match(await page.locator(".notice").innerText(), /Saved.*refresh failed/i);
  assert.equal(await page.inputValue("#priority"), "low");
  await page.locator("#decisionForm").getByText("Save assessment").waitFor();
  await act("queue");
  await page.getByText("Inspect the index", { exact: true }).first().waitFor();
  await act("undo");
  await page.goBack();
  await page.locator("#decisionForm").waitFor();
  assert.equal(await page.locator('#decision option[value=""]:enabled').count(), 0);
  await act("withdrawDecision");
  assert.equal(await page.inputValue("#withdrawForm textarea"), "");
  await page.fill("#withdrawForm textarea", "Discard this");
  await act("cancelWithdrawal");
  assert.equal(await page.inputValue("#decision"), "ai");
  await act("withdrawDecision");
  assert.equal(await page.inputValue("#withdrawForm textarea"), "");
  await page.fill("#withdrawForm textarea", "New evidence");
  await act("confirmWithdrawal");
  assert.equal(await page.inputValue("#decision"), "");
  assert.equal(await page.inputValue("#priority"), "low");
  await act("branches");
  await page.locator("tbody button").first().focus();
  await page.keyboard.press("ArrowRight");
  assert.equal(await page.evaluate(() => document.activeElement.dataset.action), "group-people");
  const firstCell = page.locator("tbody td").first();
  const x = (await firstCell.boundingBox()).x;
  await page.locator(".tablewrap").evaluate((el) => {
    el.scrollLeft = el.scrollWidth;
  });
  assert.ok(Math.abs((await firstCell.boundingBox()).x - x) < 2);
  assert.ok((await page.locator('[data-action="signout"]').boundingBox()).height >= 44);
  await page.locator(".tablewrap").evaluate((el) => {
    el.scrollLeft = 0;
  });

  await page.setViewportSize({ width: 1280, height: 900 });
  await act("branches");
  await act("next");
  const saved = await page.locator("tbody").innerText();
  await act("group-birth_place");
  await page.goBack();
  await page.locator("#group").waitFor();
  await page.locator('main[aria-busy="false"]').waitFor();
  assert.equal(await page.locator("tbody").innerText(), saved);
  await act("questions");
  await page.locator(".choice").nth(1).click();
  await page.locator('main[aria-busy="false"]').waitFor();
  await act("next");
  assert.ok(await page.locator(".work .finding").count(), "a new page must select a question");
  await act("branches");
  await act("group-label");
  await act("fs");
  await act("clear");
  await act("fs");
  await page.getByText("AB1-234", { exact: false }).first().waitFor();
  await act("home");
  await act("ai");
  await page.getByText("Where was Ada baptized?", { exact: true }).first().click();
  await page.locator('main[aria-busy="false"]').waitFor();
  await page.fill(".editor textarea", "<img src=x> Check the duplicate.");
  await act("add");
  await page.getByText("<img src=x> Check the duplicate.", { exact: true }).first().waitFor();
  assert.equal(await page.locator("img").count(), 0);
  await open();
  await act("queue");
  await act("remove");
  await act("undo");
  await page.getByText("<img src=x> Check the duplicate.", { exact: true }).first().waitFor();
  assert.match(run("report", "handoff"), /Check the duplicate/);
  await page.setViewportSize({ width: 390, height: 844 });

  for (const action of [
    "home",
    "branches",
    "quality",
    "ontology",
    "fs",
    "questions",
    "letters",
    "activity",
    "researchers",
    "queue",
  ]) {
    await act(action);
    await page.waitForFunction(() => document.querySelector("main").getAttribute("aria-busy") === "false");
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, action);
  }
  for (const lang of ["en", "cs", "fr"]) {
    await page.selectOption("#lang", lang);
    await findAda();
    const fullyVisible = await page.locator(".treeSurface").evaluate((surface) => {
      const bounds = surface.getBoundingClientRect();
      return [...surface.querySelectorAll(".treeNode")].filter((el) => {
        const node = el.getBoundingClientRect();
        return (
          node.left >= bounds.left &&
          node.right <= bounds.right &&
          node.top >= bounds.top + 46 &&
          node.bottom <= bounds.bottom
        );
      }).length;
    });
    assert.ok(fullyVisible >= 3, "Show Ada and both parents on phones");
    await act("treePerson");
    await act("profile-records");
    await page.locator(".scanBox").waitFor();
    await capture(lang + "-records");
    assert.ok(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      "records " + lang,
    );
    await act("profile-searches");
    await capture(lang + "-history");
    assert.ok(
      await page
        .locator(".historyTable .group th")
        .first()
        .evaluate((h) => h.clientWidth > 300),
    );
    assert.ok(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      "history " + lang,
    );
    assert.equal(await page.locator(".historyTable .findingRow").count(), 4);
    await page.goBack();
    await page.locator(".treeDetail").waitFor();
    await act("treeRelative");
    await act("treePerson");
    await page.locator(".fact").first().waitFor();
    await page.goBack();
    await page.locator(".treeDetail").waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "tree " + lang);
    await act("letters");
    await act("show-overdue");
    await page.locator(".readRow").first().press("Enter");
    await page.locator(".reader:visible").waitFor();
    await act("openOrder");
    await act("openQuestion");
    await page.locator(".finding [data-action=person]").first().press("Enter");
    await page.getByRole("heading", { name: "Profile 41 Vale", exact: true }).waitFor();
    for (const selector of [".finding", ".orderFacts", ".nextAction"]) {
      await page.goBack();
      await page.locator(selector).first().waitFor();
    }
    await act("backList");
    assert.equal(await page.locator("[data-action=show-overdue]").getAttribute("aria-pressed"), "true");
    for (const action of ["letters", "orders", "branchTasks"]) {
      await act(action);
      if (action === "branchTasks") await act("taskRow");
      else await act("readRow");
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), action + lang);
      if (action !== "branchTasks") await act("backList");
    }
    await act("home");
    await page.selectOption("#lang", lang);
    await act("home");
    assert.equal(await page.locator("html").getAttribute("lang"), lang);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  }
  await page.route("**/api", (route) => route.fulfill({ status: 401, body: "{}" }), { times: 1 });
  await act("home");
  await page.locator('[data-action="reopen"]').waitFor();
  await open();
  await act("signout");
  assert.doesNotMatch(await page.content(), /Check the duplicate|Vale family/);
  assert.deepEqual(errors, []);
});
