import { NextRequest, NextResponse } from 'next/server';

// Prefer BACKEND_URL on server so same-host can use localhost; fallback to public URL
const API =
  process.env.BACKEND_URL ||
  process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(request: NextRequest) {
  try {
    const upstream = new URL('/auth/google/available', API);
    const response = await fetch(upstream, {
      method: 'GET',
      headers: {
        Accept: 'application/json',
        Authorization: request.headers.get('Authorization') || '',
      },
      credentials: 'include',
      cache: 'no-store',
    });

    const contentType = response.headers.get('content-type') || '';
    if (contentType.includes('application/json')) {
      const payload = await response.json();
      return NextResponse.json(payload, { status: response.status });
    }

    const text = await response.text();
    return NextResponse.json(
      {
        detail: text || 'Upstream endpoint returned non-JSON response.',
        status: response.status,
      },
      { status: response.status },
    );
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : 'Failed to check Google OAuth availability.';
    const isConnectionError =
      message.includes('fetch failed') ||
      message.includes('ECONNREFUSED') ||
      message.includes('ECONNRESET') ||
      message.includes('network');
    return NextResponse.json(
      {
        available: false,
        configured: false,
        detail: isConnectionError
          ? `Cannot reach backend at ${API}. Ensure control-plane is running (e.g. uvicorn app.main:app --host 0.0.0.0 --port 8000). (${message})`
          : message,
      },
      { status: isConnectionError ? 503 : 500 },
    );
  }
}













