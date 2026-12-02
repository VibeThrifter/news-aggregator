/**
 * Delen: links that hand a news item to another app. No tracking scripts of those apps are loaded;
 * every target is a plain link the reader opens.
 */

export type ShareTargetId = "whatsapp" | "facebook" | "x" | "linkedin" | "telegram" | "email";

export interface ShareTarget {
  id: ShareTargetId;
  label: string;
  href: string;
}

/** The address to share: the page itself, without the state of the reader's screen (?p=…, #…). */
export function sharePageUrl(origin: string, pathname: string): string {
  return `${origin.replace(/\/+$/, "")}${pathname.startsWith("/") ? pathname : `/${pathname}`}`;
}

export function shareTargets(url: string, title: string): ShareTarget[] {
  const link = encodeURIComponent(url);
  const text = encodeURIComponent(title);
  const both = encodeURIComponent(`${title} ${url}`.trim());
  return [
    { id: "whatsapp", label: "WhatsApp", href: `https://wa.me/?text=${both}` },
    { id: "facebook", label: "Facebook", href: `https://www.facebook.com/sharer/sharer.php?u=${link}` },
    { id: "x", label: "X", href: `https://x.com/intent/post?text=${text}&url=${link}` },
    { id: "linkedin", label: "LinkedIn", href: `https://www.linkedin.com/sharing/share-offsite/?url=${link}` },
    { id: "telegram", label: "Telegram", href: `https://t.me/share/url?url=${link}&text=${text}` },
    { id: "email", label: "E-mail", href: `mailto:?subject=${text}&body=${both}` },
  ];
}

/** Copy text; also works without the Clipboard API (a page opened over http on the home network). */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Falls through to the old way
  }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    area.setSelectionRange(0, text.length);
    const copied = document.execCommand("copy");
    area.remove();
    return copied;
  } catch {
    return false;
  }
}
