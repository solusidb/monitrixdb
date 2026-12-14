import { NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function POST(
  _request: Request,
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
    const res = await fetch(`${API}/clusters/${clusterId}/mongodb/operation/test-auth`, {
      method: 'POST',
      cache: 'no-store',
      next: { revalidate: 0 },
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      return NextResponse.json(
        { error: { message: data.detail || data.error?.message || `Auth test failed: ${res.status}` } },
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
