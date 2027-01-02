// Run Astro against an isolated fictional workspace and a private copy of the site.
import { execFileSync, spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import path from 'node:path';
import { gunzipSync } from 'node:zlib';

export function privacySite(t, temp, root, database) {
  const env = {
    ...process.env, GENEALOGY_MEDIA_ROOT: root, GENEALOGY_ENGINE_DB: database,
    GENEALOGY_STATIC_OUT: './dist-static', GENEALOGY_MODE: 'server', HOST: '127.0.0.1', PORT: '0',
  };
  const python = (...args) => execFileSync('python3', args, { cwd: '../..', env, encoding: 'utf8' });
  // Keep the build stamp, generated gate, server and static output away from the working tree.
  const web = path.join(temp, 'web');
  fs.mkdirSync(web);
  // Not Python's bytecode: a test running beside this one can replace it while it is copied.
  const filter = from => path.basename(from) !== '__pycache__';
  for (const name of ['src', 'scripts', 'gate', 'astro.config.mjs', 'package.json', 'tsconfig.json']) {
    fs.cpSync(name, path.join(web, name), { recursive: true, filter });
  }
  // Share packages and CLI tools, but let each build replace its own .astro/vite-sync and .vite caches.
  const modules = path.join(web, 'node_modules');
  fs.mkdirSync(modules);
  for (const name of fs.readdirSync('node_modules')) {
    if (name.startsWith('.') && name !== '.bin') continue;
    const source = path.resolve('node_modules', name);
    if (fs.statSync(source).isDirectory()) fs.symlinkSync(source, path.join(modules, name), 'junction');
  }
  fs.cpSync('../ontology', path.join(temp, 'ontology'), { recursive: true }); // word lists that the site shares with the engine
  const build = mode => execFileSync('npm', ['run', 'build:' + mode], { cwd: web, env });
  const start = () => {
    build('ssr');
    return startServer(t, web, env);
  };
  return { web, env, python, build, start, out: path.join(web, 'dist-static') };
}

function startServer(t, web, env) {
  const server = spawn(process.execPath, ['dist/server/entry.mjs'], { cwd: web, env, stdio: ['ignore', 'pipe', 'inherit'] });
  t.after(async () => {
    if (server.kill()) await once(server, 'exit');
  });
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('SSR startup timed out')), 15000);
    server.on('exit', code => {
      clearTimeout(timer);
      reject(new Error(`SSR exited with ${code}`));
    });
    server.stdout.on('data', chunk => {
      const url = chunk.toString().match(/http:\/\/127\.0\.0\.1:\d+/);
      if (url) {
        clearTimeout(timer);
        resolve(url[0]);
      }
    });
  });
}

/** Every file of a static build as text, the packed search index unpacked. */
export function readAll(out) {
  const files = {};
  for (const name of fs.readdirSync(out, { recursive: true }).map((f) => f.split(path.sep).join('/'))) {
    const full = path.join(out, name);
    if (!fs.statSync(full).isFile()) continue;
    const raw = fs.readFileSync(full);
    files[name] = (raw[0] === 0x1f && raw[1] === 0x8b ? gunzipSync(raw) : raw).toString('utf8');
  }
  return files;
}

export async function searchPage(browser, out) {
  // A fresh context reads only this build's files, including its Wasm and index fragments.
  const page = await browser.newPage();
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    const file = path.join(out, url.pathname);
    if (url.origin !== 'http://fixture.test' || !fs.existsSync(file)) return route.abort();
    return route.fulfill({ path: url.pathname.endsWith('/') ? path.join(file, 'index.html') : file });
  });
  await page.goto('http://fixture.test/search/');
  return page;
}
