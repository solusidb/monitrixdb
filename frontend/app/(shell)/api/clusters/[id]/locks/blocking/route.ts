import { NextRequest, NextResponse } from 'next/server';
import { api } from '@/lib/api';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const database = searchParams.get('database');

    const queryParams = new URLSearchParams();
    if (database) queryParams.append('database', database);

    const response = await api.get(`/clusters/${params.id}/locks/blocking?${queryParams}`);
    return NextResponse.json(response.data);
  } catch (error: any) {
    console.error('Error fetching blocking chains:', error);
    return NextResponse.json(
      { error: error.response?.data?.detail || error.message || 'Failed to fetch blocking chains' },
      { status: error.response?.status || 500 }
    );
  }
}


