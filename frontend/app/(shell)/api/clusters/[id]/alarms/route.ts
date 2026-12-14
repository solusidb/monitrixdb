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
      return NextResponse.json(
        { error: { message: 'Cluster ID is required' } },
        { status: 400 }
      );
    }

    const incomingUrl = new URL(request.url);
    const forwardedParams = new URLSearchParams();
    const includeSilencedParam = incomingUrl.searchParams.get('include_silenced');

    if (includeSilencedParam !== null) {
      forwardedParams.set('include_silenced', includeSilencedParam);
    }

    const queryString = forwardedParams.toString();
    const targetUrl = `${API}/clusters/${clusterId}/alarms${queryString ? `?${queryString}` : ''}`;

    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    const authorization = request.headers.get('Authorization');
    const cookie = request.headers.get('cookie');
    if (authorization) headers.Authorization = authorization;
    if (cookie) headers.cookie = cookie;

    const response = await fetch(targetUrl, {
      method: 'GET',
      headers,
      cache: 'no-store',
    });

    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
      const message =
        data?.error?.message ||
        data?.detail ||
        `Failed to fetch cluster alarms (${response.status})`;
      return NextResponse.json({ error: { message } }, { status: response.status });
    }

    return NextResponse.json(data, { status: response.status });
  } catch (error: any) {
    console.error('Error in GET /api/clusters/[id]/alarms:', error);
    return NextResponse.json(
      { error: { message: error?.message || 'Network error: failed to fetch cluster alarms' } },
      { status: 500 }
    );
  }
}
















