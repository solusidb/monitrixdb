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

export async function POST(
  request: Request,
  { params }: { params: { id: string } }
) {
  try {
    const body = await request.json().catch(() => ({}));
    const response = await fetch(
      `${API}/clusters/${params.id}/pg-stat-statements/ensure`,
      {
        method: 'POST',
        headers: authHeaders(request),
        body: JSON.stringify(body),
        cache: 'no-store',
      }
    );
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      return NextResponse.json(
        { detail: data?.detail || data?.error || 'Failed to ensure pg_stat_statements' },
        { status: response.status }
      );
    }
    return NextResponse.json(data);
  } catch (error: any) {
    return NextResponse.json(
      { detail: error?.message || 'Failed to ensure pg_stat_statements' },
      { status: 500 }
    );
  }
}
