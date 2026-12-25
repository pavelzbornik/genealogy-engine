// Invite gate for Netlify (Edge Function). engine/web/scripts/gate.mjs writes netlify/edge-functions/gate.js from
// this template during `npm run build:static`; do not edit the output by hand. Visitors get in only through a personal
// link /?k=<key> (`python -m engine invites add`). Only SHA-256 hashes of the keys are here, never the keys. The gate
// swaps the key in the address for an HttpOnly cookie and redirects to the address without it, marked `_gate=1`. When
// that request arrives without the cookie, the browser did not keep it and the login page says so. A revoked link stops
// working on the next deploy, old cookies included.
const HASHES = new Set(__HASHES__);
const COOKIE = __COOKIE__;
const LOGIN = __LOGIN__;
const MARKER = '_gate';   // the login page script reads it too
const ROBOTS = 'noindex, nofollow';

async function valid(key) {
  if (!key) return false;
  const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(key));
  return HASHES.has(Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, '0')).join(''));
}

function withoutKey(url, marked = false) {
  const target = new URL(url);
  target.searchParams.delete('k');
  target.searchParams.delete(MARKER);
  if (marked) target.searchParams.set(MARKER, '1');
  // Collapse leading slashes: "https://site//other.site/?k=…" would otherwise redirect to "//other.site/".
  return target.pathname.replace(/^[\/\\]+/, '/') + target.search;
}

export default async (request, context) => {
  const url = new URL(request.url);
  if (url.pathname === LOGIN) return context.next();
  const cookieOk = await valid(context.cookies.get(COOKIE));

  if (url.searchParams.has('k')) {
    const key = url.searchParams.get('k');
    const headers = { location: withoutKey(url), 'cache-control': 'no-store', 'referrer-policy': 'no-referrer', 'x-robots-tag': ROBOTS };
    if (await valid(key)) {
      headers.location = withoutKey(url, true);
      headers['set-cookie'] = `${COOKIE}=${key}; Max-Age=31536000; Path=/; HttpOnly; Secure; SameSite=Lax`;
      return new Response(null, { status: 302, headers });
    }
    if (cookieOk) return new Response(null, { status: 302, headers });   // stale link, but the visitor has a valid cookie
  } else if (cookieOk) {
    if (url.searchParams.has(MARKER)) {
      return new Response(null, { status: 302, headers: { location: withoutKey(url), 'cache-control': 'no-store', 'x-robots-tag': ROBOTS } });
    }
    const res = await context.next();
    res.headers.set('X-Robots-Tag', ROBOTS);
    return res;
  }

  // The login page tells an invalid link (k) and a lost cookie (the marker) apart by the address.
  const login = await fetch(new URL(LOGIN, url));
  return new Response(await login.text(), {
    status: 401,
    headers: { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store', 'referrer-policy': 'no-referrer', 'x-robots-tag': ROBOTS },
  });
};

export const config = { path: '/*' };
