import type { Metadata } from "next";
import { Suspense } from "react";

import { ExploreScreen, ExploreSkeleton } from "@/components/explore/ExploreScreen";
import { splitLlmSummary, truncate } from "@/lib/explore/summary";
import { getSupabase } from "@/lib/supabase";

interface DetailPageProps {
  params: {
    id: string;
  };
}

export const revalidate = 0;

/** Headline and start of the story for the preview an app shows with a shared link (Delen). */
export async function generateMetadata({ params }: DetailPageProps): Promise<Metadata> {
  const identifier = decodeURIComponent(params.id);
  try {
    const numeric = /^\d+$/.test(identifier);
    const { data } = await getSupabase()
      .from("events")
      .select("id, llm_insights ( summary, generated_at )")
      .eq(numeric ? "id" : "slug", numeric ? Number(identifier) : identifier)
      .order("generated_at", { referencedTable: "llm_insights", ascending: false })
      .limit(1, { referencedTable: "llm_insights" })
      .maybeSingle();
    const insights = (data as { llm_insights?: { summary: string | null }[] } | null)?.llm_insights ?? [];
    const { title, firstParagraph } = splitLlmSummary(insights[0]?.summary);
    if (!title) return {};
    const description = firstParagraph ? truncate(firstParagraph, 200) : undefined;
    return {
      title: `${title} · Pluriformiteit`,
      description,
      openGraph: { title, description, type: "article", siteName: "Pluriformiteit", locale: "nl_NL" },
      twitter: { card: "summary", title, description },
    };
  } catch {
    // The page works without a preview
    return {};
  }
}

export default function EventDetailPage({ params }: DetailPageProps) {
  const eventIdentifier = decodeURIComponent(params.id);
  return (
    <Suspense fallback={<ExploreSkeleton />}>
      <ExploreScreen eventId={eventIdentifier} />
    </Suspense>
  );
}
