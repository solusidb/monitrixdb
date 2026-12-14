import { NextResponse } from 'next/server';

const API =
  process.env.BACKEND_URL ||
  process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export const dynamic = 'force-dynamic';

export async function GET(
  request: Request,
  { params }: { params: { id: string } }
) {
  try {
    const response = await fetch(
      `${API}/clusters/${params.id}/metrics/postgresql/qan-status`,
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
      const errorBody = await response.json().catch(() => ({}));
      return NextResponse.json(
        { error: { message: errorBody?.detail || 'Failed to fetch QAN status' } },
        { status: response.status }
      );
    }
    return NextResponse.json(await response.json());
  } catch (error: any) {
    return NextResponse.json(
      { error: { message: error?.message || 'Failed to fetch QAN status' } },
      { status: 500 }
    );
  }
}
