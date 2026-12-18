import "@testing-library/jest-dom/vitest";

// O Node 24+ expõe um `localStorage` experimental no escopo global. Sem
// `--localstorage-file` válido ele lança ao ser acessado (ou fica sem os métodos
// de Storage), e isso vaza para o jsdom conforme o ambiente/ordem de execução,
// quebrando qualquer módulo que toque no storage durante o import. Aqui
// garantimos um Storage em memória sempre que o nativo não for utilizável.
function criarStorageEmMemoria(): Storage {
  const dados = new Map<string, string>();
  return {
    get length() {
      return dados.size;
    },
    clear: () => dados.clear(),
    getItem: (chave) => dados.get(String(chave)) ?? null,
    key: (indice) => Array.from(dados.keys())[indice] ?? null,
    removeItem: (chave) => {
      dados.delete(String(chave));
    },
    setItem: (chave, valor) => {
      dados.set(String(chave), String(valor));
    },
  };
}

function storageUtilizavel(nome: "localStorage" | "sessionStorage"): boolean {
  try {
    const storage = globalThis[nome];
    const sonda = "__aurora_sonda__";
    storage.setItem(sonda, "1");
    storage.removeItem(sonda);
    return true;
  } catch {
    return false;
  }
}

for (const nome of ["localStorage", "sessionStorage"] as const) {
  if (storageUtilizavel(nome)) continue;
  const storage = criarStorageEmMemoria();
  for (const alvo of [globalThis, globalThis.window]) {
    Object.defineProperty(alvo, nome, { configurable: true, value: storage });
  }
}
