import { NextResponse } from 'next/server';

const API =
  process.env.BACKEND_URL ||
  process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export const dynamic = 'force-dynamic';

export async function POST(
  request: Request,
  { params }: { params: { id: string } }
) {
  try {
    const url = new URL(request.url);
    const asyncRun = url.searchParams.get('async_run') ?? 'false';
    const response = await fetch(
      `${API}/clusters/${params.id}/metrics/postgresql/qan/sample?async_run=${encodeURIComponent(asyncRun)}`,
      {
        method: 'POST',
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
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      return NextResponse.json(
        { error: { message: data?.detail || 'Failed to trigger QAN sample' } },
        { status: response.status }
      );
    }
    return NextResponse.json(data);
  } catch (error: any) {
    return NextResponse.json(
      { error: { message: error?.message || 'Failed to trigger QAN sample' } },
      { status: 500 }
    );
  }
}
