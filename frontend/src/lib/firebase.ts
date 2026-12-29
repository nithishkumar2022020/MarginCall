import { initializeApp, getApps, type FirebaseApp, type FirebaseOptions } from 'firebase/app';
import {
  getAuth,
  GoogleAuthProvider,
  onAuthStateChanged,
  signInAnonymously,
  signInWithPopup,
  signOut,
  type Auth,
  type User,
} from 'firebase/auth';
import {
  collection,
  doc,
  getFirestore,
  onSnapshot,
  query,
  serverTimestamp,
  setDoc,
  where,
  type Firestore,
  type Unsubscribe,
} from 'firebase/firestore';
import type { AuditReport, SeededFeedbackTag } from '../types/vericall';

export interface ResolvedFirebaseConfig extends FirebaseOptions {
  isConfigured: boolean;
}

function resolveFirebaseConfig(): ResolvedFirebaseConfig {
  const infraFallback =
    typeof __INFRA_FIREBASE_CONFIG__ !== 'undefined' ? __INFRA_FIREBASE_CONFIG__ : {};

  const projectId =
    import.meta.env.VITE_FIREBASE_PROJECT_ID?.trim() ||
    infraFallback.projectId ||
    'gemini-sprints26hyd-1328';

  const apiKey =
    import.meta.env.VITE_FIREBASE_API_KEY?.trim() || infraFallback.apiKey || '';

  const authDomain =
    import.meta.env.VITE_FIREBASE_AUTH_DOMAIN?.trim() ||
    infraFallback.authDomain ||
    `${projectId}.firebaseapp.com`;

  const storageBucket =
    import.meta.env.VITE_FIREBASE_STORAGE_BUCKET?.trim() ||
    infraFallback.storageBucket ||
    `${projectId}.firebasestorage.app`;

  const messagingSenderId =
    import.meta.env.VITE_FIREBASE_MESSAGING_SENDER_ID?.trim() ||
    infraFallback.messagingSenderId ||
    '';

  const appId =
    import.meta.env.VITE_FIREBASE_APP_ID?.trim() || infraFallback.appId || '';

  const isPortlessLocalStaticHost =
    typeof window !== 'undefined' &&
    window.location.protocol === 'http:' &&
    window.location.hostname === 'localhost' &&
    window.location.port === '';

  const isConfigured = Boolean(apiKey && projectId && !isPortlessLocalStaticHost);

  return {
    apiKey,
    authDomain,
    projectId,
    storageBucket,
    messagingSenderId,
    appId,
    isConfigured,
  };
}

export const firebaseConfig = resolveFirebaseConfig();

let appInstance: FirebaseApp | null = null;
let authInstance: Auth | null = null;
let dbInstance: Firestore | null = null;

if (firebaseConfig.isConfigured) {
  try {
    appInstance = getApps().length > 0 ? getApps()[0] : initializeApp(firebaseConfig);
    authInstance = getAuth(appInstance);
    dbInstance = getFirestore(appInstance);
  } catch (err) {
    console.warn('[MarginCall Firebase] Initialization degraded to REST-only mode:', err);
  }
}

export const firebaseApp = appInstance;
export const firebaseAuth = authInstance;
export const firestoreDb = dbInstance;

export interface TerminalSessionState {
  uid: string | null;
  displayName: string | null;
  email: string | null;
  isAnonymous: boolean;
  isLocalFallbackGuest: boolean;
  firebaseReady: boolean;
}

const LOCAL_GUEST_STORAGE_KEY = 'vericall_terminal_guest_uid';

function getOrCreateLocalGuestUid(): string {
  try {
    const existing = window.sessionStorage.getItem(LOCAL_GUEST_STORAGE_KEY);
    if (existing) {
      return existing;
    }
    const generated = `guest-${Math.random().toString(36).slice(2, 10)}`;
    window.sessionStorage.setItem(LOCAL_GUEST_STORAGE_KEY, generated);
    return generated;
  } catch {
    return 'guest-institutional-terminal';
  }
}

