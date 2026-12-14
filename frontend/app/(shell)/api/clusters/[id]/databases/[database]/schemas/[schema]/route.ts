import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function PATCH(
  request: NextRequest,
  { params }: { params: { id: string; database: string; schema: string } }
) {
  try {
    const body = await request.json();

    const response = await fetch(`${API}/clusters/${params.id}/databases/${params.database}/schemas/${params.schema}`, {
      method: 'PATCH',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(body),
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: 'Failed to update schema' }));
      return NextResponse.json(
        { error: errorData.detail || errorData.error || 'Failed to update schema' },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error: any) {
    console.error('Error updating schema:', error);
    return NextResponse.json(
      { error: error?.message || 'Internal Server Error' },
      { status: 500 }
    );
  }
}

export async function DELETE(
  request: NextRequest,
  { params }: { params: { id: string; database: string; schema: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const cascade = searchParams.get('cascade') === 'true';
    const ifExists = searchParams.get('if_exists') === 'true';

    const queryParams = new URLSearchParams();
    if (cascade) queryParams.set('cascade', 'true');
    if (ifExists) queryParams.set('if_exists', 'true');

    const url = `${API}/clusters/${params.id}/databases/${params.database}/schemas/${params.schema}${queryParams.toString() ? `?${queryParams.toString()}` : ''}`;

    const response = await fetch(url, {
      method: 'DELETE',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        Accept: 'application/json',
      },
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: 'Failed to delete schema' }));
      return NextResponse.json(
        { error: errorData.detail || errorData.error || 'Failed to delete schema' },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error: any) {
    console.error('Error deleting schema:', error);
    return NextResponse.json(
      { error: error?.message || 'Internal Server Error' },
      { status: 500 }
    );
  }
}


















