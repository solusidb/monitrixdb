"use client";

import { useEffect, useState, ReactNode } from 'react';
import { useRouter, usePathname } from 'next/navigation';
import { Loader2 } from 'lucide-react';

interface AuthGuardProps {
  children: ReactNode;
}

export function AuthGuard({ children }: AuthGuardProps) {
  const router = useRouter();
  const pathname = usePathname();
  const [isChecking, setIsChecking] = useState(true);
  const [isAuthenticated, setIsAuthenticated] = useState(false);

  useEffect(() => {
    const checkAuth = async () => {
      // Skip auth check for login page
      if (pathname === '/login') {
        setIsChecking(false);
        return;
      }

      const token = localStorage.getItem('token');
      
      if (!token) {
        // No token, redirect to login
        router.replace('/login');
        setIsChecking(false);
        return;
      }

      // Verify token with backend
      try {
        const response = await fetch('/api/auth/me', {
          method: 'GET',
          headers: {
            'Authorization': `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
        });

        if (response.ok) {
          const me = await response.json().catch(() => ({}));
          if (me.must_change_password) {
            router.replace('/login');
            return;
          }
          // Token is valid
          setIsAuthenticated(true);
        } else {
          // Token is invalid or expired
          const errorData = await response.json().catch(() => ({}));
          console.warn('Token validation failed:', errorData);
          localStorage.removeItem('token');
          sessionStorage.clear();
          router.replace('/login');
        }
      } catch (error) {
        // Network error or other issue
        console.error('Auth check failed:', error);
        localStorage.removeItem('token');
        sessionStorage.clear();
        router.replace('/login');
      } finally {
        setIsChecking(false);
      }
    };

    checkAuth();
  }, [pathname, router]);

  // Show loading state while checking
  if (isChecking) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-gray-50 dark:bg-neutral-950">
        <div className="flex flex-col items-center gap-4">
          <Loader2 className="h-8 w-8 animate-spin text-blue-600" />
          <p className="text-sm text-gray-600 dark:text-gray-400">Checking authentication...</p>
        </div>
      </div>
    );
  }

  // If on login page, don't check auth
  if (pathname === '/login') {
    return <>{children}</>;
  }

  // Only render children if authenticated
  if (!isAuthenticated) {
    return null;
  }

  return <>{children}</>;
}
