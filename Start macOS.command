#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if command -v python3 >/dev/null 2>&1; then
    PY=python3
elif command -v python >/dev/null 2>&1; then
    PY=python
else
    echo "Python 3 nao encontrado."
    echo "Instale via Homebrew (brew install python) ou https://www.python.org/downloads/"
    read -r -p "Pressione Enter para sair..."
    exit 1
fi

echo "Iniciando Magic Trackpad Gestures..."
echo "Dica: permita Acessibilidade para o Terminal/Python em Ajustes do Sistema -> Privacidade e Seguranca."
exec "$PY" server.py