export function subscribeToAuthSession(
  onSession: (user: User | null, state: TerminalSessionState) => void,
): Unsubscribe {
  if (!firebaseAuth) {
    onSession(null, {
      uid: null,
      displayName: null,
      email: null,
      isAnonymous: false,
      isLocalFallbackGuest: false,
      firebaseReady: false,
    });
    return () => undefined;
  }

  return onAuthStateChanged(firebaseAuth, (user) => {
    if (user) {
      onSession(user, {
        uid: user.uid,
        displayName: user.displayName,
        email: user.email,
        isAnonymous: user.isAnonymous,
        isLocalFallbackGuest: false,
        firebaseReady: true,
      });
    } else {
      onSession(null, {
        uid: null,
        displayName: null,
        email: null,
        isAnonymous: false,
        isLocalFallbackGuest: false,
        firebaseReady: true,
      });
    }
  });
}

/**
 * One-Click Institutional Terminal Entry via Firebase Anonymous Auth.
 * Falls back cleanly to a session-scoped guest terminal identity only when
 * Firebase Web API keys are absent in offline unit-test runs.
 */
export async function signInTerminalGuest(): Promise<TerminalSessionState> {
  if (firebaseAuth) {
    const cred = await signInAnonymously(firebaseAuth);
    return {
      uid: cred.user.uid,
      displayName: 'Institutional Guest Terminal',
      email: null,
      isAnonymous: true,
      isLocalFallbackGuest: false,
      firebaseReady: true,
    };
  }

  const localUid = getOrCreateLocalGuestUid();
  return {
    uid: localUid,
    displayName: 'Local Terminal Session',
    email: null,
    isAnonymous: true,
    isLocalFallbackGuest: true,
    firebaseReady: false,
  };
}

/**
 * Institutional Sign in with Google via Firebase Auth Popup.
 */
export async function signInInstitutionalGoogle(): Promise<TerminalSessionState> {
  if (!firebaseAuth) {
    throw new Error(
      'Firebase Auth Web SDK config is not initialized. Use One-Click Terminal Entry or configure VITE_FIREBASE_API_KEY.',
    );
  }
  const provider = new GoogleAuthProvider();
  provider.setCustomParameters({ prompt: 'select_account' });
  const cred = await signInWithPopup(firebaseAuth, provider);
  return {
    uid: cred.user.uid,
    displayName: cred.user.displayName,
    email: cred.user.email,
    isAnonymous: cred.user.isAnonymous,
    isLocalFallbackGuest: false,
    firebaseReady: true,
  };
}

export async function signOutTerminalSession(): Promise<void> {
  try {
    window.sessionStorage.removeItem(LOCAL_GUEST_STORAGE_KEY);
  } catch {
    // Ignore storage errors
  }
  if (firebaseAuth?.currentUser) {
    await signOut(firebaseAuth);
  }
}

export async function getCurrentIdToken(forceRefresh = false): Promise<string | null> {
  if (!firebaseAuth?.currentUser) {
    return null;
  }
  try {
    return await firebaseAuth.currentUser.getIdToken(forceRefresh);
  } catch {
    return null;
  }
}

export async function ensureAuthenticatedIdToken(forceRefresh = false): Promise<string | null> {
  if (firebaseAuth?.currentUser) {
    try {
      return await firebaseAuth.currentUser.getIdToken(forceRefresh);
    } catch {
      // Proceed to fresh anonymous sign-in if existing token refresh failed
    }
  }
  if (firebaseAuth) {
    try {
      const cred = await signInAnonymously(firebaseAuth);
      return await cred.user.getIdToken(forceRefresh);
    } catch {
      return null;
    }
  }
  return null;
}

/**
 * Live Firestore `onSnapshot` listener on `audits/{auditId}`.
 */
export function subscribeToAuditReport(
  auditId: string,
  onReport: (report: AuditReport) => void,
  onError?: (err: Error) => void,
): Unsubscribe {
  if (!firestoreDb || !auditId) {
    return () => undefined;
  }

  const auditRef = doc(firestoreDb, 'audits', auditId);
  return onSnapshot(
    auditRef,
    (snapshot) => {
      if (snapshot.exists()) {
        const data = snapshot.data() as AuditReport;
        onReport({
          ...data,
          audit_id: data.audit_id || snapshot.id,
        });
      }
    },
    (err) => {
      if (onError) {
        onError(err);
      }
    },
  );
}

