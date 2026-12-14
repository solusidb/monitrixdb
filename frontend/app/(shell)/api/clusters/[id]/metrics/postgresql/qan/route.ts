import { NextResponse } from 'next/server';

const API =
  process.env.BACKEND_URL ||
  process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export const dynamic = 'force-dynamic';

function authHeaders(request: Request): Record<string, string> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  const authorization = request.headers.get('Authorization');
  const cookie = request.headers.get('cookie');
  if (authorization) headers.Authorization = authorization;
  if (cookie) headers.cookie = cookie;
  return headers;
}

export async function GET(
  request: Request,
  { params }: { params: { id: string } }
) {
  try {
    const url = new URL(request.url);
    const qs = url.searchParams.toString();
    const response = await fetch(
      `${API}/clusters/${params.id}/metrics/postgresql/qan${qs ? `?${qs}` : ''}`,
      {
        method: 'GET',
        headers: authHeaders(request),
        cache: 'no-store',
      }
    );

    if (!response.ok) {
      let errorMessage = `Failed to fetch QAN digests (${response.status})`;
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
    const isConnectionError =
      error?.code === 'ECONNREFUSED' ||
      error?.message?.includes('fetch failed') ||
      error?.message?.includes('ECONNREFUSED');
    return NextResponse.json(
      {
        error: {
          message: isConnectionError
            ? `Backend server is not reachable at ${API}`
            : error?.message || 'Failed to fetch QAN digests',
        },
      },
      { status: isConnectionError ? 503 : 500 }
    );
  }
}
