import { NextRequest, NextResponse } from 'next/server';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const limit = searchParams.get('limit') || '50';
    const offset = searchParams.get('offset') || '0';
    const status = searchParams.get('status');
    const method = searchParams.get('method');
    
    const backendUrl = process.env.BACKEND_URL || 'http://127.0.0.1:8000';
    const queryParams = new URLSearchParams({
      limit,
      offset,
    });
    if (status) queryParams.append('status', status);
    if (method) queryParams.append('method', method);
    
    const response = await fetch(
      `${backendUrl}/clusters/${params.id}/redis/backup/list?${queryParams.toString()}`,
      {
        method: 'GET',
        headers: {
          'Content-Type': 'application/json',
        },
      }
    );

    if (!response.ok) {
      const error = await response.json();
      return NextResponse.json(error, { status: response.status });
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error: any) {
    return NextResponse.json(
      { error: error.message || 'Failed to list backups' },
      { status: 500 }
    );
  }
}









