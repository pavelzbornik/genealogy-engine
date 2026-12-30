// FamilySearch status check. How to use it and what it can't see: status-check.md.
// Evaluate this file right after every page load, then `fsStatus.check({page: 'profile'|'image'})` or `{request: '/path/'}`.
(() => {
  const SITE = 'www.familysearch.org';
  const SIGNIN_HOST = 'ident.familysearch.org';
  const DEFAULT_SIZE = 250; // the browser keeps this many entries until prepare() raises it
  const SIZE = 5000;
  const BLOCK = /access denied|too many requests|just a moment|captcha|forbidden|unusual traffic/i;
  const PAGE_REQUESTS = {
    image: () => ['/records/images/orchestration/'],
    profile: () => {
      const m = location.pathname.match(/^\/(?:[a-z]{2}\/)?tree\/person\/[^/]+\/([A-Z0-9]{4}-[A-Z0-9]{2,4})(?:\/|$)/);
      return m ? [`/service/tree/tree-data/v8/person/${m[1]}/`] : null;
    },
  };
  // Known optional endpoints on www.familysearch.org where HTTP 404 means "no data", never a refusal.
  // 403, 429, 503 and other >= 400 statuses on these paths are still refusals.
  const OPTIONAL_404 = [
    /^\/service\/memories\/tps\/persons\/[^/]+\/portrait$/,
    /^\/service\/external\/hints\/myheritage\/persons\/[^/]+\/hints$/,
  ];

  if (window.fsStatus) return window.fsStatus.prepare();

  const entries = () => performance.getEntriesByType('resource');
  const status = (e) => (typeof e.responseStatus === 'number' ? e.responseStatus : 0);
  const parse = (url) => { try { return new URL(url, `https://${SITE}`); } catch (e) { return null; } };
  const onSite = (url) => url !== null && url.host === SITE;
  const isSignin = () => location.host === SIGNIN_HOST
    || /^\/(?:[a-z]{2}\/)?(?:auth\/familysearch\/login|identity\/login)(?:\/|$)/.test(location.pathname);
  const isOptional404 = (url, code) => code === 404 && onSite(url)
    && OPTIONAL_404.some((re) => re.test(url.pathname));
  // Paths can hold person IDs, names or tokens, so only these route words stay.
  const ROUTE = new Set([
    '', 'auth', 'card', 'en', 'hints', 'identity', 'images', 'login', 'memories', 'myheritage',
    'orchestration', 'person', 'persons', 'platform', 'portrait', 'r9', 'records', 'service',
    'summary', 'tree', 'v8',
  ]);
  const safeUrl = (url) => (url === null ? '*' : `${url.protocol}//${url.host}`
    + url.pathname.split('/').map((s) => (ROUTE.has(s) ? s : '*')).join('/'));
  const under = (pathname, path) => pathname === path || pathname.startsWith(path.endsWith('/') ? path : `${path}/`);
  const address = () => `${location.host}${location.pathname}#${new URLSearchParams(location.search).get('i')}`;

  // Kept in this closure for the life of the document; a new document needs the file again.
  let late = false;
  let full = false;
  let cleared = false;
  let first = null;
  let prepared = false;
  let since = 0;
  let checkedAddress = null;

  function prepare() {
    const list = entries();
    if (!prepared) {
      prepared = true;
      late = list.length >= DEFAULT_SIZE;
      first = list[0] || null;
      checkedAddress = address();
      performance.addEventListener('resourcetimingbufferfull', () => { full = true; });
      performance.setResourceTimingBufferSize(SIZE);
      const clear = performance.clearResourceTimings;
      performance.clearResourceTimings = () => { cleared = true; clear.call(performance); };
    } else {
      // The next image or page inside the same document: only requests from now on are its own.
      since = performance.now();
      checkedAddress = null;
    }
    return { prepared: !late, entries: list.length, samePage: since > 0 };
  }

  function recordStatus(code, url, seen, { refusals, notFound, optional404 }) {
    if (code < 400) return;
    if (isOptional404(url, code)) { optional404.count += 1; return; }
    if (code === 404 || code === 410) {
      notFound.push({ status: code, url: safeUrl(url), seen });
      return;
    }
    refusals.push({ status: code, url: safeUrl(url), seen });
  }

  function sentry(buckets, reasons) {
    const root = window.__SENTRY__;
    if (!root) return false;
    let readable = false;
    try {
      const scopes = new Set();
      for (const c of Object.values(root)) {
        if (!c || typeof c !== 'object') continue;
        // Sentry v8/v9/v10 (defaultCurrentScope, defaultIsolationScope, globalScope, stack._isolationScope)
        // and Sentry v7 (hub._isolationScope, hub._stack[].scope).
        for (const scope of [c.defaultCurrentScope, c.defaultIsolationScope, c.globalScope, c.stack?._isolationScope, c._isolationScope]) {
          if (scope) scopes.add(scope);
        }
        if (Array.isArray(c._stack)) {
          for (const frame of c._stack) if (frame?.scope) scopes.add(frame.scope);
        }
      }
      for (const scope of scopes) {
        if (!Array.isArray(scope?._breadcrumbs)) continue;
        readable = true;
        for (const crumb of scope._breadcrumbs) {
          const code = crumb.data?.status_code;
          if (code === undefined) continue;
          if (!Number.isFinite(Number(code))) reasons.add('sentry-unreadable');
          else recordStatus(Number(code), crumb.data.url ? parse(String(crumb.data.url)) : null, 'sentry', buckets);
        }
      }
    } catch (e) {
      readable = false;
    }
    if (!readable) reasons.add('sentry-unreadable');
    return true;
  }

  async function check({ page: pageKind, request, waitMs = 10000 } = {}) {
    await new Promise((resolve) => setTimeout(resolve, waitMs));
    const refusals = [];
    const notFound = [];
    const optional404 = { count: 0 };
    const buckets = { refusals, notFound, optional404 };
    const reasons = new Set();
    const list = entries().map((e) => ({ url: parse(e.name), status: status(e), start: e.startTime, name: e.name }));

    const page = performance.getEntriesByType('navigation')[0];
    const pageStatus = page ? status(page) : 0;
    if (pageStatus >= 400) {
      recordStatus(pageStatus, parse(page.name), 'page', buckets);
      if (pageStatus === 404 || pageStatus === 410) reasons.add('page-not-found');
    } else if (pageStatus !== 200) {
      reasons.add('page-status-unknown');
    }

    for (const e of list) recordStatus(e.status, e.url, 'request', buckets);

    const signinPage = isSignin();
    const currentSite = (url) => (signinPage ? url !== null && (url.host === SITE || url.host === SIGNIN_HOST) : onSite(url));
    if (list.some((e) => e.status === 0 && currentSite(e.url))) reasons.add('status-0-on-site');
    if (late) reasons.add('prepared-late');
    if (full || list.length >= SIZE) reasons.add('list-full');
    // Look at the whole list: requests that began before the first entry but ended later sort in front of it.
    if (first && !list.some((e) => e.name === first.name && e.start === first.startTime)) cleared = true;
    if (cleared) reasons.add('list-cleared');

    if (checkedAddress !== null && checkedAddress !== address()) reasons.add('page-changed');
    else checkedAddress = address();

    const preset = typeof pageKind === 'string' && Object.hasOwn(PAGE_REQUESTS, pageKind) ? PAGE_REQUESTS[pageKind]() : null;
    const rawRequest = request !== undefined ? request : preset;
    const wanted = Array.isArray(rawRequest) ? rawRequest : [rawRequest];

    if (signinPage) {
      reasons.add('signed-out');
    } else if (!wanted.length || !wanted.every((r) => typeof r === 'string' && /^\/[^/?#]+[^?#]*$/.test(r))) {
      reasons.add('no-request-named');
    } else {
      for (const path of wanted) {
        const own = list.filter(
          (e) => onSite(e.url) && e.start >= since && under(e.url.pathname, path) && !isOptional404(e.url, e.status),
        );
        if (!own.length) reasons.add('own-request-missing');
        else if (own.some((e) => e.status === 404 || e.status === 410)) reasons.add('own-request-not-found');
        else if (!own.some((e) => e.status === 200) && own.some((e) => e.status > 0 && e.status < 400)) {
          reasons.add('own-request-not-200');
        }
      }
    }

    const text = document.body ? document.body.innerText : null;
    if (typeof text !== 'string') reasons.add('page-text-unreadable');
    else if (BLOCK.test(text)) reasons.add('block-text');

    const hasSentry = sentry(buckets, reasons);
    if (notFound.length && !reasons.has('own-request-not-found') && !reasons.has('page-not-found')) {
      reasons.add('unexpected-404');
    }
    let verdict = 'ok';
    if (refusals.length) verdict = 'refused';
    else if (signinPage && reasons.size === 1 && reasons.has('signed-out')) verdict = 'signed_out';
    else if (reasons.size) verdict = 'unknown';
    return {
      verdict,
      refusals: refusals.slice(0, 10),
      notFound: notFound.slice(0, 10),
      optional404: optional404.count,
      reasons: [...reasons],
      entries: list.length,
      otherHostsZero: list.filter((e) => e.status === 0 && !currentSite(e.url)).length,
      sentry: hasSentry,
    };
  }

  window.fsStatus = { prepare, check };
  return prepare();
})()
