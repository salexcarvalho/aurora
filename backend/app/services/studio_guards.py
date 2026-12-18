"""Estúdio de Prompt: guardas de concorrência em memória (processo único, como o resto do estúdio).

- `key_lock(key)`: serializa trabalho por chave (ex.: lançamento da mesma sessão). O dicionário só guarda a chave
  enquanto há alguém usando ou esperando, então não cresce com o tempo.
- `StreamSlots`: contador de streams SSE abertos por usuário, com liberação idempotente (chamar duas vezes não
  libera duas).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

_locks: dict[str, tuple[asyncio.Lock, int]] = {}


@asynccontextmanager
async def key_lock(key: str) -> AsyncIterator[None]:
    """Exclusão mútua por chave. Quem chega depois espera o primeiro terminar e então revalida o estado."""
    lock, users = _locks.get(key) or (asyncio.Lock(), 0)
    _locks[key] = (lock, users + 1)
    try:
        async with lock:
            yield
    finally:
        lock, users = _locks[key]
        if users <= 1:
            del _locks[key]
        else:
            _locks[key] = (lock, users - 1)


def active_lock_keys() -> int:
    """Quantidade de chaves com lock vivo (usado nos testes para provar a limpeza)."""
    return len(_locks)


class StreamSlots:
    """Contador de conexões simultâneas por usuário."""

    def __init__(self) -> None:
        self._open: dict[str, int] = {}

    def acquire(self, user_id: str, limit: int) -> Callable[[], None] | None:
        """Reserva uma vaga e devolve o `release` (idempotente); `None` se o usuário já está no limite."""
        current = self._open.get(user_id, 0)
        if current >= limit:
            return None
        self._open[user_id] = current + 1
        released = False

        def release() -> None:
            nonlocal released
            if released:
                return
            released = True
            remaining = self._open.get(user_id, 1) - 1
            if remaining > 0:
                self._open[user_id] = remaining
            else:
                self._open.pop(user_id, None)

        return release

    def count(self, user_id: str) -> int:
        return self._open.get(user_id, 0)


sse_slots = StreamSlots()
