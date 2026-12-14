'use client';

import { useEffect } from 'react';

/**
 * Attach Bearer token from localStorage to all same-origin /api/* fetches
 * so Next.js route handlers can forward it to the control-plane.
 */
export function AuthFetchPatch() {
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const original = window.fetch.bind(window);
    window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
      try {
        const url =
          typeof input === 'string'
            ? input
            : input instanceof URL
              ? input.toString()
              : input.url;
        const isApi =
          url.startsWith('/api/') ||
          url.startsWith(`${window.location.origin}/api/`);
        const isLogin = url.includes('/api/auth/login');
        if (isApi && !isLogin) {
          const token = localStorage.getItem('token');
          if (token) {
            const headers = new Headers(init?.headers || (typeof input !== 'string' && !(input instanceof URL) ? input.headers : undefined));
            if (!headers.has('Authorization')) {
              headers.set('Authorization', `Bearer ${token}`);
            }
            return original(input, { ...init, headers });
          }
        }
      } catch {
        // fall through to original fetch
      }
      return original(input, init);
    };
    return () => {
      window.fetch = original;
    };
  }, []);

  return null;
}
