import { NextRequest, NextResponse } from 'next/server';
import { api } from '@/lib/api';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const database = searchParams.get('database');
    const locktype = searchParams.get('locktype');
    const mode = searchParams.get('mode');
    const granted_only = searchParams.get('granted_only') === 'true';
    const waiting_only = searchParams.get('waiting_only') === 'true';

    const queryParams = new URLSearchParams();
    if (database) queryParams.append('database', database);
    if (locktype) queryParams.append('locktype', locktype);
    if (mode) queryParams.append('mode', mode);
    if (granted_only) queryParams.append('granted_only', 'true');
    if (waiting_only) queryParams.append('waiting_only', 'true');

    const response = await api.get(`/clusters/${params.id}/locks/list?${queryParams}`);
    return NextResponse.json(response.data);
  } catch (error: any) {
    console.error('Error fetching locks:', error);
    return NextResponse.json(
      { error: error.response?.data?.detail || error.message || 'Failed to fetch locks' },
      { status: error.response?.status || 500 }
    );
  }
}


