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

test("private workspace, from a local assessment to a persisted handoff", async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "desk-"));
  const key = randomBytes(32).toString("hex");
  const env = { ...process.env, GENEALOGY_DESK_KEY: key };
  delete env.GENEALOGY_ENGINE_DB;
  const cli = ["-I", "-X", "utf8", "cli.py", "--root", root];
  const run = (...args) => execFileSync("python3", [...cli, ...args], { env, encoding: "utf8" });
  const write = (file, data) => {
    fs.mkdirSync(path.dirname(path.join(root, file)), { recursive: true });
    fs.writeFileSync(path.join(root, file), JSON.stringify(data));
  };
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  write("project.json", {
    id: "sample",
    name: "Vale family",
    locale: "en",
    layout: "english",
    root_person_id: "p1",
    lineages: [{ slug: "vale", name: "Vale", anchor_person_id: "p1", forms: ["Vale"] }],
  });
  const people = {},
    links = {},
    events = {},
    records = {},
    snapshots = {};
  const items = { q1: { id: "q1", title: "Where was Ada baptized?", source_ids: ["local"], person_ids: ["p1"] } };
  for (let i = 1; i <= 10000; i++) {
    const id = "p" + i,
      name = i === 1 ? "Ada" : "Profile " + i,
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
          year:
            i <= 511
              ? 1900 - 25 * Math.floor(Math.log2(i))
              : i <= 3500
                ? 1950
                : (i % 100 === 1 ? 1790 : 1820) + Math.floor(i / 100),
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
        date: { year: (events["b" + i]?.date.year || 1820) + 62, precision: "year" },
        participants: [{ person_id: id, role: "principal" }],
        place_id: i % 4 ? "town" : null,
      };
    if (i % 41 === 0)
      items["q" + i] = { id: "q" + i, title: "Identify the witness in entry " + i, person_ids: [id] };
  }
  write("data/persons/p.json", people);
  write("data/relationships/r.json", links);
  write("data/places.json", { town: { id: "town", name: "Milltown" } });
  write("data/events/unlinked/b.json", events);
  write("data/records/book.json", records);
  write("work/fs_sync/snapshot-one.json", { sources: snapshots });
  write("data/research/sources.json", {
    local: { id: "local", name: "Local copies", kind: "local" },
    office: { id: "office", name: "Town archive" },
  });
  write("data/research/items.json", items);
  write("data/research/requests.json", {
    letter: { id: "letter", title: "Milltown register copies", item_ids: ["q41"], source_id: "office" },
  });
  write("assessment.json", {
    item_id: "q1",
    status: "ai",
    actor: "Researcher",
    source: "local",
    instruction: "Check the second register.",
    references: ["Register B"],
  });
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
  const started = performance.now();
  const server = spawn("python3", [...cli, "desk", "serve"], { env, stdio: ["ignore", "pipe", "inherit"] });
  t.after(async () => {
    if (server.kill()) await once(server, "exit");
  });
  const base = await new Promise((resolve, reject) => {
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
  t.diagnostic("10,000 profiles, startup including snapshot " + Math.round(performance.now() - started) + " ms");
  const headers = { "Content-Type": "application/json", Origin: base };
  const post = async (path, payload) => {
    const start = performance.now();
    const response = await fetch(base + path, { method: "POST", headers, body: JSON.stringify(payload) });
    assert.equal(response.status, 200);
    const bytes = await response.arrayBuffer();
    if (path === "/api") {
      t.diagnostic(
        payload.op + " " + (performance.now() - start).toFixed(1) + " ms, " + bytes.byteLength + " bytes",
      );
      assert.ok(bytes.byteLength < 64000);
    }
    return JSON.parse(Buffer.from(bytes).toString());
  };
  headers.Authorization = "Bearer " + (await post("/session", { key })).token;
  const home = await post("/api", { op: "home" });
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
  await post("/logout", {});
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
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
    await page
      .locator('[data-action="' + name + '"]')
      .first()
      .click();
    await page.locator('main[aria-busy="false"]').waitFor();
  };
  await open();
  if (process.env.DESK_SCREENSHOT) await page.screenshot({ path: process.env.DESK_SCREENSHOT, fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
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
  if (process.env.DESK_PHONE) await page.screenshot({ path: process.env.DESK_PHONE, fullPage: true });
  await page.setViewportSize({ width: 1280, height: 900 });
  await act("branches");
  await act("next");
  const saved = await page.locator("tbody").innerText();
  await act("group-birth_place");
  await page.goBack();
  await page.locator("#group").waitFor();
  await page.locator('main[aria-busy="false"]').waitFor();
  assert.equal(await page.locator("tbody").innerText(), saved);
  await act("group-label");
  await act("fs");
  await act("clear");
  await act("fs");
  await page.getByText("AB1-234", { exact: false }).first().waitFor();
  await act("home");
  await act("ai");
  await page.getByText("Where was Ada baptized?", { exact: true }).first().click();
  await page.fill("textarea", "<img src=x> Check the duplicate.");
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
  for (const lang of ["cs", "fr"]) {
    await page.selectOption("#lang", lang);
    await act("home");
    assert.equal(await page.locator("html").getAttribute("lang"), lang);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  }
  await act("signout");
  assert.doesNotMatch(await page.content(), /Check the duplicate|Vale family/);
  assert.deepEqual(errors, []);
});
