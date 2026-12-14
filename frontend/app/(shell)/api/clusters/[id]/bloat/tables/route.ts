import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const searchParams = request.nextUrl.searchParams;
    const database = searchParams.get('database');
    const schema = searchParams.get('schema');
    const minDeadRatio = searchParams.get('min_dead_ratio') || '5.0';
    const limit = searchParams.get('limit') || '50';

    const url = new URL(`${API}/clusters/${params.id}/bloat/tables`);
    if (database) url.searchParams.set('database', database);
    if (schema) url.searchParams.set('schema', schema);
    url.searchParams.set('min_dead_ratio', minDeadRatio);
    url.searchParams.set('limit', limit);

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
    const errorMessage = error?.message || error?.toString() || 'Failed to fetch table bloat';
    return NextResponse.json({ error: errorMessage }, { status: 500 });
  }
}



