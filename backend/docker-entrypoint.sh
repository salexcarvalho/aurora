#!/usr/bin/env bash
set -e

# STT na GPU: as libs CUDA vêm de wheels pip (INSTALL_STT_GPU=true) e o ctranslate2
# as procura via LD_LIBRARY_PATH. Sem a imagem GPU os diretórios não existem e nada muda.
SITE_PACKAGES="$(python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
for lib in cublas cudnn; do
  if [ -d "$SITE_PACKAGES/nvidia/$lib/lib" ]; then
    export LD_LIBRARY_PATH="$SITE_PACKAGES/nvidia/$lib/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  fi
done

echo "[entrypoint] aguardando o banco…"
python - <<'PY'
import asyncio, os, sys
import asyncpg

url = os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://")

async def wait():
    for i in range(30):
        try:
            conn = await asyncpg.connect(url)
            await conn.close()
            print("[entrypoint] banco disponível")
            return
        except Exception as e:
            print(f"[entrypoint] tentativa {i+1}: {e}")
            await asyncio.sleep(2)
    sys.exit("[entrypoint] banco não respondeu a tempo")

asyncio.run(wait())
PY

echo "[entrypoint] aplicando migrations…"
alembic upgrade head

echo "[entrypoint] seed…"
python -m app.seed.seed

echo "[entrypoint] iniciando API na porta 8091…"
exec uvicorn app.main:app --host 0.0.0.0 --port 8091
