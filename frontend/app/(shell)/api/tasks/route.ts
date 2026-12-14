import { NextResponse } from 'next/server';
const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(request: Request) {
  try {
    const reqUrl = new URL(request.url);
    const upstream = new URL('/tasks', API);

    reqUrl.searchParams.forEach((value, key) => {
      upstream.searchParams.append(key, value);
    });

    const response = await fetch(upstream, {
      method: 'GET',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        Accept: 'application/json',
      },
      credentials: 'include',
      cache: 'no-store',
    });

    const contentType = response.headers.get('content-type') || '';
    if (contentType.includes('application/json')) {
      const payload = await response.json();
      return NextResponse.json(payload, {
        status: response.status,
      });
    }

    const text = await response.text();
    return NextResponse.json(
      {
        detail: text || 'Upstream /tasks endpoint returned non-JSON response.',
        status: response.status,
      },
      {
        status: response.status,
      },
    );
  } catch (error: any) {
    const message = error?.message || 'Failed to proxy /tasks request.';
    return NextResponse.json(
      {
        detail: message,
      },
      {
        status: 500,
      },
    );
  }
}
