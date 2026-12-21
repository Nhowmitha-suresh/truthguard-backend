import React from "react";
import { Clock, GitCompare, ShieldCheck } from "lucide-react";
import { AmbientNetworkBackground } from "@/components/AmbientNetworkBackground";
import { LandingNetworkVisual, TruthGuardLogo } from "@/components/LandingNetworkVisual";

const LANDING_PILLARS = [
  {
    title: "Evidence Provenance",
    detail: "Exact clause & offset anchors with prompt-injection isolation.",
    icon: ShieldCheck,
    accent: "text-[#03FF5A] border-[#03FF5A]/30 bg-[#03FF5A]/10",
  },
  {
    title: "Temporal Lineage",
    detail: "Effective-date supersession & clause-level amendment tracking.",
    icon: Clock,
    accent: "text-[#AB6CE8] border-[#AB6CE8]/35 bg-[#AB6CE8]/15",
  },
  {
    title: "Conflict Detection",
    detail: "Cross-document contradiction verification & deterministic gates.",
    icon: GitCompare,
    accent: "text-[#67B8A1] border-[#67B8A1]/35 bg-[#67B8A1]/15",
  },
];

export function AuthLandingShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="relative min-h-screen overflow-x-hidden bg-background text-foreground flex items-center">
      <AmbientNetworkBackground intensity="hero" />

      <div className="relative z-10 mx-auto w-full max-w-6xl px-5 py-8 lg:py-12">
        <div className="grid items-center gap-8 lg:grid-cols-12 lg:gap-12">
          {/* Left asymmetrical hero column */}
          <div className="lg:col-span-7 space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <TruthGuardLogo size="lg" showTagline />
              <span className="inline-flex items-center gap-2 rounded-full border border-[#AB6CE8]/35 bg-[#191927] px-3 py-1 text-[11px] font-medium text-[#B299EB]">
                <span className="h-1.5 w-1.5 rounded-full bg-[#03FF5A]" />
                Deterministic &amp; Grounded Verification
              </span>
            </div>

            <div className="space-y-3">
              <h1 className="text-3xl sm:text-4xl lg:text-[2.65rem] font-bold tracking-tight leading-[1.12] text-foreground">
                Verify policy truth across{" "}
                <span className="text-[#7E3AF2] dark:text-[#AB6CE8]">amendments</span>,{" "}
                <span className="text-[#059669] dark:text-[#03FF5A]">contracts</span>, and time.
              </h1>
              <p className="max-w-xl text-sm sm:text-base text-muted-foreground leading-relaxed">
                TruthGuard extracts structured claims, maps cross-document contradictions in a
                bitemporal conflict graph, and abstains fail-closed whenever provenance or effective
                dates remain unresolved.
              </p>
            </div>

            <LandingNetworkVisual />

            {/* Floating micro-illustration cards */}
            <div className="grid gap-3 sm:grid-cols-3">
              {LANDING_PILLARS.map((pillar) => {
                const Icon = pillar.icon;
                return (
                  <div
                    key={pillar.title}
                    className="rounded-xl border border-[#AB6CE8]/25 bg-card p-3.5 shadow-[0_8px_24px_rgba(4,5,12,0.3)]"
                  >
                    <div
                      className={`inline-flex h-7 w-7 items-center justify-center rounded-lg border ${pillar.accent} mb-2`}
                    >
                      <Icon className="h-3.5 w-3.5" />
                    </div>
                    <div className="text-xs font-semibold text-foreground">{pillar.title}</div>
                    <p className="mt-1 text-[11px] text-muted-foreground leading-snug">
                      {pillar.detail}
                    </p>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Right compact login / signup floating panel */}
          <div className="lg:col-span-5 flex justify-center lg:justify-end">
            <div className="w-full max-w-md">{children}</div>
          </div>
        </div>
      </div>
    </div>
  );
}
