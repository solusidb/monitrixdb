import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const min_samples = searchParams.get('min_samples') || '10';
    const sigma_threshold = searchParams.get('sigma_threshold') || '2.0';
    const limit = searchParams.get('limit') || '50';
    
    let url = `${API}/clusters/${params.id}/metrics/postgresql/query-outliers?min_samples=${min_samples}&sigma_threshold=${sigma_threshold}&limit=${limit}`;
    
    const res = await fetch(url, {
      method: 'GET',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        'Content-Type': 'application/json',
      },
    });

    if (!res.ok) {
      const errorData = await res.json().catch(() => ({}));
      const errorMessage = errorData.detail || errorData.error || `HTTP ${res.status}: ${res.statusText}`;
      return NextResponse.json(
        { error: errorMessage, detail: errorData.detail || errorData.error },
        { status: res.status }
      );
    }

    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (error: any) {
    const errorMessage = error?.message || error?.toString() || 'Failed to fetch query outliers';
    return NextResponse.json(
      { error: errorMessage },
      { status: 500 }
    );
  }
}
