import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function POST(request: NextRequest, { params }: { params: { id: string } }) {
  try {
    const upstream = new URL(`/clusters/${params.id}/haproxy/reload`, API);
    const response = await fetch(upstream, {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        Authorization: request.headers.get('Authorization') || '',
      },
      credentials: 'include',
      cache: 'no-store',
    });
    const payload = await response.json().catch(() => ({ detail: 'Invalid upstream response' }));
    return NextResponse.json(payload, { status: response.status });
  } catch (error: any) {
    return NextResponse.json({ detail: error?.message || 'Failed to reload HAProxy' }, { status: 500 });
  }
}
