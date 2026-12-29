import React from 'react';

export type FriendlyStateKind =
  | 'NOT_FOUND'
  | 'CORRUPT_FILE'
  | 'AUTH_FORBIDDEN'
  | 'PROMPT_BLOCKED'
  | 'NETWORK_HICCUP'
  | 'VOICE_SHY'
  | 'CLEAN_REPORT'
  | 'APP_CRASH';

export interface ClassifiedFriendlyError {
  kind: FriendlyStateKind;
  kicker: string;
  title: string;
  description: string;
  code: string;
  reason: string;
  hints?: Array<{ label: string; text: string }>;
}

/**
 * Classifies raw API, upload, auth, network, or route errors into warm,
 * lightly humorous non-technical copy plus a concise `[CODE: reason]` footer.
 */
export function classifyFriendlyError(
  rawMessage: string,
  fallbackKind: FriendlyStateKind = 'NETWORK_HICCUP',
): ClassifiedFriendlyError {
  const msg = (rawMessage || '').trim();
  const lower = msg.toLowerCase();

  // Strip noisy JSON wrappers if backend returned `{"detail": "..."}`
  let conciseDetail = msg;
  if (msg.startsWith('{')) {
    try {
      const parsed = JSON.parse(msg) as Record<string, unknown>;
      const extracted = parsed.detail ?? parsed.error ?? parsed.message;
      if (typeof extracted === 'string' && extracted.trim()) {
        conciseDetail = extracted.trim();
      } else if (extracted && typeof extracted === 'object') {
        const inner = (extracted as Record<string, unknown>).detail ?? (extracted as Record<string, unknown>).reason;
        if (typeof inner === 'string' && inner.trim()) {
          conciseDetail = inner.trim();
        }
      }
    } catch {
      // Keep raw string
    }
  }
  const shortReason =
    conciseDetail.length > 110 ? `${conciseDetail.slice(0, 107)}...` : conciseDetail;

  if (
    fallbackKind === 'NOT_FOUND' ||
    /\b404\b|not found|unknown route/i.test(lower)
  ) {
    return {
      kind: 'NOT_FOUND',
      kicker: 'Oops · Missing Page',
      title: "Uh oh, you're lost! This page wandered off.",
      description:
        "We checked behind the couch cushions and under the office coffee machine, and this page is officially gone. Let's get you back to the call summary.",
      code: 'ERR_404_NOT_FOUND',
      reason: shortReason || 'Requested page or report URL does not exist',
    };
  }

  if (
    /model armor|vericall-shield|prompt[- ]?injection|instruction_override|score_manipulation|blocked.*prompt|safety/i.test(
      lower,
    )
  ) {
    return {
      kind: 'PROMPT_BLOCKED',
      kicker: 'Nice Try!',
      title: 'Easy there! Our referee just blew the whistle.',
      description:
        "That message looked like it was trying to sweet-talk us into handing out a free 100% score. Ask a regular everyday question about the call and we're right back in the game!",
      code: 'ERR_400_SAFETY_SHIELD',
      reason: shortReason || 'Input triggered prompt safety filter',
    };
  }

  if (/\b401\b|\b403\b|forbidden|unauthorized|private|owner_uid|permission[- ]denied/i.test(lower)) {
    return {
      kind: 'AUTH_FORBIDDEN',
      kicker: 'Private Workspace',
      title: "Hold up — this report isn't on the guest list.",
      description:
        'Someone saved this call review to their private desk, so our bouncer kept the velvet rope up. Sign in with the account that created it, or browse the public company calls!',
      code: lower.includes('401') ? 'ERR_401_AUTH_REQUIRED' : 'ERR_403_PRIVATE_REPORT',
      reason: shortReason || 'Private report requires owner sign-in credentials',
    };
  }

  if (
    /\b400\b|\b413\b|\b415\b|\b422\b|pdf|corrupt|empty|0[- ]byte|parse|invalid file|audio|wav|riff|unreadable/i.test(
      lower,
    )
  ) {
    return {
      kind: 'CORRUPT_FILE',
      kicker: "Couldn't Open That File",
      title: 'Whoa… this file looks like alphabet soup.',
      description:
        'We tried reading it right-side up and upside down, and it still came up blank or scrambled. Try dropping in a fresh copy—or take one of our ready-made company calls for a spin!',
      code: 'ERR_400_UNREADABLE_FILE',
      reason: shortReason || 'Uploaded PDF or audio file was blank, corrupted, or unsupported',
      hints: [
        { label: 'Reports', text: 'Regular PDFs (not password-locked)' },
        { label: 'Audio', text: 'MP3, WAV, or phone voice memos' },
      ],
    };
  }

  if (fallbackKind === 'VOICE_SHY' || /microphone|websocket|1008|voice|pcm|getusermedia/i.test(lower)) {
    return {
      kind: 'VOICE_SHY',
      kicker: 'Switched to Text Chat',
      title: 'Our voice assistant got a little mic-shy!',
      description:
        'Your mic was off (or voice audio took a quick breather), so text chat is ready to go right below—or tap to turn voice back on anytime.',
      code: 'ERR_1008_VOICE_FALLBACK',
      reason: shortReason || 'Microphone access off or live voice channel disconnected',
    };
  }

  if (fallbackKind === 'CLEAN_REPORT') {
    return {
      kind: 'CLEAN_REPORT',
      kicker: 'Squeaky Clean',
      title: 'Plot twist: everything they said on the call actually checks out!',
      description:
        'We compared every number from the call against the official report, and nobody stretched the truth today.',
      code: 'STATUS_200_ALL_MATCHED',
      reason: 'Zero material contradictions outside ±5 bps tolerance',
    };
  }

  if (fallbackKind === 'APP_CRASH') {
    return {
      kind: 'APP_CRASH',
      kicker: 'Quick Reset Needed',
      title: 'Oops — our notepad just dropped its pen.',
      description:
        'Something unexpected tripped up this screen, but your reports are completely safe. Tap below to reload cleanly.',
      code: 'ERR_500_UI_EXCEPTION',
      reason: shortReason || 'Unexpected rendering error in browser view',
    };
  }

  return {
    kind: 'NETWORK_HICCUP',
    kicker: 'Tiny Wi-Fi Hiccup',
    title: 'Hang tight — chasing away a tiny Wi-Fi hiccup…',
    description:
      'Grab a sip of coffee! Everything on your screen is safe while we reconnect to the server.',
    code: 'ERR_503_CONNECTION_HICCUP',
    reason: shortReason || 'Temporary network interruption reaching server',
  };
}

