import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(request: NextRequest, { params }: { params: { id: string } }) {
  try {
    const upstream = new URL(`/clusters/${params.id}/haproxy/config/suggestions`, API);
    const response = await fetch(upstream, {
      method: 'GET',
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
    return NextResponse.json({ detail: error?.message || 'Failed to load HAProxy suggestions' }, { status: 500 });
  }
}
