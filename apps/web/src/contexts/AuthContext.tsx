import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  cognitoLoginRequest,
  loginRequest,
  logoutRequest,
  refreshRequest,
  registerRequest,
  type AuthTokenResponse,
  type UserProfile,
} from "@/lib/api";

interface SessionState {
  accessToken: string;
  refreshToken: string;
  user: UserProfile;
}

interface AuthContextValue {
  session: SessionState | null;
  signIn: (email: string, password: string, useCognito?: boolean) => Promise<void>;
  register: (payload: {
    email: string;
    full_name: string;
    password: string;
    district_code: string;
    role?: "citizen" | "field_responder" | "commander";
  }) => Promise<void>;
  rotateSession: () => Promise<void>;
  signOut: () => Promise<void>;
}

const STORAGE_KEY = "frostline.session.v1";

const AuthContext = createContext<AuthContextValue | null>(null);

function loadStoredSession(): SessionState | null {
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    return JSON.parse(raw) as SessionState;
  } catch {
    return null;
  }
}

function saveSession(next: SessionState | null): void {
  try {
    if (next === null) {
      window.sessionStorage.removeItem(STORAGE_KEY);
    } else {
      window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    }
  } catch {
    // Ignore storage quota errors in restricted browsing contexts.
  }
}

function toSessionState(resp: AuthTokenResponse): SessionState {
  return {
    accessToken: resp.access_token,
    refreshToken: resp.refresh_token,
    user: resp.user,
  };
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<SessionState | null>(() => loadStoredSession());

  const applySession = useCallback((next: SessionState | null) => {
    setSession(next);
    saveSession(next);
  }, []);

  const signIn = useCallback(
    async (email: string, password: string, useCognito = false) => {
      const resp = useCognito
        ? await cognitoLoginRequest(email, password)
        : await loginRequest(email, password);
      applySession(toSessionState(resp));
    },
    [applySession]
  );

  const register = useCallback(
    async (payload: {
      email: string;
      full_name: string;
      password: string;
      district_code: string;
      role?: "citizen" | "field_responder" | "commander";
    }) => {
      const resp = await registerRequest(payload);
      applySession(toSessionState(resp));
    },
    [applySession]
  );

  const rotateSession = useCallback(async () => {
    if (!session) return;
    const resp = await refreshRequest(session.refreshToken);
    applySession(toSessionState(resp));
  }, [session, applySession]);

  const signOut = useCallback(async () => {
    if (session) {
      await logoutRequest(session.accessToken, session.refreshToken).catch(() => undefined);
    }
    applySession(null);
  }, [session, applySession]);

  const value = useMemo<AuthContextValue>(
    () => ({ session, signIn, register, rotateSession, signOut }),
    [session, signIn, register, rotateSession, signOut]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider.");
  }
  return ctx;
}
