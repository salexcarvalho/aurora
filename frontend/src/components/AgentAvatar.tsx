import { agentTheme } from "../data/agentColors";

export function AgentAvatar({
  name,
  color,
  size = 40,
  pulsing = false,
}: {
  name: string;
  color: string;
  size?: number;
  pulsing?: boolean;
}) {
  const theme = agentTheme(color);
  const initials = name
    .replace(/[^\p{L}\s-]/gu, "")
    .split(/[\s-]+/)
    .map((p) => p[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
  return (
    <div
      style={{ width: size, height: size }}
      className={`rounded-xl bg-gradient-to-br ${theme.gradient} ring-2 ${theme.ring} flex items-center justify-center font-bold text-white shadow-glow ${
        pulsing ? "animate-pulseGlow" : ""
      }`}
    >
      {initials}
    </div>
  );
}
