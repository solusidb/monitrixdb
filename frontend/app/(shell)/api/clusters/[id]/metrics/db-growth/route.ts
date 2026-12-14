import { NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: Request,
  { params }: { params: Promise<{ id: string }> | { id: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const resolvedParams = params instanceof Promise ? await params : params;
    const clusterId = resolvedParams.id;

    if (!clusterId) {
      return NextResponse.json(
        { error: { message: 'Cluster ID is required' } },
        { status: 400 }
      );
    }

    const hours = searchParams.get('hours') ?? '24';
    const databaseRegex = searchParams.get('databaseRegex') ?? '.*';
    const range = searchParams.get('range');

    const query = new URLSearchParams();
    if (range) {
      query.set('range', range);
    } else if (hours) {
      query.set('hours', hours);
    }
    query.set('databaseRegex', databaseRegex);

    const res = await fetch(`${API}/clusters/${clusterId}/metrics/db-growth?${query.toString()}`, {
      method: 'GET',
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
        { error: { message: errorData.detail || errorData.error?.message || `Failed to fetch DB growth metrics: ${res.status}` } },
        { status: res.status }
      );
    }

    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (error: any) {
    console.error('Error in GET /api/clusters/[id]/metrics/db-growth:', error);
    return NextResponse.json(
      { error: { message: error.message || 'Network error: Failed to fetch DB growth metrics' } },
      { status: 500 }
    );
  }
}

