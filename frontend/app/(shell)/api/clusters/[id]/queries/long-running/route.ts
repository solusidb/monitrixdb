import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const searchParams = request.nextUrl.searchParams;
    const minDuration = searchParams.get('min_duration') || '60';
    const limit = searchParams.get('limit') || '50';
    const database = searchParams.get('database');

    const url = new URL(`${API}/clusters/${params.id}/queries/long-running`);
    url.searchParams.set('min_duration', minDuration);
    url.searchParams.set('limit', limit);
    if (database) {
      url.searchParams.set('database', database);
    }

    const res = await fetch(url.toString(), {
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
    const errorMessage = error?.message || error?.toString() || 'Failed to fetch long running queries';
    return NextResponse.json({ error: errorMessage }, { status: 500 });
  }
}



