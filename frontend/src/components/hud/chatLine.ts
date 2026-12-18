export interface ChatLine {
  id: string;
  who: "aurora" | "agent" | "user";
  name?: string;
  text: string;
  url?: string; // se presente, renderiza link clicável abaixo do texto
  time: string;
}
