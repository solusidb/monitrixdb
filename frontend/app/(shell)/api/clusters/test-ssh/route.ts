import { NextResponse } from 'next/server';

const API = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export async function POST(request: Request) {
  try {
    const payload = await request.json();
    
    // Call backend API to test SSH connection (with longer timeout for SSH - 30 seconds)
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 30000); // 30 seconds timeout for SSH
    
    try {
      const res = await fetch(`${API}/clusters/test-ssh`, {
        signal: controller.signal,
        method: 'POST',
        headers: {
        ...(request.headers.get('Authorization') ? { Authorization: request.headers.get('Authorization')! } : {}), 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      
      clearTimeout(timeoutId);
      
      const data = await res.json().catch(() => ({ detail: 'Failed to parse response' }));
      
      if (res.ok) {
        return NextResponse.json({ success: true, ...data });
      } else {
        // Return detailed error from backend
        return NextResponse.json(
          { success: false, error: data.detail || data.error || data.message || 'SSH connection failed' },
          { status: res.status }
        );
      }
    } catch (fetchError: any) {
      clearTimeout(timeoutId);
      
      if (fetchError.name === 'AbortError') {
        return NextResponse.json(
          { success: false, error: 'SSH connection test timed out after 30 seconds. Please check:\n- Host is reachable\n- SSH port is correct (default: 22)\n- Firewall allows SSH connections\n- SSH service is running on the target host' },
          { status: 408 }
        );
      }
      throw fetchError;
    }
  } catch (error: any) {
    console.error('SSH test proxy error:', error);
    return NextResponse.json(
      { success: false, error: error?.message || 'Failed to test SSH connection. Please check:\n- Host is reachable\n- SSH port is correct (default: 22)\n- Firewall allows SSH connections\n- SSH service is running on the target host' },
      { status: 500 }
    );
  }
}




