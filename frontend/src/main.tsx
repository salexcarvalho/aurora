import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "react-router-dom";
import { MotionConfig } from "framer-motion";
import { router } from "./router";
import { AuthProvider } from "./lib/auth";
import { BRAND } from "./config/brand";
import "./index.css";

document.title = BRAND.appName;

// Após um redeploy, os chunks lazy antigos somem do nginx e a navegação da SPA
// aberta falha com "Failed to fetch dynamically imported module" (tela de erro
// crua do router). O Vite emite `vite:preloadError` nesse caso: recarregamos a
// página uma vez para buscar o index novo. O guard por sessionStorage evita
// loop se o servidor estiver de fato fora do ar.
window.addEventListener("vite:preloadError", (event) => {
  const marker = "aurora:chunk-reload";
  try {
    if (sessionStorage.getItem(marker)) return;
    sessionStorage.setItem(marker, String(Date.now()));
  } catch {
    // sessionStorage indisponível: recarrega mesmo assim, sem guard.
  }
  event.preventDefault();
  window.location.reload();
});
try {
  // Chegou aqui com a página sã: libera o guard para o próximo deploy.
  sessionStorage.removeItem("aurora:chunk-reload");
} catch {
  /* ignorável */
}

// O Vite injeta o CSS compilado depois dos links do HTML. Reparente a camada
// visual para o fim do <head> para que ela preserve o contrato de cascade.
const designLayer = document.getElementById("design-layer");
if (designLayer) document.head.appendChild(designLayer);

const queryClient = new QueryClient({
  defaultOptions: { queries: { refetchOnWindowFocus: false } },
});

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <MotionConfig reducedMotion="user">
        <AuthProvider>
          <RouterProvider router={router} />
        </AuthProvider>
      </MotionConfig>
    </QueryClientProvider>
  </React.StrictMode>
);
