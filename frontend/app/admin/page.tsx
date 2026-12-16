"use client";

import Link from "next/link";
import { ChevronRight, SlidersHorizontal } from "lucide-react";

import { AccessCodeForm } from "@/components/admin/AccessCodeForm";
import { AiUsage } from "@/components/admin/AiUsage";
import { ConflictSources } from "@/components/admin/ConflictSources";
import { PauseSwitch } from "@/components/admin/PauseSwitch";
import { ReportedShared } from "@/components/admin/ReportedShared";
import { SettingsPanel } from "@/components/admin/SettingsPanel";
import { SourceList } from "@/components/admin/SourceList";
import { SourceSuggestions } from "@/components/admin/SourceSuggestions";
import { AdminHeader } from "@/components/admin/ui";

export default function AdminPage() {
  return (
    <div className="mx-auto max-w-5xl space-y-6 pb-16">
      <AdminHeader back={{ href: "/", label: "Nieuws" }} title="Beheer" subtitle="Instellingen, bronnen, toegang en wat lezers meldden" />

      <SettingsPanel
        slots={{
          nieuws: <PauseSwitch />,
          items: <ConflictSources />,
          lezers: (
            <div className="space-y-4">
              <AccessCodeForm />
              <SourceSuggestions />
              <ReportedShared />
            </div>
          ),
        }}
        after={
          <>
            <AiUsage />

            <Link
              href="/admin/llm-config"
              className="group flex items-center gap-4 rounded-2xl border border-paper-300 bg-paper-50 p-5 transition-colors hover:bg-paper-100"
            >
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-paper-100 text-ink-700">
                <SlidersHorizontal size={18} aria-hidden="true" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block font-serif text-lg font-bold text-ink-900">LLM-configuratie</span>
                <span className="block text-sm text-ink-500">De prompts en alle ruwe waarden</span>
              </span>
              <ChevronRight size={20} className="shrink-0 text-ink-400 transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
            </Link>

            <SourceList />
          </>
        }
      />
    </div>
  );
}
