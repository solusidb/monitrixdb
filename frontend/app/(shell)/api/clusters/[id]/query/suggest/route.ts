import { NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export const dynamic = 'force-dynamic';

export async function GET(
  request: Request,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  try {
    const resolvedParams = params instanceof Promise ? await params : params;
    const clusterId = resolvedParams.id;
    if (!clusterId) {
      return NextResponse.json({ detail: 'Cluster ID is required' }, { status: 400 });
    }
    const incoming = new URL(request.url);
    const database = incoming.searchParams.get('database') || 'postgres';
    const headers: Record<string, string> = { Accept: 'application/json' };
    const authorization = request.headers.get('Authorization');
    const cookie = request.headers.get('cookie');
    if (authorization) headers.Authorization = authorization;
    if (cookie) headers.cookie = cookie;
    const response = await fetch(
      `${API}/clusters/${clusterId}/query/suggest?database=${encodeURIComponent(database)}`,
      { method: 'GET', headers, cache: 'no-store' }
    );
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = typeof data?.detail === 'string' ? data.detail : 'Suggestions failed';
      return NextResponse.json({ detail }, { status: response.status });
    }
    return NextResponse.json(data);
  } catch (error: any) {
    return NextResponse.json({ detail: error?.message || 'Network error' }, { status: 500 });
  }
}
