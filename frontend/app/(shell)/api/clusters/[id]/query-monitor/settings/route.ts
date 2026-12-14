const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: Request,
  { params }: { params: { id: string } }
) {
  try {
    const response = await fetch(
      `${API}/clusters/${params.id}/query-monitor/settings`,
      {
        method: 'GET',
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
          'Content-Type': 'application/json',
        },
        cache: 'no-store',
      }
    );

    if (!response.ok) {
      let errorMessage = `Failed to fetch query monitor settings (${response.status})`;
      try {
        const errorBody = await response.json();
        errorMessage =
          errorBody?.detail ||
          errorBody?.error?.message ||
          errorBody?.error ||
          errorMessage;
      } catch {
        // ignore parsing errors
      }

      return new Response(
        JSON.stringify({
          error: { message: errorMessage },
        }),
        { status: response.status }
      );
    }

    const data = await response.json();
    return new Response(JSON.stringify(data), { status: response.status });
  } catch (error: any) {
    return new Response(
      JSON.stringify({
        error: {
          message: error?.message || 'Network error: Failed to fetch query monitor settings',
        },
      }),
      { status: 500 }
    );
  }
}

export async function PUT(
  request: Request,
  { params }: { params: { id: string } }
) {
  try {
    const body = await request.json();

    const response = await fetch(
      `${API}/clusters/${params.id}/query-monitor/settings`,
      {
        method: 'PUT',
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(body),
      }
    );

    if (!response.ok) {
      let errorMessage = `Failed to update query monitor settings (${response.status})`;
      try {
        const errorBody = await response.json();
        errorMessage =
          errorBody?.detail ||
          errorBody?.error?.message ||
          errorBody?.error ||
          errorMessage;
      } catch {
        // ignore parsing errors
      }

      return new Response(
        JSON.stringify({
          error: { message: errorMessage },
        }),
        { status: response.status }
      );
    }

    const data = await response.json();
    return new Response(JSON.stringify(data), { status: response.status });
  } catch (error: any) {
    return new Response(
      JSON.stringify({
        error: {
          message: error?.message || 'Network error: Failed to update query monitor settings',
        },
      }),
      { status: 500 }
    );
  }
}


















