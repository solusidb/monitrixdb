const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: Request,
  { params }: { params: { id: string } }
) {
  const response = await fetch(`${API}/backups/clusters/${params.id}/plans`, {
    method: 'GET',
    headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
      'Content-Type': 'application/json',
    },
    cache: 'no-store',
  });
  const data = await response.json();
  return Response.json(data, { status: response.status });
}

export async function POST(
  request: Request,
  { params }: { params: { id: string } }
) {
  const body = await request.json();
  const response = await fetch(`${API}/backups/clusters/${params.id}/plans`, {
    method: 'POST',
    headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(body),
  });
  const data = await response.json();
  return Response.json(data, { status: response.status });
}

















