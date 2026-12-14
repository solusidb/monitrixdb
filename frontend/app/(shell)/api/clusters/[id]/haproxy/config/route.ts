import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

async function proxy(request: NextRequest, id: string, method: string, body?: unknown) {
  const upstream = new URL(`/clusters/${id}/haproxy/config`, API);
  const response = await fetch(upstream, {
    method,
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/json',
      Authorization: request.headers.get('Authorization') || '',
    },
    credentials: 'include',
    cache: 'no-store',
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const contentType = response.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    return NextResponse.json(await response.json(), { status: response.status });
  }
  const text = await response.text();
  return NextResponse.json({ detail: text || 'Upstream non-JSON response', status: response.status }, { status: response.status });
}

export async function GET(request: NextRequest, { params }: { params: { id: string } }) {
  try {
    return await proxy(request, params.id, 'GET');
  } catch (error: any) {
    return NextResponse.json({ detail: error?.message || 'Failed to get HAProxy config' }, { status: 500 });
  }
}

export async function PUT(request: NextRequest, { params }: { params: { id: string } }) {
  try {
    const body = await request.json();
    return await proxy(request, params.id, 'PUT', body);
  } catch (error: any) {
    return NextResponse.json({ detail: error?.message || 'Failed to update HAProxy config' }, { status: 500 });
  }
}
