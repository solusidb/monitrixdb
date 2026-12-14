import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function POST(
  request: NextRequest,
  { params }: { params: { id: string; database: string; index: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const concurrent = searchParams.get('concurrent') === 'true';

    const queryParams = new URLSearchParams();
    if (concurrent) queryParams.set('concurrent', 'true');

    const url = `${API}/clusters/${params.id}/databases/${params.database}/indexes/${params.index}/reindex${queryParams.toString() ? `?${queryParams.toString()}` : ''}`;

    const response = await fetch(url, {
      method: 'POST',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        Accept: 'application/json',
      },
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: 'Failed to reindex' }));
      return NextResponse.json(
        { error: errorData.detail || errorData.error || 'Failed to reindex' },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error: any) {
    console.error('Error reindexing:', error);
    return NextResponse.json(
      { error: error?.message || 'Internal Server Error' },
      { status: 500 }
    );
  }
}


















