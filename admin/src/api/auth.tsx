import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { z } from 'zod';
import { createAdminApi } from './admin';
import type { LoginResponse } from './admin';

const storageKey = 'snapp-bridge.admin';
const authenticationSchema = z.object({ token: z.string().min(1), expiresAt: z.number().positive() });
type Authentication = z.infer<typeof authenticationSchema>;

function readAuthentication(): Authentication | null {
  try {
    const value = JSON.parse(sessionStorage.getItem(storageKey) ?? 'null') as unknown;
    const data = authenticationSchema.safeParse(value);
    if (data.success && data.data.expiresAt > Date.now()) return data.data;
    sessionStorage.removeItem(storageKey);
  } catch {
    return null;
  }
  return null;
}

type AuthenticationContext = {
  authentication: Authentication | null;
  signIn: (response: LoginResponse) => void;
  signOut: () => void;
};

const AuthContext = createContext<AuthenticationContext | null>(null);

export function AuthenticationProvider({ children }: { children: ReactNode }) {
  const [authentication, setAuthentication] = useState<Authentication | null>(readAuthentication);

  const signIn = useCallback((response: LoginResponse) => {
    const value = { token: response.access_token, expiresAt: Date.now() + response.expires_in * 1000 };
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(value));
    } catch {
      // Restricted browser storage still allows the current page to authenticate.
    }
    setAuthentication(value);
  }, []);

  const signOut = useCallback(() => {
    try {
      sessionStorage.removeItem(storageKey);
    } catch {
      // The current page can sign out even when browser storage is restricted.
    }
    setAuthentication(null);
  }, []);

  useEffect(() => {
    if (!authentication) return;
    const timeout = window.setTimeout(signOut, Math.max(0, authentication.expiresAt - Date.now()));
    return () => window.clearTimeout(timeout);
  }, [authentication, signOut]);

  return <AuthContext value={{ authentication, signIn, signOut }}>{children}</AuthContext>;
}

export function useAuthentication(): AuthenticationContext {
  const context = useContext(AuthContext);
  if (!context) throw new Error('Authentication context is unavailable');
  return context;
}

export function useAdminApi() {
  const { authentication, signOut } = useAuthentication();
  return useMemo(() => {
    if (!authentication) throw new Error('Authentication is required');
    return createAdminApi(authentication.token, signOut);
  }, [authentication, signOut]);
}
