import { NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: Request,
  {
    params,
  }: {
    params:
      | Promise<{ id: string; serviceId: string }>
      | { id: string; serviceId: string };
  }
) {
  try {
    const resolvedParams = params instanceof Promise ? await params : params;
    const clusterId = resolvedParams.id;
    const serviceId = decodeURIComponent(resolvedParams.serviceId);

    const { searchParams } = new URL(request.url);
    const metricType = searchParams.get('metric_type') || 'ops_per_sec';
    const hours = searchParams.get('hours') || '6';
    const step = searchParams.get('step') || '1m';

    if (!clusterId || !serviceId) {
      return NextResponse.json(
        { error: { message: 'Cluster ID and service ID are required' } },
        { status: 400 }
      );
    }

    const res = await fetch(
      `${API}/clusters/monitoring/services/${encodeURIComponent(
        serviceId
      )}/timeseries?metric_type=${encodeURIComponent(metricType)}&hours=${encodeURIComponent(
        hours
      )}&step=${encodeURIComponent(step)}`,
      {
        method: 'GET',
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}), 'Content-Type': 'application/json' },
        cache: 'no-store',
        next: { revalidate: 0 },
      }
    );

    if (!res.ok) {
      const errorData = await res
        .json()
        .catch(() => ({ detail: res.statusText }));
      return NextResponse.json(
        {
          error: {
            message:
              errorData.detail ||
              errorData.error?.message ||
              `Failed to fetch service time series: ${res.status}`,
          },
        },
        { status: res.status }
      );
    }

    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (error: any) {
    return NextResponse.json(
      {
        error: {
          message:
            error?.message || 'Network error: Failed to fetch service time series',
        },
      },
      { status: 500 }
    );
  }
}
