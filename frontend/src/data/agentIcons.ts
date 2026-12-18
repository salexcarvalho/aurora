import {
  Crown,
  Eye,
  Target,
  Cpu,
  FlaskConical,
  Megaphone,
  Share2,
  TrendingUp,
  Zap,
  Shield,
  Sparkles,
  BookOpen,
  Lightbulb,
  Bug,
  Send,
  Wrench,
  type LucideIcon,
} from "lucide-react";

// Ícone Lucide por agente (id). Reflete o papel de cada Vingador.
export const AGENT_ICONS: Record<string, LucideIcon> = {
  aurora: Crown,
  "bussola": Eye,
  "atlas": Shield,
  "pilar": Cpu,
  crivo: FlaskConical,
  "farol": Megaphone,
  "eco": Share2,
  cume: Target,
  alicerce: Zap,
  "sentinela": Shield,
  "vigia": Sparkles,
  acervo: BookOpen,
  lume: Lightbulb,
  sonda: Bug,
  orbita: Send,
  "engrenagem": Wrench,
};

export function agentIcon(id: string): LucideIcon {
  return AGENT_ICONS[id] ?? TrendingUp;
}