/**
 * Live Firestore query listener for public showcase audits (`is_showcase == true`).
 */
export function subscribeToShowcaseAudits(
  onReports: (reports: AuditReport[]) => void,
  onError?: (err: Error) => void,
): Unsubscribe {
  if (!firestoreDb) {
    return () => undefined;
  }

  const showcaseQuery = query(
    collection(firestoreDb, 'audits'),
    where('is_showcase', '==', true),
  );

  return onSnapshot(
    showcaseQuery,
    (querySnap) => {
      const items: AuditReport[] = [];
      querySnap.forEach((docSnap) => {
        const raw = docSnap.data() as AuditReport;
        items.push({
          ...raw,
          audit_id: raw.audit_id || docSnap.id,
        });
      });
      onReports(items);
    },
    (err) => {
      if (onError) {
        onError(err);
      }
    },
  );
}

/**
 * Writes an authenticated reviewer feedback document under `/audits/{auditId}/feedback/{feedbackId}`
 * conforming strictly to the Firestore Security Rules schema.
 */
export async function writeAuthenticatedFeedbackDoc(params: {
  auditId: string;
  cardId: string;
  tag: SeededFeedbackTag;
  note?: string;
}): Promise<boolean> {
  if (!firestoreDb || !firebaseAuth?.currentUser) {
    return false;
  }

  const uid = firebaseAuth.currentUser.uid;
  const sanitizedCardId = params.cardId.slice(0, 80).replace(/[^a-zA-Z0-9_-]/g, '_');
  const tagSlug = params.tag.toLowerCase().replace(/\s+/g, '_');
  const feedbackId = `${uid}_${sanitizedCardId}_${tagSlug}_${Date.now()}`.slice(0, 120);

  const feedbackRef = doc(firestoreDb, 'audits', params.auditId, 'feedback', feedbackId);
  const payload: Record<string, unknown> = {
    audit_id: params.auditId,
    card_id: params.cardId,
    tag: params.tag,
    author_uid: uid,
    created_at: serverTimestamp(),
  };

  if (params.note && params.note.trim().length > 0) {
    payload.note = params.note.trim().slice(0, 500);
  }

  await setDoc(feedbackRef, payload);
  return true;
}

export function resolveApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL;
  if (typeof configured === 'string') {
    return configured.replace(/\/+$/, '');
  }
  return '';
}

export function resolveWsBaseUrl(): string {
  const configuredWs = import.meta.env.VITE_API_WS_BASE_URL?.trim();
  if (configuredWs) {
    return configuredWs.replace(/\/+$/, '');
  }
  const configuredApi = import.meta.env.VITE_API_BASE_URL?.trim();
  if (configuredApi && /^https?:\/\//i.test(configuredApi)) {
    return configuredApi.replace(/^http/i, 'ws').replace(/\/+$/, '');
  }
  if (typeof window !== 'undefined') {
    const { hostname, protocol, host } = window.location;
    if (hostname === 'localhost' || hostname === '127.0.0.1') {
      return 'ws://localhost:8080';
    }
    const wsProto = protocol === 'https:' ? 'wss:' : 'ws:';
    return `${wsProto}//${host}`;
  }
  return 'ws://localhost:8080';
}

export function resolveAuditMediaUrl(
  auditId: string,
  rawUrl: string | undefined,
  kind: 'pdf' | 'audio',
): string {
  const apiBase = resolveApiBaseUrl();
  const proxyUrl = `${apiBase}/api/audits/${encodeURIComponent(auditId)}/media/${kind}`;

  if (!rawUrl || rawUrl.trim().length === 0) {
    return proxyUrl;
  }
  const trimmed = rawUrl.trim();
  if (trimmed.startsWith('gs://') || (!trimmed.startsWith('http') && !trimmed.startsWith('/'))) {
    return proxyUrl;
  }
  if (trimmed.startsWith('/api/')) {
    return `${apiBase}${trimmed}`;
  }
  if (!apiBase && /^https?:\/\/[^/]+\.run\.app\/api\/audits\//i.test(trimmed)) {
    const apiIdx = trimmed.indexOf('/api/audits/');
    if (apiIdx >= 0) {
      return trimmed.slice(apiIdx);
    }
  }
  return trimmed;
}
