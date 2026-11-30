from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from .config import CHAVE_ARQUIVO

SEGREDOS = {
    "senha",
    "password",
    "token",
    "secret",
    "api_key",
    "apikey",
    "client_secret",
    "private_key",
    "access_token",
    "refresh_token",
    "webhook_url",
    "authorization",
    "headers",
}


def _chave() -> bytes:
    chave_env = os.getenv("CAPIVARA_CLOUD_KEY")
    if chave_env:
        return chave_env.encode()
    if CHAVE_ARQUIVO.exists():
        return CHAVE_ARQUIVO.read_bytes().strip()
    chave = Fernet.generate_key()
    CHAVE_ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
    CHAVE_ARQUIVO.write_bytes(chave)
    os.chmod(CHAVE_ARQUIVO, 0o600)
    return chave


def _fernet() -> Fernet:
    return Fernet(_chave())


def cifrar(dados: dict[str, Any]) -> str:
    bruto = json.dumps(dados, ensure_ascii=False, separators=(",", ":")).encode()
    return _fernet().encrypt(bruto).decode()


def decifrar(token: str) -> dict[str, Any]:
    try:
        bruto = _fernet().decrypt(token.encode())
    except (InvalidToken, ValueError) as exc:
        raise ValueError("Credencial ilegível. Verifique a chave local.") from exc
    return json.loads(bruto.decode())


def mascarar(dados: dict[str, Any]) -> dict[str, Any]:
    mascarado: dict[str, Any] = {}
    for chave, valor in dados.items():
        if chave.lower() in SEGREDOS and valor:
            mascarado[chave] = "••••••••"
        elif isinstance(valor, dict):
            mascarado[chave] = mascarar(valor)
        else:
            mascarado[chave] = valor
    return mascarado


_ALGORITMO_SENHA = "pbkdf2_sha256"
_ITERACOES_SENHA = 200_000


def hash_senha(senha: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", senha.encode("utf-8"), salt, _ITERACOES_SENHA
    )
    return f"{_ALGORITMO_SENHA}${_ITERACOES_SENHA}${salt.hex()}${digest.hex()}"


def conferir_senha(senha: str, hash_guardado: str | None) -> bool:
    if not hash_guardado:
        return False
    partes = hash_guardado.split("$")
    if len(partes) != 4 or partes[0] != _ALGORITMO_SENHA:
        return False
    try:
        iteracoes = int(partes[1])
        salt = bytes.fromhex(partes[2])
        esperado = bytes.fromhex(partes[3])
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), salt, iteracoes)
    return hmac.compare_digest(digest, esperado)


def gerar_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def token_confere(token: str | None, hash_guardado: str | None) -> bool:
    if not token or not hash_guardado:
        return False
    return hmac.compare_digest(hash_token(token), hash_guardado)
