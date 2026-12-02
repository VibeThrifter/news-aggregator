"use client";

import { useEffect, useState } from "react";

// A link of your own (a Google News publication, for instance) goes in NEXT_PUBLIC_GOOGLE_FOLLOW_URL.
// Without it the site's own domain is offered as a preferred source in Google Search.
const OWN_URL = process.env.NEXT_PUBLIC_GOOGLE_FOLLOW_URL;

/** Google knows no test addresses: a preview on vercel.app or the dev server shows no button. */
export function googleFollowUrl(hostname: string, own: string | undefined = OWN_URL): string | null {
  if (own) return own;
  const host = hostname.toLowerCase().replace(/^www\./, "");
  if (!host.includes(".") || /^[\d.:]+$/.test(host) || host.endsWith(".vercel.app") || host.endsWith(".local")) return null;
  return `https://www.google.com/preferences/source?q=${encodeURIComponent(host)}`;
}

/** "Volg ons op Google": the reader marks this site as a source Google shows more often. */
export function FollowOnGoogle() {
  const [url, setUrl] = useState<string | null>(OWN_URL ?? null);
  useEffect(() => setUrl(googleFollowUrl(window.location.hostname)), []);
  if (!url) return null;
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex min-h-[40px] items-center gap-2 rounded-full border border-paper-300 bg-paper-50 px-3.5 text-sm font-semibold text-ink-800 transition-colors hover:bg-paper-200 print:hidden"
    >
      <svg viewBox="0 0 24 24" width={16} height={16} aria-hidden="true">
        <path fill="#4285F4" d="M23.5 12.27c0-.82-.07-1.6-.21-2.36H12v4.47h6.45a5.52 5.52 0 0 1-2.39 3.62v3h3.87c2.26-2.09 3.57-5.16 3.57-8.73z" />
        <path fill="#34A853" d="M12 24c3.24 0 5.96-1.07 7.94-2.91l-3.87-3c-1.07.72-2.45 1.15-4.07 1.15-3.13 0-5.78-2.11-6.73-4.95H1.27v3.1A12 12 0 0 0 12 24z" />
        <path fill="#FBBC05" d="M5.27 14.29a7.2 7.2 0 0 1 0-4.58v-3.1H1.27a12 12 0 0 0 0 10.78l4-3.1z" />
        <path fill="#EA4335" d="M12 4.77c1.76 0 3.34.61 4.59 1.8l3.43-3.43C17.95 1.19 15.24 0 12 0A12 12 0 0 0 1.27 6.61l4 3.1C6.22 6.87 8.87 4.77 12 4.77z" />
      </svg>
      Volg ons op Google
    </a>
  );
}
