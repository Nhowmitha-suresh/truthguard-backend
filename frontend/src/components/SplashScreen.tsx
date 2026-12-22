import { useEffect, useState } from "react";
import { TruthGuardLogo } from "@/components/LandingNetworkVisual";

interface SplashScreenProps {
  onComplete: () => void;
  durationMs?: number;
}

export function SplashScreen({ onComplete, durationMs = 2200 }: SplashScreenProps) {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const prefersReduced =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    const enterTimer = window.setTimeout(() => setVisible(true), 20);
    const doneTimer = window.setTimeout(
      () => onComplete(),
      prefersReduced ? 200 : durationMs
    );

    return () => {
      window.clearTimeout(enterTimer);
      window.clearTimeout(doneTimer);
    };
  }, [durationMs, onComplete]);

  return (
    <div
      role="status"
      aria-label="Loading TruthGuard"
      className="fixed inset-0 z-50 flex flex-col items-center justify-center bg-[#0A0B14] text-[#FBF7F6] px-6"
    >
      <div
        className={`flex flex-col items-center gap-4 transition-all duration-700 ease-out motion-reduce:transition-none ${
          visible ? "opacity-100 scale-100" : "opacity-0 scale-95"
        }`}
      >
        <div className="rounded-2xl p-4 shadow-[0_0_48px_rgba(171,108,232,0.28)] border border-[#AB6CE8]/30 bg-[#151520]">
          <TruthGuardLogo size="lg" />
        </div>
        <div className="text-center space-y-1">
          <h1 className="text-2xl font-bold tracking-[0.22em] text-[#FBF7F6]">
            TRUTHGUARD
          </h1>
          <p className="text-xs text-[#B299EB]">
            Trust Every Claim. Verify Every Source.
          </p>
        </div>
      </div>
    </div>
  );
}
