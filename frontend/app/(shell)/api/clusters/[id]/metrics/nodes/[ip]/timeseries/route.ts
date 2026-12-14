import { NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: Request,
  { params }: { params: Promise<{ id: string; ip: string }> | { id: string; ip: string } }
) {
  try {
    const resolvedParams = params instanceof Promise ? await params : params;
    const clusterId = resolvedParams.id;
    const nodeIp = decodeURIComponent(resolvedParams.ip);
    
    const { searchParams } = new URL(request.url);
    const metricType = searchParams.get('metric_type') || 'cpu';
    const hours = searchParams.get('hours') || '1';
    const step = searchParams.get('step') || '1m';
    
    if (!clusterId || !nodeIp) {
      return NextResponse.json(
        { error: { message: 'Cluster ID and Node IP are required' } },
        { status: 400 }
      );
    }
    
    const res = await fetch(
      `${API}/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(nodeIp)}/timeseries?metric_type=${metricType}&hours=${hours}&step=${step}`,
      {
        method: 'GET',
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
          'Content-Type': 'application/json',
        },
        cache: 'no-store',
        next: { revalidate: 0 },
      }
    );
    
    if (!res.ok) {
      const errorData = await res.json().catch(() => ({ detail: res.statusText }));
      return NextResponse.json(
        { error: { message: errorData.detail || errorData.error?.message || `Failed to fetch time series: ${res.status}` } },
        { status: res.status }
      );
    }
    
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (error: any) {
    console.error('Error in GET /api/clusters/[id]/metrics/nodes/[ip]/timeseries:', error);
    return NextResponse.json(
      { error: { message: error.message || 'Network error: Failed to fetch time series' } },
      { status: 500 }
    );
  }
}


























