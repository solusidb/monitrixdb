const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function GET(
  request: Request,
  { params }: { params: { id: string } }
) {
  const response = await fetch(`${API}/backups/clusters/${params.id}/summary`, {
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
















