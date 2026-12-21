/**
 * Original TruthGuard geometric emblem combining a verification shield and an
 * electric-purple -> neon-green evidence resolution node path.
 */
export function TruthGuardLogo({
  size = "md",
  showTagline = false,
}: {
  size?: "sm" | "md" | "lg";
  showTagline?: boolean;
}) {
  const dims =
    size === "sm"
      ? "h-8 w-8 rounded-lg"
      : size === "lg"
        ? "h-11 w-11 rounded-xl"
        : "h-9 w-9 rounded-lg";
  const iconSize = size === "sm" ? 18 : size === "lg" ? 24 : 20;

  return (
    <div className="inline-flex items-center gap-3 min-w-0">
      <div
        className={`${dims} shrink-0 flex items-center justify-center border border-[#AB6CE8]/45 bg-[#191927] shadow-[0_0_18px_rgba(171,108,232,0.22)]`}
      >
        <svg
          width={iconSize}
          height={iconSize}
          viewBox="0 0 24 24"
          fill="none"
          aria-hidden="true"
        >
          <path
            d="M12 2.5L4.5 5.6V11.8C4.5 16.5 7.7 20.4 12 21.8C16.3 20.4 19.5 16.5 19.5 11.8V5.6L12 2.5Z"
            stroke="#AB6CE8"
            strokeWidth="1.65"
            strokeLinejoin="round"
            fill="#151520"
          />
          <path
            d="M8.5 12.2L11.1 14.7L15.9 9.6"
            stroke="#03FF5A"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <circle cx="8.5" cy="12.2" r="1.15" fill="#B299EB" />
          <circle cx="15.9" cy="9.6" r="1.25" fill="#03FF5A" />
        </svg>
      </div>
      <div className="min-w-0">
        <div
          className={`font-bold tracking-tight text-foreground truncate ${
            size === "lg" ? "text-lg" : "text-sm"
          }`}
        >
          TruthGuard
        </div>
        {showTagline && (
          <div className="text-[11px] text-muted-foreground truncate">
            Trust Every Claim. Verify Every Source.
          </div>
        )}
      </div>
    </div>
  );
}

/**
 * Original abstract document-verification constellation for the landing page.
 * Strictly decorative illustration kept separate from the interactive Graph Explorer.
 */
