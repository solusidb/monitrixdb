import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string; key: string } }
) {
  try {
    const { id, key } = params;
    const upstream = new URL(`/clusters/${id}/redis/keys/${encodeURIComponent(key)}`, API);

    const response = await fetch(upstream, {
      method: 'GET',
      headers: {
        Accept: 'application/json',
        Authorization: request.headers.get('Authorization') || '',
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
        detail: text || 'Upstream endpoint returned non-JSON response.',
        status: response.status,
      },
      {
        status: response.status,
      },
    );
  } catch (error: any) {
    const message = error?.message || 'Failed to fetch Redis key.';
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

export async function POST(
  request: NextRequest,
  { params }: { params: { id: string; key: string } }
) {
  try {
    const { id, key } = params;
    const body = await request.json();
    const upstream = new URL(`/clusters/${id}/redis/keys/${encodeURIComponent(key)}`, API);

    const response = await fetch(upstream, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        Authorization: request.headers.get('Authorization') || '',
      },
      credentials: 'include',
      cache: 'no-store',
      body: JSON.stringify(body),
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
    const message = error?.message || 'Failed to set Redis key.';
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

export async function DELETE(
  request: NextRequest,
  { params }: { params: { id: string; key: string } }
) {
  try {
    const { id, key } = params;
    const upstream = new URL(`/clusters/${id}/redis/keys/${encodeURIComponent(key)}`, API);

    const response = await fetch(upstream, {
      method: 'DELETE',
      headers: {
        Accept: 'application/json',
        Authorization: request.headers.get('Authorization') || '',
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
        detail: text || 'Upstream endpoint returned non-JSON response.',
        status: response.status,
      },
      {
        status: response.status,
      },
    );
  } catch (error: any) {
    const message = error?.message || 'Failed to delete Redis key.';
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

