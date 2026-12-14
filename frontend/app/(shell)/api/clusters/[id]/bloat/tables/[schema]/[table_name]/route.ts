import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string; schema: string; table_name: string } }
) {
  try {
    const searchParams = request.nextUrl.searchParams;
    const database = searchParams.get('database');

    const url = new URL(`${API}/clusters/${params.id}/bloat/tables/${encodeURIComponent(params.schema)}/${encodeURIComponent(params.table_name)}`);
    if (database) url.searchParams.set('database', database);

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
    const errorMessage = error?.message || error?.toString() || 'Failed to fetch table bloat detail';
    return NextResponse.json({ error: errorMessage }, { status: 500 });
  }
}



