// How the admin console sends its session to each environment's API. Prod and dev hold the session in the
// API's HttpOnly cookie: the console (admin.citelyapp.tech) is same-site with their API hosts, so the cookie
// travels with a credentialed request, and no script ever holds a token for them. Any other environment
// (hack, whose API is on another domain, and this site's own API in tests) keeps the Bearer token for this tab.

export const COOKIE_ENVS = new Set(['prod', 'dev']);

export const usesCookie = (envId) => COOKIE_ENVS.has(envId);

/** The fetch options for one call. A cookie environment never gets a token, even one stored by an earlier version. */
export function requestAuth(envId, token) {
  if (usesCookie(envId)) return { credentials: 'include', headers: {} };
  return { credentials: 'omit', headers: token ? { Authorization: 'Bearer ' + token } : {} };
}
