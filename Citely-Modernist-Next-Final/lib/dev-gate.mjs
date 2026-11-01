// A password in front of the dev site (functions/_middleware.js runs this on every request to a
// Cloudflare Pages project). With no DEV_GATE_PASSWORD secret on the project (hack, admin) it
// does nothing, so only the project that has the secret is gated.
const encoder = new TextEncoder();

// Hashing both sides first gives equal-length inputs, so the comparison cannot leak the length.
async function same(a, b) {
  const [x, y] = await Promise.all([a, b].map(s => crypto.subtle.digest('SHA-256', encoder.encode(s))));
  const [u, v] = [new Uint8Array(x), new Uint8Array(y)];
  let diff = 0;
  for (let i = 0; i < u.length; i++) diff |= u[i] ^ v[i];
  return diff === 0;
}

function credentials(header) {
  const match = /^Basic ([A-Za-z0-9+/=]+)$/.exec(header || '');
  if (!match) return null;
  try {
    const text = atob(match[1]);
    const i = text.indexOf(':');
    return i < 0 ? null : { user: text.slice(0, i), password: text.slice(i + 1) };
  } catch { return null; }
}

export async function gate(request, env, next) {
  const password = env.DEV_GATE_PASSWORD;
  if (!password) return next();
  const given = credentials(request.headers.get('authorization'));
  // Both comparisons always run, so a wrong username takes as long as a wrong password.
  const ok = given && (await same(given.user, 'dev')) & (await same(given.password, password));
  if (ok) return next();
  return new Response('Citely dev. Sign in to continue.', {
    status: 401,
    headers: { 'www-authenticate': 'Basic realm="Citely dev", charset="UTF-8"', 'cache-control': 'no-store', 'x-robots-tag': 'noindex' },
  });
}
