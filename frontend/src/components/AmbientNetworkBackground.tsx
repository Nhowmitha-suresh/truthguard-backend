/**
 * Original low-overhead ambient SVG network backdrop matching TruthGuard's
 * dark reference palette (#0A0B14 base, subtle localized #AB6CE8 radial light,
 * fine purple connecting lines, and restrained #03FF5A active trace paths).
 * Strictly decorative and separated from the interactive Knowledge Graph canvas.
 */
export function AmbientNetworkBackground({
  intensity = "subtle",
}: {
  intensity?: "subtle" | "hero";
}) {
  const lineOpacity = intensity === "hero" ? 0.3 : 0.16;
  const nodeOpacity = intensity === "hero" ? 0.72 : 0.42;
  const greenOpacity = intensity === "hero" ? 0.65 : 0.34;

  return (
    <div
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-0 overflow-hidden select-none"
    >
      {/* Solid dark base — no full-page wash */}
      <div className="absolute inset-0 bg-background" />

      {/* Very restrained localized purple radial pools (dark mode only) */}
      <div
        className="hidden dark:block absolute -top-32 left-[-8%] h-[440px] w-[440px] rounded-full"
        style={{
          background:
            "radial-gradient(circle, rgba(171, 108, 232, 0.09) 0%, rgba(171, 108, 232, 0.025) 45%, transparent 72%)",
        }}
      />
      <div
        className="hidden dark:block absolute bottom-[-140px] right-[4%] h-[380px] w-[380px] rounded-full"
        style={{
          background:
            "radial-gradient(circle, rgba(3, 255, 90, 0.045) 0%, rgba(171, 108, 232, 0.04) 42%, transparent 74%)",
        }}
      />

      {/* Geometric SVG network constellation */}
      <svg
        className="hidden dark:block h-full w-full"
        viewBox="0 0 1440 900"
        preserveAspectRatio="xMidYMid slice"
        fill="none"
      >
        <defs>
          <filter id="tgSoftPurpleGlow" x="-40%" y="-40%" width="180%" height="180%">
            <feGaussianBlur stdDeviation="2.5" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
          <filter id="tgSoftGreenGlow" x="-40%" y="-40%" width="180%" height="180%">
            <feGaussianBlur stdDeviation="3" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {/* Fine purple structural lines */}
        <g stroke="#AB6CE8" strokeWidth="0.85" strokeOpacity={lineOpacity}>
          <line x1="90" y1="150" x2="265" y2="215" />
          <line x1="265" y1="215" x2="430" y2="120" />
          <line x1="265" y1="215" x2="310" y2="390" />
          <line x1="90" y1="150" x2="145" y2="410" />
          <line x1="145" y1="410" x2="310" y2="390" />
          <line x1="310" y1="390" x2="540" y2="470" />
          <line x1="145" y1="410" x2="210" y2="680" />
          <line x1="210" y1="680" x2="470" y2="740" />
          <line x1="470" y1="740" x2="540" y2="470" />

          <line x1="980" y1="125" x2="1175" y2="205" />
          <line x1="1175" y1="205" x2="1340" y2="140" />
          <line x1="1175" y1="205" x2="1245" y2="415" />
          <line x1="1245" y1="415" x2="1055" y2="520" />
          <line x1="1055" y1="520" x2="1260" y2="710" />
          <line x1="1260" y1="710" x2="1370" y2="575" />
          <line x1="1245" y1="415" x2="1370" y2="575" />
        </g>

        {/* Subtle active green verification paths */}
        <g
          stroke="#03FF5A"
          strokeWidth="1.15"
          strokeOpacity={greenOpacity}
          filter="url(#tgSoftGreenGlow)"
        >
          <path d="M 90 150 L 265 215 L 310 390 L 540 470" className="tg-path-flow" />
          <path d="M 980 125 L 1175 205 L 1245 415 L 1055 520" className="tg-path-flow" />
        </g>

        {/* Purple / Lavender nodes */}
        <g fill="#AB6CE8" fillOpacity={nodeOpacity} filter="url(#tgSoftPurpleGlow)">
          <circle cx="430" cy="120" r="2.5" />
          <circle cx="145" cy="410" r="3" />
          <circle cx="210" cy="680" r="2.5" />
          <circle cx="470" cy="740" r="3" className="tg-node-pulse" />
          <circle cx="1340" cy="140" r="2.5" />
          <circle cx="1260" cy="710" r="3" />
          <circle cx="1370" cy="575" r="2.5" />
        </g>

        {/* Lavender secondary anchor rings */}
        <g stroke="#B299EB" strokeOpacity={nodeOpacity * 0.65} strokeWidth="1">
          <circle cx="265" cy="215" r="6" />
          <circle cx="1175" cy="205" r="6" />
          <circle cx="1245" cy="415" r="5.5" />
        </g>

        {/* Highlighted green signal nodes */}
        <g fill="#03FF5A" fillOpacity={greenOpacity + 0.12} filter="url(#tgSoftGreenGlow)">
          <circle cx="90" cy="150" r="3" className="tg-node-pulse" />
          <circle cx="265" cy="215" r="3.2" />
          <circle cx="310" cy="390" r="2.8" />
          <circle cx="540" cy="470" r="3.2" className="tg-node-pulse" />
          <circle cx="980" cy="125" r="3" />
          <circle cx="1175" cy="205" r="3.2" />
          <circle cx="1055" cy="520" r="3" className="tg-node-pulse" />
        </g>
      </svg>
    </div>
  );
}
