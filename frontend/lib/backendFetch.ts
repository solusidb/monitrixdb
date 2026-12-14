/**
 * Shared helpers for Next.js API routes that proxy to the control-plane.
 */
const API =
  process.env.BACKEND_URL ||
  process.env.NEXT_PUBLIC_CONTROL_PLANE_URL ||
  'http://localhost:8000';

export function backendBaseUrl(): string {
  return API.replace(/\/$/, '');
}

/** Forward Authorization (and Content-Type) from the incoming Next request. */
export function backendHeaders(
  request?: Request | null,
  extra?: HeadersInit
): Record<string, string> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  };
  if (extra) {
    const e = new Headers(extra);
    e.forEach((value, key) => {
      headers[key] = value;
    });
  }
  const auth = request?.headers.get('Authorization') || request?.headers.get('authorization');
  if (auth) {
    headers['Authorization'] = auth;
  }
  const org =
    request?.headers.get('X-Organization-Id') || request?.headers.get('x-organization-id');
  if (org) {
    headers['X-Organization-Id'] = org;
  }
  return headers;
}

export async function backendFetch(
  request: Request | null | undefined,
  path: string,
  init: RequestInit = {}
): Promise<Response> {
  const url = path.startsWith('http') ? path : `${backendBaseUrl()}${path.startsWith('/') ? '' : '/'}${path}`;
  const headers = backendHeaders(request, init.headers as HeadersInit);
  return fetch(url, {
    ...init,
    headers,
    cache: init.cache ?? 'no-store',
  });
}
