// How the admin console sends its session to each environment's API. Prod and dev hold the session in the
// API's HttpOnly cookie: the console (admin.citelyapp.tech) is same-site with their API hosts, so the cookie
// travels with a credentialed request, and no script ever holds a token for them. Any other environment
// (hack, whose API is on another domain, and this site's own API in tests) keeps the Bearer token for this tab.

export const COOKIE_ENVS = new Set(['prod', 'dev']);

export const usesCookie = (envId) => COOKIE_ENVS.has(envId);

/** The fetch options for one call. A cookie environment never gets a token, even one stored by an earlier version,
 *  and says the call is the console's: the API then gives the console its own cookie (sent only to /admin/*), so
 *  the console and the workspace in one browser never share, replace or end each other's session. */
export function requestAuth(envId, token) {
  if (usesCookie(envId)) return { credentials: 'include', headers: { 'X-Citely-Client': 'admin' } };
  return { credentials: 'omit', headers: {
    'X-Session-Transport': 'bearer',
    ...(token ? { Authorization: 'Bearer ' + token } : {}),
  } };
}

/** A production admin build must never silently fall back to whichever API
 * happened to be compiled into the page. */
export function requireProductionAdminEnv(envs, adminSite) {
  if (adminSite && !envs.some(env => env?.id === 'prod' && /^https:\/\//.test(env.api || ''))) {
    throw new Error('NEXT_PUBLIC_ADMIN_ENVS must include the production API for an admin build.');
  }
  return envs;
}
