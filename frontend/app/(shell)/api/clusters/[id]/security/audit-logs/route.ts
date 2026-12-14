import { NextRequest, NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const searchParams = request.nextUrl.searchParams;
    const limit = searchParams.get('limit') || '50';
    const offset = searchParams.get('offset') || '0';
    const action = searchParams.get('action');
    const riskLevel = searchParams.get('risk_level');
    const userId = searchParams.get('user_id');
    const dateFrom = searchParams.get('date_from');
    const dateTo = searchParams.get('date_to');
    
    let url = `${API}/clusters/${params.id}/security/audit-logs?limit=${limit}&offset=${offset}`;
    if (action) url += `&action=${encodeURIComponent(action)}`;
    if (riskLevel) url += `&risk_level=${encodeURIComponent(riskLevel)}`;
    if (userId) url += `&user_id=${encodeURIComponent(userId)}`;
    if (dateFrom) url += `&date_from=${encodeURIComponent(dateFrom)}`;
    if (dateTo) url += `&date_to=${encodeURIComponent(dateTo)}`;
    
    const res = await fetch(url, {
      method: 'GET',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        'Content-Type': 'application/json',
      },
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
    const errorMessage = error?.message || error?.toString() || 'Failed to fetch security audit logs';
    return NextResponse.json({ error: errorMessage }, { status: 500 });
  }
}


