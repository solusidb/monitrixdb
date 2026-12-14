import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } },
) {
  try {
    const { searchParams } = new URL(request.url);
    const database = searchParams.get('database') || 'postgres';
    const maxIndexes = searchParams.get('max_indexes') || '200';

    const url = `${API}/clusters/${params.id}/indexes/ai/advisor?database=${encodeURIComponent(
      database,
    )}&max_indexes=${maxIndexes}`;

    const res = await fetch(url, {
      method: 'GET',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        'Content-Type': 'application/json',
      },
    });

    if (!res.ok) {
      const errorData = await res.json().catch(() => ({}));
      const errorMessage =
        errorData.detail || errorData.error || `HTTP ${res.status}: ${res.statusText}`;
      return NextResponse.json(
        { error: errorMessage, detail: errorData.detail || errorData.error },
        { status: res.status },
      );
    }

    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (error: any) {
    const errorMessage =
      error?.message || error?.toString() || 'Failed to generate index advisor report';
    return NextResponse.json({ error: errorMessage }, { status: 500 });
  }
}
















