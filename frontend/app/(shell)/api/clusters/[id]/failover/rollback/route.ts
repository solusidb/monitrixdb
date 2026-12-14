import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function POST(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const { id } = params;
    const reqUrl = new URL(request.url);
    const upstream = new URL(`/clusters/${id}/failover/rollback`, API);

    // Copy query parameters
    reqUrl.searchParams.forEach((value, key) => {
      upstream.searchParams.append(key, value);
    });

    const body = await request.json().catch(() => ({}));
    
    const response = await fetch(upstream, {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        Authorization: request.headers.get('Authorization') || '',
      },
      body: Object.keys(body).length > 0 ? JSON.stringify(body) : undefined,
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
        detail: text || 'Upstream endpoint returned non-JSON response.',
        status: response.status,
      },
      {
        status: response.status,
      },
    );
  } catch (error: any) {
    const message = error?.message || 'Failed to rollback failover.';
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