/**
 * Reworked Apple-Memoji Style 3D Character Busts.
 * Heads & shoulders stay completely steady — eyes, eyebrows, mouths, hands & props animate!
 */
export const MemojiCharacterBust: React.FC<{
  kind: FriendlyStateKind;
  compact?: boolean;
}> = ({ kind, compact = false }) => {
  const uid = React.useId().replace(/:/g, '');

  const sharedDefs = (
    <defs>
      <radialGradient id={`sk1-${uid}`} cx="38%" cy="30%" r="68%">
        <stop offset="0%" stopColor="#ffe4cc" />
        <stop offset="62%" stopColor="#f6c29b" />
        <stop offset="100%" stopColor="#df9a6c" />
      </radialGradient>
      <radialGradient id={`sk2-${uid}`} cx="38%" cy="30%" r="68%">
        <stop offset="0%" stopColor="#f3c6a0" />
        <stop offset="65%" stopColor="#d9986a" />
        <stop offset="100%" stopColor="#b57246" />
      </radialGradient>
      <linearGradient id={`hair-dark-${uid}`} x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stopColor="#334155" />
        <stop offset="100%" stopColor="#0f172a" />
      </linearGradient>
      <linearGradient id={`hair-auburn-${uid}`} x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stopColor="#9a3412" />
        <stop offset="100%" stopColor="#431407" />
      </linearGradient>
      <linearGradient id={`hoodie-teal-${uid}`} x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stopColor="#14b8a6" />
        <stop offset="100%" stopColor="#0f766e" />
      </linearGradient>
      <linearGradient id={`sweater-slate-${uid}`} x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stopColor="#475569" />
        <stop offset="100%" stopColor="#1e293b" />
      </linearGradient>
      <linearGradient id={`blazer-navy-${uid}`} x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stopColor="#1e293b" />
        <stop offset="100%" stopColor="#090d16" />
      </linearGradient>
      <linearGradient id={`gold-${uid}`} x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stopColor="#fde047" />
        <stop offset="100%" stopColor="#eab308" />
      </linearGradient>
    </defs>
  );

  return (
    <div
      className={`e2-memoji-stage ${compact ? 'is-compact' : ''}`}
      data-testid={`memoji-stage-${kind}`}
      aria-hidden="true"
    >
      {kind === 'NOT_FOUND' && (
        <svg className="e2-memoji-svg" viewBox="0 0 96 96">
          {sharedDefs}
          <text className="mm-qmark-1" x="15" y="26" fontSize="14" fontWeight="800" fill="#0d9488">
            ?
          </text>
          <text className="mm-qmark-2" x="76" y="22" fontSize="12" fontWeight="800" fill="#64748b">
            ?
          </text>
          <path d="M18 90 C20 71, 32 66, 48 66 C64 66, 76 71, 78 90 Z" fill={`url(#hoodie-teal-${uid})`} />
          <path d="M39 66 L48 75 L57 66" fill="#ccfbf1" opacity="0.85" />
          <rect x="42" y="56" width="12" height="13" rx="5" fill="#e5a97c" />
          <circle cx="24" cy="44" r="5.5" fill={`url(#sk1-${uid})`} />
          <circle cx="72" cy="44" r="5.5" fill={`url(#sk1-${uid})`} />
          <rect x="25" y="19" width="46" height="45" rx="22" fill={`url(#sk1-${uid})`} />
          <path d="M24 34 C24 17, 72 17, 72 34 C67 26, 30 26, 24 34 Z" fill={`url(#hair-auburn-${uid})`} />
          <path d="M25 27 C27 14, 69 14, 71 27 Z" fill="#f59e0b" />
          <path d="M23 27 Q48 22 75 28 Q62 31 23 27 Z" fill="#d97706" />
          <ellipse cx="32" cy="49" rx="4.5" ry="2.6" fill="#fda4af" opacity="0.45" />
          <ellipse cx="64" cy="49" rx="4.5" ry="2.6" fill="#fda4af" opacity="0.45" />
          <path d="M48 41 L46 47.5 Q48 49 50 47.5 Z" fill="#d98a5c" opacity="0.65" />
          <g className="mm-brows-up">
            <path d="M32 34 Q37 30.5 42 33.5" stroke="#431407" strokeWidth="2.4" strokeLinecap="round" fill="none" />
            <path d="M54 33.5 Q59 30.5 64 34" stroke="#431407" strokeWidth="2.4" strokeLinecap="round" fill="none" />
          </g>
          <g className="mm-blink">
            <ellipse cx="37" cy="42" rx="5.2" ry="5.4" fill="#ffffff" />
            <ellipse cx="59" cy="42" rx="5.2" ry="5.4" fill="#ffffff" />
            <g className="mm-pupils-scan">
              <circle cx="37" cy="42" r="2.8" fill="#0f172a" />
              <circle cx="36" cy="40.8" r="0.95" fill="#ffffff" />
              <circle cx="59" cy="42" r="2.8" fill="#0f172a" />
              <circle cx="58" cy="40.8" r="0.95" fill="#ffffff" />
            </g>
          </g>
          <ellipse className="mm-mouth-ooh" cx="48" cy="54.5" rx="3.6" ry="3" fill="#7c2d12" />
          <g className="mm-lens-sweep">
            <line x1="68" y1="67" x2="77" y2="79" stroke="#78350f" strokeWidth="4.2" strokeLinecap="round" />
            <circle cx="63" cy="59" r="9.5" fill="rgba(186,230,253,0.58)" stroke="#0f172a" strokeWidth="2.8" />
            <path d="M58.5 55 A5.5 5.5 0 0 1 65 53.5" stroke="#ffffff" strokeWidth="1.8" strokeLinecap="round" fill="none" />
            <circle cx="71" cy="72" r="5" fill={`url(#sk1-${uid})`} />
          </g>
        </svg>
      )}

      {(kind === 'CORRUPT_FILE' || kind === 'APP_CRASH') && (
        <svg className="e2-memoji-svg" viewBox="0 0 96 96">
          {sharedDefs}
          <path d="M18 90 C20 71, 32 66, 48 66 C64 66, 76 71, 78 90 Z" fill={`url(#sweater-slate-${uid})`} />
          <rect x="42" y="56" width="12" height="13" rx="5" fill="#e5a97c" />
          <circle cx="24" cy="44" r="5.5" fill={`url(#sk1-${uid})`} />
          <circle cx="72" cy="44" r="5.5" fill={`url(#sk1-${uid})`} />
          <rect x="25" y="19" width="46" height="45" rx="22" fill={`url(#sk1-${uid})`} />
          <path d="M23 36 C22 15, 74 15, 73 36 C67 23, 45 21, 23 36 Z" fill={`url(#hair-dark-${uid})`} />
          <path
            className="mm-sweat"
            d="M74 26 C74 26, 77.5 31.5, 77.5 33.8 A3.5 3.5 0 1 1 70.5 33.8 C70.5 31.5, 74 26, 74 26 Z"
            fill="#38bdf8"
          />
          <path d="M31 33.5 Q37 32.5 42 34" stroke="#0f172a" strokeWidth="2.3" strokeLinecap="round" fill="none" />
          <path className="mm-brow-quiz" d="M54 33 Q59 29 65 32.5" stroke="#0f172a" strokeWidth="2.4" strokeLinecap="round" fill="none" />
          <g className="mm-blink">
            <circle cx="37" cy="42" r="2.7" fill="#0f172a" />
            <circle cx="59" cy="42" r="2.7" fill="#0f172a" />
          </g>
          <circle cx="37" cy="42" r="8" fill="rgba(255,255,255,0.22)" stroke="#334155" strokeWidth="2.2" />
          <circle cx="59" cy="42" r="8" fill="rgba(255,255,255,0.22)" stroke="#334155" strokeWidth="2.2" />
          <line x1="45" y1="42" x2="51" y2="42" stroke="#334155" strokeWidth="2.2" />
          <path d="M41 55 Q44.5 52.5 48 55 T55 54.5" stroke="#7c2d12" strokeWidth="2.2" strokeLinecap="round" fill="none" />
          <g className="mm-hands-shrug">
            <path d="M11 72 Q15 62 21 67" stroke={`url(#sk1-${uid})`} strokeWidth="6.5" strokeLinecap="round" fill="none" />
            <circle cx="13" cy="68" r="4.5" fill={`url(#sk1-${uid})`} />
          </g>
          <g className="mm-paper-flutter">
            <rect x="65" y="57" width="21" height="25" rx="3.5" fill="#ffffff" stroke="#e11d48" strokeWidth="1.8" />
            <path d="M69 64 H81 M69 69 H78" stroke="#cbd5e1" strokeWidth="2" strokeLinecap="round" />
            <text x="75.5" y="79" textAnchor="middle" fontSize="12" fontWeight="800" fill="#e11d48">
              ?!
            </text>
          </g>
        </svg>
      )}

      {kind === 'AUTH_FORBIDDEN' && (
        <svg className="e2-memoji-svg" viewBox="0 0 96 96">
          {sharedDefs}
          <clipPath id={`shades-${uid}`}>
            <rect x="28" y="36" width="17" height="11" rx="3.5" />
            <rect x="51" y="36" width="17" height="11" rx="3.5" />
          </clipPath>
          <path d="M17 90 C19 71, 31 66, 48 66 C65 66, 77 71, 79 90 Z" fill={`url(#blazer-navy-${uid})`} />
          <polygon points="43,66 53,66 48,82" fill="#f8fafc" />
          <polygon points="46.5,68 49.5,68 50.5,81 48,84 45.5,81" fill="#e11d48" />
          <rect x="42" y="56" width="12" height="12" rx="5" fill="#c28256" />
          <circle cx="24" cy="44" r="5.5" fill={`url(#sk2-${uid})`} />
          <circle cx="72" cy="44" r="5.5" fill={`url(#sk2-${uid})`} />
          <rect x="25" y="19" width="46" height="45" rx="22" fill={`url(#sk2-${uid})`} />
          <path d="M25 33 C25 16, 71 16, 71 33 C65 24, 31 24, 25 33 Z" fill="#0f172a" />
          <g className="mm-brows-up">
            <path d="M31 33 Q36.5 30.5 42 33" stroke="#0f172a" strokeWidth="2.4" strokeLinecap="round" fill="none" />
            <path d="M54 33 Q59.5 30.5 65 33" stroke="#0f172a" strokeWidth="2.4" strokeLinecap="round" fill="none" />
          </g>
          <rect x="28" y="36" width="17" height="11" rx="3.5" fill="#0f172a" />
          <rect x="51" y="36" width="17" height="11" rx="3.5" fill="#0f172a" />
          <line x1="45" y1="39.5" x2="51" y2="39.5" stroke="#0f172a" strokeWidth="2.4" />
          <g clipPath={`url(#shades-${uid})`}>
            <rect
              className="mm-shades-glint"
              x="26"
              y="33"
              width="8"
              height="18"
              transform="skewX(-22)"
              fill="rgba(255,255,255,0.58)"
            />
          </g>
          <path d="M42 54 Q48 57.5 55 53" stroke="#451a03" strokeWidth="2.2" strokeLinecap="round" fill="none" />
          <g className="mm-lock-click">
            <path d="M69 65 V60.5 A5.5 5.5 0 0 1 80 60.5 V65" fill="none" stroke="#b45309" strokeWidth="2.8" strokeLinecap="round" />
            <rect x="65" y="65" width="19" height="16" rx="4" fill={`url(#gold-${uid})`} stroke="#ffffff" strokeWidth="1.6" />
            <circle cx="74.5" cy="73" r="2.2" fill="#78350f" />
          </g>
        </svg>
      )}

      {kind === 'PROMPT_BLOCKED' && (
        <svg className="e2-memoji-svg" viewBox="0 0 96 96">
          {sharedDefs}
          <pattern id={`ref-${uid}`} width="8" height="8" patternUnits="userSpaceOnUse">
            <rect width="4" height="8" fill="#0f172a" />
            <rect x="4" width="4" height="8" fill="#f8fafc" />
          </pattern>
          <path
            d="M18 90 C20 71, 32 66, 48 66 C64 66, 76 71, 78 90 Z"
            fill={`url(#ref-${uid})`}
            stroke="#0f172a"
            strokeWidth="1.2"
          />
          <rect x="42" y="56" width="12" height="12" rx="5" fill="#e5a97c" />
          <circle cx="24" cy="44" r="5.5" fill={`url(#sk1-${uid})`} />
          <circle cx="72" cy="44" r="5.5" fill={`url(#sk1-${uid})`} />
          <rect x="25" y="19" width="46" height="45" rx="22" fill={`url(#sk1-${uid})`} />
          <path d="M25 29 C26 14, 70 14, 71 29 Z" fill="#0f172a" />
          <path d="M23 29 Q48 25 73 29" stroke="#334155" strokeWidth="3" strokeLinecap="round" fill="none" />
          <g className="mm-brows-up">
            <path d="M32 34.5 Q37 32 42 34.5" stroke="#0f172a" strokeWidth="2.3" strokeLinecap="round" fill="none" />
            <path d="M54 34.5 Q59 32 64 34.5" stroke="#0f172a" strokeWidth="2.3" strokeLinecap="round" fill="none" />
          </g>
          <g className="mm-blink">
            <circle cx="37" cy="42" r="3" fill="#0f172a" />
            <circle cx="36" cy="40.8" r="1" fill="#ffffff" />
            <circle cx="59" cy="42" r="3" fill="#0f172a" />
            <circle cx="58" cy="40.8" r="1" fill="#ffffff" />
          </g>
          <rect x="45" y="52.5" width="11" height="6" rx="3" fill="#94a3b8" stroke="#334155" strokeWidth="1.4" />
          <circle cx="56" cy="55.5" r="3.4" fill="#cbd5e1" stroke="#334155" strokeWidth="1.4" />
          <circle className="mm-whistle-wave" cx="61" cy="54" r="5" fill="none" stroke="#f59e0b" strokeWidth="2" />
          <g className="mm-card-raise">
            <rect x="67" y="46" width="16" height="23" rx="3" fill={`url(#gold-${uid})`} stroke="#b45309" strokeWidth="1.6" />
            <circle cx="74" cy="70" r="4.8" fill={`url(#sk1-${uid})`} />
          </g>
        </svg>
      )}

      {kind === 'NETWORK_HICCUP' && (
        <svg className="e2-memoji-svg" viewBox="0 0 96 96">
          {sharedDefs}
          <path className="mm-wifi-1" d="M69 26 A5 5 0 0 1 77 26" fill="none" stroke="#0284c7" strokeWidth="2.6" strokeLinecap="round" />
          <path className="mm-wifi-2" d="M65 21 A10 10 0 0 1 81 21" fill="none" stroke="#0284c7" strokeWidth="2.6" strokeLinecap="round" />
          <path className="mm-wifi-3" d="M61 16 A15 15 0 0 1 85 16" fill="none" stroke="#0284c7" strokeWidth="2.6" strokeLinecap="round" />
          <path d="M16 90 C18 72, 30 67, 46 67 C62 67, 74 72, 76 90 Z" fill={`url(#hoodie-teal-${uid})`} />
          <rect x="25" y="21" width="42" height="42" rx="20" fill={`url(#sk1-${uid})`} />
          <path d="M24 35 C24 17, 68 17, 68 35 C62 25, 30 25, 24 35 Z" fill={`url(#hair-dark-${uid})`} />
          <g className="mm-blink">
            <circle cx="36" cy="43" r="3" fill="#0f172a" />
            <circle cx="56" cy="43" r="3" fill="#0f172a" />
          </g>
          <path d="M41 53 Q46 56.5 51 53" stroke="#7c2d12" strokeWidth="2.2" strokeLinecap="round" fill="none" />
          <path className="mm-steam-1" d="M70 60 Q68 55 71 51" fill="none" stroke="#94a3b8" strokeWidth="2.2" strokeLinecap="round" />
          <path className="mm-steam-2" d="M77 61 Q75 56 78 52" fill="none" stroke="#94a3b8" strokeWidth="2.2" strokeLinecap="round" />
          <rect x="64" y="64" width="18" height="19" rx="3.5" fill="#ffffff" stroke="#334155" strokeWidth="2" />
          <path d="M82 68 H85 A3.5 3.5 0 0 1 85 76 H82" fill="none" stroke="#334155" strokeWidth="2" />
        </svg>
      )}

      {kind === 'VOICE_SHY' && (
        <svg className="e2-memoji-svg" viewBox="0 0 96 96">
          {sharedDefs}
          <path d="M18 90 C20 72, 32 67, 48 67 C64 67, 76 72, 78 90 Z" fill={`url(#sweater-slate-${uid})`} />
          <path d="M19 46 A29 29 0 0 1 77 46" fill="none" stroke="#0f172a" strokeWidth="5" strokeLinecap="round" />
          <rect x="25" y="21" width="46" height="43" rx="21" fill={`url(#sk2-${uid})`} />
          <path d="M26 35 C27 18, 69 18, 70 35 C63 26, 33 26, 26 35 Z" fill="#0f172a" />
          <rect x="14" y="36" width="10" height="19" rx="5" fill="#0ea5e9" />
          <rect x="72" y="36" width="10" height="19" rx="5" fill="#0ea5e9" />
          <g className="mm-blink">
            <circle cx="38" cy="43" r="3" fill="#0f172a" />
            <circle cx="58" cy="43" r="3" fill="#0f172a" />
          </g>
          <path d="M42 54 Q48 58 54 54" stroke="#451a03" strokeWidth="2.2" strokeLinecap="round" fill="none" />
          <rect x="63" y="62" width="24" height="18" rx="6" fill="#ffffff" stroke="#cbd5e1" strokeWidth="1.6" />
          <rect className="mm-eq-1" x="68" y="66" width="3.2" height="10" rx="1.5" fill="#0ea5e9" />
          <rect className="mm-eq-2" x="73.5" y="66" width="3.2" height="10" rx="1.5" fill="#14b8a6" />
          <rect className="mm-eq-3" x="79" y="66" width="3.2" height="10" rx="1.5" fill="#6366f1" />
        </svg>
      )}

      {kind === 'CLEAN_REPORT' && (
        <svg className="e2-memoji-svg" viewBox="0 0 96 96">
          {sharedDefs}
          <path className="mm-star-1" d="M18 20 L20 25 L25 27 L20 29 L18 34 L16 29 L11 27 L16 25 Z" fill="#f59e0b" />
          <path className="mm-star-2" d="M78 16 L79.5 20 L83.5 21.5 L79.5 23 L78 27 L76.5 23 L72.5 21.5 L76.5 20 Z" fill="#10b981" />
          <path d="M18 90 C20 71, 32 66, 48 66 C64 66, 76 71, 78 90 Z" fill={`url(#hoodie-teal-${uid})`} />
          <rect x="42" y="56" width="12" height="12" rx="5" fill="#e5a97c" />
          <circle cx="24" cy="44" r="5.5" fill={`url(#sk1-${uid})`} />
          <circle cx="72" cy="44" r="5.5" fill={`url(#sk1-${uid})`} />
          <rect x="25" y="19" width="46" height="45" rx="22" fill={`url(#sk1-${uid})`} />
          <path d="M24 35 C24 16, 72 16, 72 35 C65 24, 31 24, 24 35 Z" fill={`url(#hair-dark-${uid})`} />
          <ellipse cx="32" cy="48" rx="4.5" ry="2.5" fill="#fda4af" opacity="0.5" />
          <ellipse cx="64" cy="48" rx="4.5" ry="2.5" fill="#fda4af" opacity="0.5" />
          <g className="mm-blink">
            <circle cx="37" cy="41.5" r="3" fill="#0f172a" />
            <circle cx="36" cy="40.3" r="1" fill="#ffffff" />
            <circle cx="59" cy="41.5" r="3" fill="#0f172a" />
            <circle cx="58" cy="40.3" r="1" fill="#ffffff" />
          </g>
          <path d="M40 51.5 Q48 59.5 56 51.5 Z" fill="#ffffff" stroke="#7c2d12" strokeWidth="2" strokeLinejoin="round" />
          <g className="mm-thumb-pop">
            <rect x="67" y="61" width="14" height="15" rx="5" fill={`url(#sk1-${uid})`} stroke="#d98a5c" strokeWidth="1.2" />
            <rect x="69" y="52" width="6.5" height="12" rx="3.2" fill={`url(#sk1-${uid})`} stroke="#d98a5c" strokeWidth="1.2" />
            <circle cx="81" cy="56" r="7.5" fill="#10b981" stroke="#ffffff" strokeWidth="1.5" />
            <polyline points="77.8 56.2 80.2 58.6 84.5 53.8" fill="none" stroke="#ffffff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
          </g>
        </svg>
      )}
    </div>
  );
};

