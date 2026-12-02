"use client";

import { useEffect, useState, type ReactNode } from "react";
import { Facebook, Instagram, Link2, Linkedin, Mail, MessageCircle, MoreHorizontal, Send, Share2 } from "lucide-react";

import { copyText, sharePageUrl, shareTargets, type ShareTargetId } from "@/lib/share";

import { Balloon } from "./ui/Balloon";
import { PILL, SubHeading } from "./ui/primitives";
import { useToast } from "./ui/Toast";

const XIcon = () => (
  <svg viewBox="0 0 24 24" width={16} height={16} fill="currentColor" aria-hidden="true">
    <path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z" />
  </svg>
);

const ICONS: Record<ShareTargetId, ReactNode> = {
  whatsapp: <MessageCircle size={18} aria-hidden="true" />,
  facebook: <Facebook size={18} aria-hidden="true" />,
  x: <XIcon />,
  linkedin: <Linkedin size={18} aria-hidden="true" />,
  telegram: <Send size={18} aria-hidden="true" />,
  email: <Mail size={18} aria-hidden="true" />,
};

const ROW =
  "flex min-h-[44px] w-full items-center gap-2.5 rounded-xl px-2.5 text-left text-sm font-semibold text-ink-800 transition-colors hover:bg-paper-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-blue";

/** "Delen" on the event page: the news item as a link to WhatsApp, Facebook, X, Instagram and more. */
export function ShareButton({ title }: { title: string }) {
  const toast = useToast();
  // Only known in the browser: the phone's own share sheet (every app on the device)
  const [native, setNative] = useState(false);
  useEffect(() => setNative(typeof navigator !== "undefined" && typeof navigator.share === "function"), []);

  const pageUrl = () => sharePageUrl(window.location.origin, window.location.pathname);

  const copy = async (message: string) => {
    const copied = await copyText(pageUrl());
    toast(copied ? message : "Kopiëren lukte niet. Kopieer het adres uit de adresbalk.");
    return copied;
  };

  return (
    <Balloon
      label="Delen"
      placement="bottom-end"
      width={248}
      content={(close) => {
        const targets = shareTargets(pageUrl(), title);
        // Instagram takes no link from a website: the link is copied and Instagram opens to paste it
        const instagram = (
          <button
            key="instagram"
            type="button"
            className={ROW}
            onClick={() => {
              void copy("Link gekopieerd. Plak hem in Instagram.");
              window.open("https://www.instagram.com/", "_blank", "noopener,noreferrer");
              close();
            }}
          >
            <Instagram size={18} aria-hidden="true" /> Instagram
          </button>
        );
        const rows = targets.map((target) => (
          <a
            key={target.id}
            href={target.href}
            target={target.id === "email" ? undefined : "_blank"}
            rel="noopener noreferrer"
            className={ROW}
            onClick={close}
          >
            {ICONS[target.id]} {target.label}
          </a>
        ));
        // WhatsApp, Facebook, X, Instagram, then the rest
        rows.splice(3, 0, instagram);
        return (
          <div className="space-y-1">
            <SubHeading className="px-2.5 pb-1">Delen</SubHeading>
            {rows}
            <button
              type="button"
              className={ROW}
              onClick={() => {
                void copy("Link gekopieerd.");
                close();
              }}
            >
              <Link2 size={18} aria-hidden="true" /> Kopieer link
            </button>
            {native ? (
              <button
                type="button"
                className={ROW}
                onClick={() => {
                  close();
                  // Closing the sheet without sharing rejects: nothing to report
                  navigator.share({ title, url: pageUrl() }).catch(() => {});
                }}
              >
                <MoreHorizontal size={18} aria-hidden="true" /> Meer apps
              </button>
            ) : null}
          </div>
        );
      }}
    >
      {({ ref, props }) => (
        <button ref={ref} {...props} type="button" className={PILL}>
          <Share2 size={16} aria-hidden="true" /> Delen
        </button>
      )}
    </Balloon>
  );
}
