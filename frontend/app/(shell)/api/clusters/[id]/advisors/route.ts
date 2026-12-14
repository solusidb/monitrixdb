import { NextResponse } from 'next/server';

const API =
  process.env.BACKEND_URL ||
  process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export const dynamic = 'force-dynamic';

function authHeaders(request: Request): Record<string, string> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  const authorization = request.headers.get('Authorization');
  const cookie = request.headers.get('cookie');
  if (authorization) headers.Authorization = authorization;
  if (cookie) headers.cookie = cookie;
  return headers;
}

export async function GET(
  request: Request,
  { params }: { params: { id: string } }
) {
  try {
    const response = await fetch(`${API}/clusters/${params.id}/advisors`, {
      method: 'GET',
      headers: authHeaders(request),
      cache: 'no-store',
    });

    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const errorMessage =
        data?.detail || data?.error?.message || data?.error || `HTTP ${response.status}`;
      return NextResponse.json(
        { error: errorMessage, detail: errorMessage },
        { status: response.status }
      );
    }

    return NextResponse.json(data);
  } catch (error: any) {
    return NextResponse.json(
      { error: error?.message || 'Failed to fetch advisors', detail: error?.message },
      { status: 500 }
    );
  }
}
