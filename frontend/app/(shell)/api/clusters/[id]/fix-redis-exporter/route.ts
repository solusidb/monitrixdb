import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function POST(
  request: NextRequest,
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
    
    const res = await fetch(`${API}/clusters/${clusterId}/fix-redis-exporter`, {
      method: 'POST',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        'Content-Type': 'application/json',
      },
      cache: 'no-store',
      next: { revalidate: 0 },
    });
    
    if (!res.ok) {
      const errorData = await res.json().catch(() => ({ detail: res.statusText }));
      return NextResponse.json(
        { error: { message: errorData.detail || errorData.error?.message || `Failed to fix redis_exporter: ${res.status}` } },
        { status: res.status }
      );
    }
    
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (error: any) {
    console.error('Error in POST /api/clusters/[id]/fix-redis-exporter:', error);
    return NextResponse.json(
      { error: { message: error.message || 'Network error: Failed to fix redis_exporter' } },
      { status: 500 }
    );
  }
}
