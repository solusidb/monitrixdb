import { NextRequest, NextResponse } from 'next/server';

const BACKEND_URL = process.env.BACKEND_URL || 'http://localhost:8000';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string; hash: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const database = searchParams.get('database') || 'postgres';
    const table_name = searchParams.get('table_name') || '';
    const columns = searchParams.get('columns') || '';
    const index_type = searchParams.get('index_type') || 'btree';

    const queryParams = new URLSearchParams({
      database,
      table_name,
      columns,
      index_type,
    });

    const response = await fetch(
      `${BACKEND_URL}/clusters/${params.id}/smart-index-advisor/simulate/${params.hash}?${queryParams.toString()}`,
      {
        method: 'GET',
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}), 'Content-Type': 'application/json' },
      }
    );

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      return NextResponse.json(
        { error: errorData.detail || 'Failed to simulate index impact' },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error) {
    console.error('Error simulating index impact:', error);
    return NextResponse.json(
      { error: 'Internal server error' },
      { status: 500 }
    );
  }
}
