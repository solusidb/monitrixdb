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
    const qs = new URL(request.url).searchParams.toString();
    const response = await fetch(
      `${API}/clusters/${params.id}/queries/ai/workload/classification${qs ? `?${qs}` : ''}`,
      {
        method: 'GET',
        headers: authHeaders(request),
        cache: 'no-store',
      }
    );
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      return NextResponse.json(
        { detail: data?.detail || data?.error || 'Failed to classify workload' },
        { status: response.status }
      );
    }
    return NextResponse.json(data);
  } catch (error: any) {
    return NextResponse.json(
      { detail: error?.message || 'Failed to classify workload' },
      { status: 500 }
    );
  }
}
