"use client";

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

import { useState, FormEvent, useEffect, Suspense } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { Lock, Mail, Loader2, AlertCircle } from 'lucide-react';
import { toast } from 'react-toastify';
import { useTheme } from 'next-themes';
import { ToastProvider } from '@/components/ui/ToastProvider';
import { MonitrixLogo } from '@/components/ui/MonitrixLogo';
import { ForcePasswordChange } from '@/components/auth/ForcePasswordChange';

function LoginPageContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { setTheme } = useTheme();
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [formData, setFormData] = useState({
    username: '',
    password: '',
  });
  const [passwordChange, setPasswordChange] = useState<{ current: string } | null>(null);
  const [googleOAuthAvailable, setGoogleOAuthAvailable] = useState(false);
  const [checkingGoogleOAuth, setCheckingGoogleOAuth] = useState(true);

  // Force light mode on login page
  useEffect(() => {
    setTheme('light');
    // Remove dark class from html element to ensure light mode
    document.documentElement.classList.remove('dark');
    
    // Cleanup: restore theme when leaving login page
    return () => {
      // Don't restore theme on unmount, let user's preference persist
    };
  }, [setTheme]);

  // Check if user is already authenticated
  useEffect(() => {
    const token = localStorage.getItem('token');
    if (token) {
      // Verify token is still valid
      fetch('/api/auth/me', {
        method: 'GET',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
      })
        .then(async (response) => {
          if (response.ok) {
            const me = await response.json().catch(() => ({}));
            if (me.must_change_password) {
              setPasswordChange({ current: '' });
              return;
            }
            // Already authenticated, redirect to dashboard
            router.push('/');
            router.refresh();
          } else {
            // Token invalid, remove it
            localStorage.removeItem('token');
          }
        })
        .catch(() => {
          // Error checking token, remove it
          localStorage.removeItem('token');
        });
    }
  }, [router]);

  // Check if Google OAuth is available with retry mechanism
  useEffect(() => {
    let isMounted = true;
    let timeoutId: NodeJS.Timeout | null = null;
    let abortController: AbortController | null = null;
    const maxRetries = 3;
    const retryDelay = 500; // 500ms
    const requestTimeout = 5000; // 5 seconds

    const checkGoogleOAuth = async (attempt: number = 0): Promise<void> => {
      // Clean up previous timeout and abort controller
      if (timeoutId) clearTimeout(timeoutId);
      if (abortController) abortController.abort();

      abortController = new AbortController();
      
      // Set timeout
      timeoutId = setTimeout(() => {
        if (abortController) {
          abortController.abort();
        }
      }, requestTimeout);

      try {
        // Use frontend API route which is more reliable
        const response = await fetch('/api/auth/google/available', {
          method: 'GET',
          headers: {
            'Content-Type': 'application/json',
          },
          signal: abortController.signal,
        });

        if (timeoutId) clearTimeout(timeoutId);

        if (response.ok) {
          const data = await response.json();
          if (isMounted) {
            setGoogleOAuthAvailable(data.available || false);
            setCheckingGoogleOAuth(false);
          }
        } else {
          throw new Error(`HTTP ${response.status}`);
        }
      } catch (error: any) {
        if (timeoutId) clearTimeout(timeoutId);

        // If timeout or network error, retry
        if (attempt < maxRetries && (error.name === 'AbortError' || error.name === 'TypeError')) {
          if (isMounted) {
            setTimeout(() => {
              checkGoogleOAuth(attempt + 1);
            }, retryDelay * (attempt + 1)); // Exponential backoff
          }
        } else {
          // Final attempt failed or timeout, assume not available
          if (isMounted) {
            setGoogleOAuthAvailable(false);
            setCheckingGoogleOAuth(false);
          }
        }
      }
    };

    checkGoogleOAuth();

    return () => {
      isMounted = false;
      if (timeoutId) clearTimeout(timeoutId);
      if (abortController) abortController.abort();
    };
  }, []);

  // Handle Google OAuth callback
  useEffect(() => {
    const token = searchParams.get('token');
    const success = searchParams.get('success');
    const errorParam = searchParams.get('error');
    const errorMessage = searchParams.get('message');

    if (token && success === 'true') {
      // Store token from Google OAuth
      localStorage.setItem('token', token);
      toast.success('Login successful! Redirecting...');
      
      // Clean URL and redirect
      router.replace('/login');
      setTimeout(() => {
        router.push('/');
        router.refresh();
      }, 500);
    } else if (errorParam) {
      // Handle OAuth error
      const message = errorMessage || 'Authentication failed';
      setError(message);
      toast.error(message);
      
      // Clean URL
      router.replace('/login');
    }
  }, [searchParams, router]);

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setIsLoading(true);

    try {
      const response = await fetch('/api/auth/login', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          username: formData.username,
          password: formData.password,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || data.message || 'Login failed');
      }

      // Store token if provided
      if (data.access_token) {
        localStorage.setItem('token', data.access_token);
      }
      if (formData.username) {
        localStorage.setItem('username', formData.username);
      }

      if (data.must_change_password) {
        setPasswordChange({ current: formData.password });
        setFormData((prev) => ({ ...prev, password: '' }));
        return;
      }

      toast.success('Login successful! Redirecting...');
      
      // Redirect to dashboard
      setTimeout(() => {
        router.push('/');
        router.refresh();
      }, 500);
    } catch (err: any) {
      const errorMessage = err.message || 'An error occurred during login';
      setError(errorMessage);
      toast.error(errorMessage);
    } finally {
      setIsLoading(false);
    }
  };

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setFormData({
      ...formData,
      [e.target.name]: e.target.value,
    });
    // Clear error when user starts typing
    if (error) setError(null);
  };

  const handleGoogleLogin = () => {
    const API = process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';
    window.location.href = `${API}/auth/google/login`;
  };

  return (
    <div className="relative flex min-h-screen items-center justify-center bg-gradient-to-br from-slate-50 via-blue-50/30 to-indigo-50/50 px-4 py-12">
      {/* Subtle pattern overlay */}
      <div className="absolute inset-0 bg-[linear-gradient(to_right,#80808012_1px,transparent_1px),linear-gradient(to_bottom,#80808012_1px,transparent_1px)] bg-[size:24px_24px]" />
      
      <div className="relative z-10 w-full max-w-6xl">
        {/* Login Card - Horizontal Layout */}
        <div className="rounded-3xl border border-gray-200/80 bg-white/80 backdrop-blur-xl shadow-2xl shadow-gray-900/5 ring-1 ring-gray-900/5 overflow-hidden">
          <div className="grid grid-cols-1 lg:grid-cols-2 min-h-[600px]">
            {/* Left Side - Login Form */}
            <div className="flex flex-col justify-center p-10 lg:p-12">
              {/* Logo for Mobile - Show on small screens, hide on large screens */}
              <div className="lg:hidden mb-8 text-center">
                <div className="mb-4 flex justify-center">
                  <MonitrixLogo className="h-16 w-auto" variant="icon" />
                </div>
                <p className="text-lg font-bold tracking-tight text-slate-800">
                  Monitrix<span className="text-cyan-500">DB</span>
                </p>
              </div>

              {/* Welcome Section */}
              <div className="mb-8">
                <h1 className="text-3xl font-bold tracking-tight text-gray-900 mb-2">
                  {passwordChange ? 'Set a new password' : 'Welcome back'}
                </h1>
                <p className="text-base text-gray-600">
                  {passwordChange
                    ? 'Replace the initial admin password before continuing.'
                    : 'Sign in to continue to your dashboard'}
                </p>
              </div>

          {/* Error Message */}
          {error && (
            <div className="mb-6 flex items-start gap-3 rounded-xl border border-red-200 bg-red-50/80 p-4 text-sm text-red-800 shadow-sm">
              <AlertCircle className="h-5 w-5 flex-shrink-0 mt-0.5 text-red-600" />
              <div className="flex-1">
                <p className="font-medium">Authentication failed</p>
                <p className="mt-1 text-red-700">{error}</p>
              </div>
            </div>
          )}

          {passwordChange && (
            <ForcePasswordChange
              initialCurrentPassword={passwordChange.current}
              onDone={() => {
                toast.success('Password updated! Redirecting...');
                router.push('/');
                router.refresh();
              }}
              onCancel={() => {
                localStorage.removeItem('token');
                setPasswordChange(null);
              }}
            />
          )}

          {/* Login Form */}
          {!passwordChange && (
          <form onSubmit={handleSubmit} className="space-y-6">
            {/* Username Field */}
            <div className="space-y-2">
              <label
                htmlFor="username"
                className="block text-sm font-semibold text-gray-900"
              >
                Username or Email
              </label>
              <div className="relative group">
                <div className="absolute inset-y-0 left-0 flex items-center pl-4 pointer-events-none">
                  <Mail className="h-5 w-5 text-gray-400 transition-colors group-focus-within:text-blue-600" />
                </div>
                <input
                  id="username"
                  name="username"
                  type="text"
                  autoComplete="username"
                  required
                  value={formData.username}
                  onChange={handleChange}
                  className="block w-full rounded-xl border border-gray-300 bg-white py-3.5 pl-12 pr-4 text-sm font-medium text-gray-900 placeholder-gray-400 shadow-sm transition-all duration-200 focus:border-blue-500 focus:outline-none focus:ring-4 focus:ring-blue-500/10 hover:border-gray-400 disabled:cursor-not-allowed disabled:bg-gray-50 disabled:text-gray-500"
                  placeholder="username or email"
                  disabled={isLoading}
                />
              </div>
            </div>

            {/* Password Field */}
            <div className="space-y-2">
              <label
                htmlFor="password"
                className="block text-sm font-semibold text-gray-900"
              >
                Password
              </label>
              <div className="relative group">
                <div className="absolute inset-y-0 left-0 flex items-center pl-4 pointer-events-none">
                  <Lock className="h-5 w-5 text-gray-400 transition-colors group-focus-within:text-blue-600" />
                </div>
                <input
                  id="password"
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  required
                  value={formData.password}
                  onChange={handleChange}
                  className="block w-full rounded-xl border border-gray-300 bg-white py-3.5 pl-12 pr-4 text-sm font-medium text-gray-900 placeholder-gray-400 shadow-sm transition-all duration-200 focus:border-blue-500 focus:outline-none focus:ring-4 focus:ring-blue-500/10 hover:border-gray-400 disabled:cursor-not-allowed disabled:bg-gray-50 disabled:text-gray-500"
                  placeholder="Enter your password"
                  disabled={isLoading}
                />
              </div>
            </div>

            {/* Submit Button */}
            <button
              type="submit"
              disabled={isLoading}
              className="group relative w-full overflow-hidden rounded-xl bg-gradient-to-r from-blue-600 via-blue-600 to-indigo-600 px-6 py-4 text-sm font-semibold text-white shadow-lg shadow-blue-500/25 transition-all duration-200 hover:shadow-xl hover:shadow-blue-500/30 hover:scale-[1.02] focus:outline-none focus:ring-4 focus:ring-blue-500/30 disabled:cursor-not-allowed disabled:opacity-60 disabled:hover:scale-100"
            >
              <span className="relative flex items-center justify-center gap-2.5">
                {isLoading ? (
                  <>
                    <Loader2 className="h-5 w-5 animate-spin" />
                    <span>Signing in...</span>
                  </>
                ) : (
                  <>
                    <span>Sign in</span>
                    <svg className="h-4 w-4 transition-transform group-hover:translate-x-0.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 7l5 5m0 0l-5 5m5-5H6" />
                    </svg>
                  </>
                )}
              </span>
            </button>
          </form>
          )}

          {/* Google SSO Section - Only show if Google OAuth is available */}
          {/* Wait for check to complete before showing/hiding */}
          {!passwordChange && !checkingGoogleOAuth && googleOAuthAvailable && (
            <>
              {/* Divider */}
              <div className="my-8 flex items-center">
                <div className="flex-1 border-t border-gray-200"></div>
                <span className="px-4 text-xs font-medium uppercase tracking-wider text-gray-500">or continue with</span>
                <div className="flex-1 border-t border-gray-200"></div>
              </div>

              {/* Google SSO Button */}
              <button
                type="button"
                onClick={handleGoogleLogin}
                disabled={isLoading}
                className="group relative w-full overflow-hidden rounded-xl border-2 border-gray-200 bg-white px-6 py-4 text-sm font-semibold text-gray-700 shadow-sm transition-all duration-200 hover:border-gray-300 hover:bg-gray-50 hover:shadow-md focus:outline-none focus:ring-4 focus:ring-gray-200 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <span className="relative flex items-center justify-center gap-3">
                  <svg className="h-5 w-5 transition-transform group-hover:scale-110" viewBox="0 0 24 24">
                    <path
                      fill="#4285F4"
                      d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
                    />
                    <path
                      fill="#34A853"
                      d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
                    />
                    <path
                      fill="#FBBC05"
                      d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"
                    />
                    <path
                      fill="#EA4335"
                      d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"
                    />
                  </svg>
                  <span>Google</span>
                </span>
              </button>
            </>
          )}

            </div>

            {/* Right Side - Logo */}
            <div className="hidden lg:flex flex-col items-center justify-center bg-gradient-to-br from-slate-50 via-blue-50/40 to-cyan-50/50 p-12 relative overflow-hidden border-l border-gray-100">
              <div className="absolute inset-0 opacity-40">
                <div className="absolute top-0 right-0 h-96 w-96 rounded-full bg-cyan-400/15 blur-3xl" />
                <div className="absolute bottom-0 left-0 h-96 w-96 rounded-full bg-blue-500/10 blur-3xl" />
              </div>

              <div className="relative z-10 text-center px-4">
                <MonitrixLogo className="mx-auto h-28 w-auto max-w-full" />
              </div>
            </div>
          </div>
        </div>

        {/* Additional Info */}
        <div className="mt-6 space-y-1 text-center">
          <p className="text-xs font-medium text-gray-500">
            MonitrixDB powered by{' '}
            <a
              href="https://www.solusidb.com"
              target="_blank"
              rel="noopener noreferrer"
              className="font-semibold text-gray-700 underline-offset-2 hover:text-cyan-600 hover:underline"
            >
              SolusiDB
            </a>
          </p>
          <p className="text-[11px] text-gray-400">
            © {new Date().getFullYear()} SolusiDB. All rights reserved.
          </p>
        </div>
      </div>
      <ToastProvider />
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={
      <div className="flex min-h-screen items-center justify-center">
        <Loader2 className="h-8 w-8 animate-spin text-blue-600" />
      </div>
    }>
      <LoginPageContent />
    </Suspense>
  );
}
