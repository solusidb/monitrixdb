import { NextResponse } from 'next/server';

const API =
  process.env.BACKEND_URL ||
  process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export const dynamic = 'force-dynamic';

export async function POST(
  request: Request,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  try {
    const resolvedParams = params instanceof Promise ? await params : params;
    const clusterId = resolvedParams.id;

    if (!clusterId) {
      return NextResponse.json({ detail: 'Cluster ID is required' }, { status: 400 });
    }

    let body: unknown;
    try {
      body = await request.json();
    } catch {
      return NextResponse.json({ detail: 'Invalid JSON body' }, { status: 400 });
    }

    const headers: Record<string, string> = {
      Accept: 'application/json',
      'Content-Type': 'application/json',
    };
    const authorization = request.headers.get('Authorization');
    const cookie = request.headers.get('cookie');
    const orgId = request.headers.get('X-Organization-Id');
    if (authorization) headers.Authorization = authorization;
    if (cookie) headers.cookie = cookie;
    if (orgId) headers['X-Organization-Id'] = orgId;

    const targetUrl = `${API}/clusters/${clusterId}/metrics/ai/analyze`;
    const response = await fetch(targetUrl, {
      method: 'POST',
      headers,
      body: JSON.stringify(body),
      cache: 'no-store',
    });

    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail =
        (typeof data?.detail === 'string' && data.detail) ||
        (Array.isArray(data?.detail) && JSON.stringify(data.detail)) ||
        data?.error?.message ||
        data?.error ||
        `Failed to analyze metric (${response.status})`;
      return NextResponse.json({ detail }, { status: response.status });
    }

    return NextResponse.json(data, { status: response.status });
  } catch (error: any) {
    return NextResponse.json(
      {
        detail:
          error?.message ||
          'Failed to reach control plane for metric AI analysis. Check BACKEND_URL.',
      },
      { status: 502 }
    );
  }
}
