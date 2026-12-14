import { NextRequest, NextResponse } from 'next/server';

const CONTROL_PLANE_URL = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function POST(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  try {
    const body = await request.json();
    // Support both candidate_node_id and target_node
    // target_node takes precedence if both are provided
    const target_node = body.target_node || body.candidate_node_id;
    const action = body.action || (body.force ? 'failover' : 'switchover');

    if (!target_node) {
      return NextResponse.json(
        { error: 'target_node or candidate_node_id is required' },
        { status: 400 }
      );
    }

    // Backend expects target_node (IP or hostname), action, force, and skip_health_check
    const requestBody: any = {
      target_node: target_node,
      action: action,
    };
    
    // Add optional parameters if provided
    if (body.force !== undefined) {
      requestBody.force = body.force;
    }
    if (body.skip_health_check !== undefined) {
      requestBody.skip_health_check = body.skip_health_check;
    }

    const response = await fetch(`${CONTROL_PLANE_URL}/clusters/${params.id}/failover`, {
      method: 'POST',
      headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}),
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(requestBody),
    });

    if (!response.ok) {
      const error = await response.json().catch(() => ({ error: 'Failed to initiate failover' }));
      return NextResponse.json(
        { error: error.error || error.detail || 'Failed to initiate failover' },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
  } catch (error: any) {
    return NextResponse.json(
      { error: error.message || 'Failed to initiate failover' },
      { status: 500 }
    );
  }
}
