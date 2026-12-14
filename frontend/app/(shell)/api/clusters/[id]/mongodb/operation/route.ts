import { NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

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

    const res = await fetch(`${API}/clusters/${clusterId}/mongodb/operation/context`, {
      method: 'GET',
      cache: 'no-store',
      next: { revalidate: 0 },
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      return NextResponse.json(
        { error: { message: data.detail || data.error?.message || `Operation context failed: ${res.status}` } },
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

export async function POST(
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

    const body = await request.json();
    const res = await fetch(`${API}/clusters/${clusterId}/mongodb/operation`, {
      method: 'POST',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}), 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      cache: 'no-store',
      next: { revalidate: 0 },
    });

    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      return NextResponse.json(
        { error: { message: data.detail || data.error?.message || `Operation failed: ${res.status}` } },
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
