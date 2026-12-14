import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export const dynamic = 'force-dynamic';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const database = searchParams.get('database');
    const username = searchParams.get('username');
    const limit = searchParams.get('limit') || '20';
    
    let url = `${API}/clusters/${params.id}/queries/stats?limit=${limit}`;
    if (database) {
      url += `&database=${encodeURIComponent(database)}`;
    }
    if (username) {
      url += `&username=${encodeURIComponent(username)}`;
    }
    
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    const authorization = request.headers.get('Authorization');
    const cookie = request.headers.get('cookie');
    if (authorization) headers.Authorization = authorization;
    if (cookie) headers.cookie = cookie;
    const res = await fetch(url, {
      method: 'GET',
      headers,
      cache: 'no-store',
    });

    if (!res.ok) {
      const errorData = await res.json().catch(() => ({}));
      const errorMessage = errorData.detail || errorData.error || `HTTP ${res.status}: ${res.statusText}`;
      return NextResponse.json(
        { error: errorMessage, detail: errorData.detail || errorData.error },
        { status: res.status }
      );
    }

    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (error: any) {
    const errorMessage = error?.message || error?.toString() || 'Failed to fetch query statistics';
    return NextResponse.json(
      { error: errorMessage },
      { status: 500 }
    );
  }
}

