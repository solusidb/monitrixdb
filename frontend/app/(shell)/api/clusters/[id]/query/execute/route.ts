import { NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export const dynamic = 'force-dynamic';

export async function POST(
  request: Request,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  try {
    const resolvedParams = params instanceof Promise ? await params : params;
    const clusterId = resolvedParams.id;
    if (!clusterId) {
      return NextResponse.json({ error: { message: 'Cluster ID is required' } }, { status: 400 });
    }
    const body = await request.json();
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    const authorization = request.headers.get('Authorization');
    const cookie = request.headers.get('cookie');
    if (authorization) headers.Authorization = authorization;
    if (cookie) headers.cookie = cookie;
    const res = await fetch(`${API}/clusters/${clusterId}/query/execute`, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        database: body.database ?? 'postgres',
        sql: body.sql,
        timeout_seconds: body.timeout_seconds ?? 30,
        max_rows: body.max_rows ?? 10000,
      }),
      cache: 'no-store',
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      return NextResponse.json(
        { error: { message: data.detail || data.error?.message || `Query failed: ${res.status}` } },
        { status: res.status }
      );
    }
    return NextResponse.json(data, { status: res.status });
  } catch (error: any) {
    return NextResponse.json(
      { error: { message: error?.message || 'Network error' } },
      { status: 500 }
    );
  }
}
