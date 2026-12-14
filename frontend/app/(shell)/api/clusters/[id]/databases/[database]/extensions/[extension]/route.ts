import { NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function DELETE(
  request: Request,
  { params }: { params: { id: string; database: string; extension: string } }
) {
  try {
    const { searchParams } = new URL(request.url);
    const cascade = searchParams.get('cascade') === 'true';
    const if_exists = searchParams.get('if_exists') !== 'false';
    
    const url = `${API}/clusters/${params.id}/databases/${params.database}/extensions/${params.extension}?cascade=${cascade}&if_exists=${if_exists}`;
    
    const res = await fetch(url, {
      method: 'DELETE',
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
    const errorMessage = error?.message || error?.toString() || 'Failed to uninstall extension';
    return NextResponse.json(
      { error: errorMessage },
      { status: 500 }
    );
  }
}

export async function PATCH(
  request: Request,
  { params }: { params: { id: string; database: string; extension: string } }
) {
  try {
    const body = await request.json();
    const url = `${API}/clusters/${params.id}/databases/${params.database}/extensions/${params.extension}`;
    
    const res = await fetch(url, {
      method: 'PATCH',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(body),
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
    const errorMessage = error?.message || error?.toString() || 'Failed to update extension';
    return NextResponse.json(
      { error: errorMessage },
      { status: 500 }
    );
  }
}


