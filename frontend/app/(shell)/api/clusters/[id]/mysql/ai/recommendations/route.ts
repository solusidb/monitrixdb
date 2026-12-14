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

    const incomingUrl = new URL(request.url);
    const forwarded = new URLSearchParams();
    for (const key of ['topic', 'force_refresh']) {
      const value = incomingUrl.searchParams.get(key);
      if (value !== null) forwarded.set(key, value);
    }
    const query = forwarded.toString();
    const targetUrl = `${API}/clusters/${clusterId}/mysql/ai/recommendations${query ? `?${query}` : ''}`;

    const headers: Record<string, string> = { Accept: 'application/json' };
    const authorization = request.headers.get('Authorization');
    const cookie = request.headers.get('cookie');
    const orgId = request.headers.get('X-Organization-Id');
    if (authorization) headers.Authorization = authorization;
    if (cookie) headers.cookie = cookie;
    if (orgId) headers['X-Organization-Id'] = orgId;

    const response = await fetch(targetUrl, {
      method: 'GET',
      headers,
      cache: 'no-store',
    });

    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail =
        (typeof data?.detail === 'string' && data.detail) ||
        data?.error?.message ||
        data?.error ||
        `Failed to fetch MySQL AI recommendations (${response.status})`;
      return NextResponse.json({ detail }, { status: response.status });
    }

    return NextResponse.json(data, { status: response.status });
  } catch (error: any) {
    return NextResponse.json(
      { detail: error?.message || 'Failed to fetch MySQL AI recommendations' },
      { status: 500 }
    );
  }
}