export function LandingNetworkVisual() {
  return (
    <div className="relative overflow-hidden rounded-xl border border-[#AB6CE8]/30 bg-[#151520] p-4 shadow-[0_12px_32px_rgba(4,5,12,0.45)]">
      <div className="flex items-center justify-between gap-2 pb-2 border-b border-[#AB6CE8]/15">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-[#03FF5A] shadow-[0_0_8px_#03FF5A]" />
          <span className="text-[11px] font-medium tracking-wide text-[#FBF7F6]">
            Verification Signal Topology
          </span>
        </div>
        <span className="text-[10px] font-mono text-[#B299EB]">
          PROVENANCE + TEMPORAL + GRAPH
        </span>
      </div>

      <svg
        viewBox="0 0 640 240"
        className="w-full h-44 sm:h-48 mt-2"
        fill="none"
        role="img"
        aria-label="Abstract document relationship network"
      >
        <defs>
          <filter id="tgHeroGreenGlow" x="-40%" y="-40%" width="180%" height="180%">
            <feGaussianBlur stdDeviation="3" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
          <filter id="tgHeroPurpleGlow" x="-40%" y="-40%" width="180%" height="180%">
            <feGaussianBlur stdDeviation="2.5" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {/* Secondary fine mesh lines */}
        <g stroke="#AB6CE8" strokeWidth="1" strokeOpacity="0.28">
          <line x1="78" y1="62" x2="210" y2="42" />
          <line x1="78" y1="62" x2="188" y2="124" />
          <line x1="78" y1="180" x2="188" y2="124" />
          <line x1="78" y1="180" x2="242" y2="196" />
          <line x1="210" y1="42" x2="348" y2="74" />
          <line x1="242" y1="196" x2="365" y2="176" />
          <line x1="348" y1="74" x2="482" y2="54" />
          <line x1="365" y1="176" x2="495" y2="186" />
          <line x1="482" y1="54" x2="572" y2="118" />
          <line x1="495" y1="186" x2="572" y2="118" />
          <line x1="188" y1="124" x2="348" y2="74" />
          <line x1="188" y1="124" x2="365" y2="176" />
          <line x1="348" y1="74" x2="365" y2="176" />
        </g>

        {/* Selected green resolution paths */}
        <g
          stroke="#03FF5A"
          strokeWidth="1.75"
          strokeOpacity="0.88"
          filter="url(#tgHeroGreenGlow)"
        >
          <path d="M 78 62 L 188 124 L 348 74 L 442 118 L 572 118" />
          <path
            d="M 78 180 L 188 124 L 442 118 L 572 118"
            className="tg-path-flow"
            strokeOpacity="0.72"
          />
        </g>

        {/* Purple & Lavender nodes */}
        <g filter="url(#tgHeroPurpleGlow)">
          <circle cx="210" cy="42" r="5" fill="#191927" stroke="#B299EB" strokeWidth="1.5" />
          <circle cx="242" cy="196" r="5" fill="#191927" stroke="#AB6CE8" strokeWidth="1.5" />
          <circle cx="365" cy="176" r="5.5" fill="#191927" stroke="#AB6CE8" strokeWidth="1.5" />
          <circle cx="482" cy="54" r="5" fill="#191927" stroke="#B299EB" strokeWidth="1.5" />
          <circle cx="495" cy="186" r="5" fill="#191927" stroke="#67B8A1" strokeWidth="1.5" />
        </g>

        {/* Active verified nodes */}
        <g filter="url(#tgHeroGreenGlow)">
          <circle cx="78" cy="62" r="6" fill="#191927" stroke="#AB6CE8" strokeWidth="1.8" />
          <circle cx="78" cy="62" r="2.2" fill="#03FF5A" className="tg-node-pulse" />

          <circle cx="78" cy="180" r="6" fill="#191927" stroke="#AB6CE8" strokeWidth="1.8" />
          <circle cx="78" cy="180" r="2.2" fill="#B299EB" />

          <circle cx="188" cy="124" r="8" fill="#191927" stroke="#03FF5A" strokeWidth="1.8" />
          <circle cx="188" cy="124" r="3" fill="#03FF5A" className="tg-node-pulse" />

          <circle cx="348" cy="74" r="7" fill="#191927" stroke="#AB6CE8" strokeWidth="1.8" />
          <circle cx="348" cy="74" r="2.8" fill="#03FF5A" />

          <circle cx="442" cy="118" r="8.5" fill="#191927" stroke="#67B8A1" strokeWidth="1.8" />
          <circle cx="442" cy="118" r="3.2" fill="#03FF5A" className="tg-node-pulse" />

          <circle cx="572" cy="118" r="9.5" fill="#191927" stroke="#03FF5A" strokeWidth="2.1" />
          <circle cx="572" cy="118" r="4" fill="#03FF5A" className="tg-node-pulse" />
        </g>

        {/* Compact node tags */}
        <g fontFamily="JetBrains Mono, ui-monospace, monospace" fontSize="9.5" fill="#B299EB">
          <text x="48" y="47">POLICY DOC</text>
          <text x="44" y="204">AMENDMENT</text>
          <text x="150" y="106" fill="#FBF7F6">EVIDENCE SPAN</text>
          <text x="308" y="56">SUPERSESSION</text>
          <text x="404" y="148" fill="#67B8A1">GATE CHECK</text>
          <text x="536" y="149" fill="#03FF5A">VERIFIED</text>
        </g>
      </svg>
    </div>
  );
}
