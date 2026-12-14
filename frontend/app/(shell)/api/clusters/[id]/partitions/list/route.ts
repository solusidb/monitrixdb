import { NextRequest, NextResponse } from 'next/server';
import { api } from '@/lib/api';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const database = searchParams.get('database');
    const schema_name = searchParams.get('schema_name');
    const table_name = searchParams.get('table_name');

    if (!database) {
      return NextResponse.json(
        { error: 'Database parameter is required' },
        { status: 400 }
      );
    }

    const queryParams = new URLSearchParams({ database });
    if (schema_name) queryParams.append('schema_name', schema_name);
    if (table_name) queryParams.append('table_name', table_name);

    const response = await api.get(`/clusters/${params.id}/partitions/list?${queryParams}`);
    return NextResponse.json(response.data);
  } catch (error: any) {
    console.error('Error fetching partitions:', error);
    return NextResponse.json(
      { error: error.response?.data?.detail || error.message || 'Failed to fetch partitions' },
      { status: error.response?.status || 500 }
    );
  }
}


