import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function DELETE(
  request: NextRequest,
  { params }: { params: { id: string; database: string; index: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const concurrent = searchParams.get('concurrent') === 'true';
    const ifExists = searchParams.get('if_exists') === 'true';

    const queryParams = new URLSearchParams();
    if (concurrent) queryParams.set('concurrent', 'true');
    if (ifExists) queryParams.set('if_exists', 'true');

    const url = `${API}/clusters/${params.id}/databases/${params.database}/indexes/${params.index}${queryParams.toString() ? `?${queryParams.toString()}` : ''}`;

    const response = await fetch(url, {
      method: 'DELETE',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        Accept: 'application/json',
      },
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: 'Failed to delete index' }));
      return NextResponse.json(
        { error: errorData.detail || errorData.error || 'Failed to delete index' },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error: any) {
    console.error('Error deleting index:', error);
    return NextResponse.json(
      { error: error?.message || 'Internal Server Error' },
      { status: 500 }
    );
  }
}


















