import { NextResponse } from 'next/server';

// Prefer BACKEND_URL for server-side proxy (same host → localhost).
// NEXT_PUBLIC_* is for the browser and may be a LAN IP that is unreachable from Next.
const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';
const LOGIN_TIMEOUT_MS = 15000;

function isConnectionError(e: unknown): boolean {
  const msg = String((e as Error)?.message ?? '');
  const code = (e as { code?: string })?.code;
  return (
    msg.includes('ECONNRESET') ||
    msg.includes('ECONNREFUSED') ||
    msg.includes('fetch failed') ||
    code === 'ECONNRESET' ||
    code === 'ECONNREFUSED'
  );
}

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), LOGIN_TIMEOUT_MS);

    const r = await fetch(`${API}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      cache: 'no-store',
      signal: controller.signal,
    });
    clearTimeout(timeoutId);

    const contentType = r.headers.get('content-type') || '';

    if (contentType.includes('application/json')) {
      const data = await r.json();
      return NextResponse.json(data, { status: r.status });
    }

    const text = await r.text();
    return NextResponse.json(
      { detail: text || 'Authentication failed', error: 'Non-JSON response from server' },
      { status: r.status || 500 }
    );
  } catch (error: unknown) {
    console.error('Login API error:', error);
    const err = error as Error & { code?: string; cause?: Error };
    const message = err?.message ?? 'Failed to connect to authentication server';
    const detail = isConnectionError(error)
      ? `Cannot reach backend at ${API}. Check that the control-plane is running and NEXT_PUBLIC_CONTROL_PLANE_URL (or BACKEND_URL) is correct. If using an IP address, start backend with: uvicorn app.main:app --host 0.0.0.0 --port 8000. See docs/FRONTEND_BACKEND_CONNECTION.md. (${message})`
      : message;
    return NextResponse.json(
      { detail, error: isConnectionError(error) ? 'connection_failed' : undefined },
      { status: 500 }
    );
  }
}