interface FriendlyAnimojiStateProps {
  info: ClassifiedFriendlyError;
  compactBanner?: boolean;
  primaryActionLabel?: string;
  onPrimaryAction?: () => void;
  secondaryActionLabel?: string;
  onSecondaryAction?: () => void;
}

export const FriendlyAnimojiState: React.FC<FriendlyAnimojiStateProps> = ({
  info,
  compactBanner = false,
  primaryActionLabel,
  onPrimaryAction,
  secondaryActionLabel,
  onSecondaryAction,
}) => {
  if (compactBanner) {
    return (
      <div className="e2-friendly-banner" role="alert" data-testid="friendly-error-banner">
        <div className="e2-friendly-banner-main">
          <MemojiCharacterBust kind={info.kind} compact />
          <div style={{ minWidth: 0, flex: 1 }}>
            <div className="e2-friendly-banner-title">{info.title}</div>
            <div className="e2-friendly-banner-desc">{info.description}</div>
            <div className="e2-error-code-bracket tabular-mono" data-testid="error-code-reason">
              [{info.code}: {info.reason}]
            </div>
          </div>
        </div>
        {(onPrimaryAction || onSecondaryAction) && (
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', flexShrink: 0 }}>
            {onPrimaryAction && primaryActionLabel && (
              <button
                type="button"
                className="btn-editorial btn-editorial-primary"
                onClick={onPrimaryAction}
              >
                {primaryActionLabel}
              </button>
            )}
            {onSecondaryAction && secondaryActionLabel && (
              <button type="button" className="btn-editorial" onClick={onSecondaryAction}>
                {secondaryActionLabel}
              </button>
            )}
          </div>
        )}
      </div>
    );
  }

  return (
    <section className="e2-friendly-screen" role="alert" data-testid="friendly-error-screen">
      <div className="e2-friendly-card">
        <MemojiCharacterBust kind={info.kind} />
        <div style={{ flex: 1, minWidth: 0 }}>
          <div className={`e2-friendly-kicker kind-${info.kind}`}>{info.kicker}</div>
          <h2 className="e2-friendly-title">{info.title}</h2>
          <p className="e2-friendly-desc">{info.description}</p>

          {info.hints && info.hints.length > 0 && (
            <div className="e2-friendly-hints">
              {info.hints.map((h) => (
                <span key={h.label} className="e2-friendly-hint-pill">
                  <strong>{h.label}:</strong> {h.text}
                </span>
              ))}
            </div>
          )}

          {(onPrimaryAction || onSecondaryAction) && (
            <div className="e2-friendly-actions">
              {onPrimaryAction && primaryActionLabel && (
                <button
                  type="button"
                  className="btn-editorial btn-editorial-primary"
                  onClick={onPrimaryAction}
                >
                  {primaryActionLabel}
                </button>
              )}
              {onSecondaryAction && secondaryActionLabel && (
                <button type="button" className="btn-editorial" onClick={onSecondaryAction}>
                  {secondaryActionLabel}
                </button>
              )}
            </div>
          )}

          {info.kind !== 'CLEAN_REPORT' && (
            <div className="e2-error-code-bracket tabular-mono" data-testid="error-code-reason">
              [{info.code}: {info.reason}]
            </div>
          )}
        </div>
      </div>
    </section>
  );
};

interface AppErrorBoundaryState {
  error: Error | null;
}

export class AppErrorBoundary extends React.Component<
  { children: React.ReactNode },
  AppErrorBoundaryState
> {
  public state: AppErrorBoundaryState = { error: null };

  public static getDerivedStateFromError(error: Error): AppErrorBoundaryState {
    return { error };
  }

  public render() {
    if (this.state.error) {
      const info = classifyFriendlyError(this.state.error.message, 'APP_CRASH');
      const activeHalo =
        typeof document !== 'undefined'
          ? document.body.dataset.haloTheme || 'G1xG2'
          : 'G1xG2';
      return (
        <div className="theme-paper editorial-shell" data-halo-theme={activeHalo}>
          <div className="e2-backdrop" aria-hidden="true">
            <div className="e2-bg-wash" />
            <div className="e2-bg-grid" />
          </div>
          <div style={{ position: 'relative', zIndex: 2, padding: '3rem 1.5rem' }}>
            <FriendlyAnimojiState
              info={info}
              primaryActionLabel="Reload Cleanly"
              onPrimaryAction={() => window.location.assign('/')}
            />
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
