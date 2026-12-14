import { NextRequest, NextResponse } from 'next/server';
import { api } from '@/lib/api';

export async function POST(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const body = await request.json();
    const response = await api.post(`/clusters/${params.id}/partitions/drop`, body);
    return NextResponse.json(response.data);
  } catch (error: any) {
    console.error('Error dropping partition:', error);
    return NextResponse.json(
      { error: error.response?.data?.detail || error.message || 'Failed to drop partition' },
      { status: error.response?.status || 500 }
    );
  }
}


