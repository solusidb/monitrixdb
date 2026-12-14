import { NextResponse } from 'next/server';

const API =
  process.env.BACKEND_URL ||
  process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export const dynamic = 'force-dynamic';

export async function GET(
  request: Request,
  { params }: { params: { id: string; queryid: string } }
) {
  try {
    const url = new URL(request.url);
    const qs = url.searchParams.toString();
    const response = await fetch(
      `${API}/clusters/${params.id}/metrics/postgresql/qan/${encodeURIComponent(params.queryid)}${qs ? `?${qs}` : ''}`,
      {
        method: 'GET',
        headers: {
          ...(request.headers.get('Authorization')
            ? { Authorization: request.headers.get('Authorization')! }
            : {}),
          ...(request.headers.get('cookie') ? { cookie: request.headers.get('cookie')! } : {}),
          'Content-Type': 'application/json',
        },
        cache: 'no-store',
      }
    );

    if (!response.ok) {
      let errorMessage = `Failed to fetch QAN timeseries (${response.status})`;
      try {
        const errorBody = await response.json();
        errorMessage =
          errorBody?.detail ||
          errorBody?.error?.message ||
          errorBody?.error ||
          errorMessage;
      } catch {
        // ignore
      }
      return NextResponse.json({ error: { message: errorMessage } }, { status: response.status });
    }

    const data = await response.json();
    return NextResponse.json(data, { status: response.status });
  } catch (error: any) {
    return NextResponse.json(
      { error: { message: error?.message || 'Failed to fetch QAN timeseries' } },
      { status: 500 }
    );
  }
}
