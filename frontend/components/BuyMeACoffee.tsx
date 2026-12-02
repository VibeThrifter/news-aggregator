// The link comes from NEXT_PUBLIC_BUYMEACOFFEE_URL; without it nothing is shown.
const URL = process.env.NEXT_PUBLIC_BUYMEACOFFEE_URL;

/** Fixed pill in the bottom right corner. Sits under the full-screen views (z-40) and the sheets. */
export function BuyMeACoffee() {
  if (!URL) return null;
  return (
    <a
      href={URL}
      target="_blank"
      rel="noopener noreferrer"
      className="fixed bottom-[calc(env(safe-area-inset-bottom)+16px)] right-[calc(env(safe-area-inset-right)+16px)] z-30 flex items-center gap-2 rounded-full border border-[#e0bd2f] bg-[#fbdc4b] px-4 py-2.5 text-sm font-bold text-[#111827] shadow-lg transition-transform hover:scale-[1.03] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#111827] print:hidden sm:px-5 sm:py-3 sm:text-base"
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 24 24"
        className="h-5 w-5"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M10 2v2M14 2v2M6 2v2" />
        <path d="M16 8a1 1 0 0 1 1 1v8a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4V9a1 1 0 0 1 1-1h14a4 4 0 1 1 0 8h-1" />
      </svg>
      Buy me a coffee
    </a>
  );
}
