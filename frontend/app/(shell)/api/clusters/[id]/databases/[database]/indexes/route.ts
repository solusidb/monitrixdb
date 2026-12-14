import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string; database: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const schemaName = searchParams.get('schema_name');
    const tableName = searchParams.get('table_name');

    const queryParams = new URLSearchParams();
    if (schemaName) queryParams.set('schema_name', schemaName);
    if (tableName) queryParams.set('table_name', tableName);

    const url = `${API}/clusters/${params.id}/databases/${params.database}/indexes${queryParams.toString() ? `?${queryParams.toString()}` : ''}`;

    const response = await fetch(url, {
      method: 'GET',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        Accept: 'application/json',
      },
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: 'Failed to fetch indexes' }));
      return NextResponse.json(
        { error: errorData.detail || errorData.error || 'Failed to fetch indexes' },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error: any) {
    console.error('Error fetching indexes:', error);
    return NextResponse.json(
      { error: error?.message || 'Internal Server Error' },
      { status: 500 }
    );
  }
}

export async function POST(
  request: NextRequest,
  { params }: { params: { id: string; database: string } }
) {
  try {
    const body = await request.json();

    const response = await fetch(`${API}/clusters/${params.id}/databases/${params.database}/indexes`, {
      method: 'POST',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(body),
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: 'Failed to create index' }));
      return NextResponse.json(
        { error: errorData.detail || errorData.error || 'Failed to create index' },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error: any) {
    console.error('Error creating index:', error);
    return NextResponse.json(
      { error: error?.message || 'Internal Server Error' },
      { status: 500 }
    );
  }
}


















