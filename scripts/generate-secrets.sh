#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$ROOT/.env"
OUTPUT="$ROOT/Config/Secrets.xcconfig"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "Falta .env en la raíz. Copia las variables de la tabla del README (YOUTUBE_DATA_KEY es obligatoria)." >&2
  exit 1
fi

python3 - "$ENV_FILE" "$OUTPUT" <<'PY'
from pathlib import Path
import os
import re
import sys
from urllib.parse import urlsplit

env_path = Path(sys.argv[1])
output_path = Path(sys.argv[2])
requested = {
    "YOUTUBE_DATA_KEY",
    "AUDIO_RESOLVER_BASE_URL",
    "DIEGOMUSIC_API_TOKEN",
    "AUDIO_RESOLVER_API_TOKEN",  # alias antiguo de DIEGOMUSIC_API_TOKEN
}
values: dict[str, str] = {}

for raw_line in env_path.read_text(encoding="utf-8").splitlines():
    line = raw_line.strip()
    if not line or line.startswith("#"):
        continue
    if line.startswith("export "):
        line = line[7:].lstrip()
    match = re.match(r"^([A-Z0-9_]+)\s*=\s*(.*)$", line)
    if not match or match.group(1) not in requested:
        continue
    candidate = match.group(2).strip()
    if len(candidate) >= 2 and candidate[0] == candidate[-1] and candidate[0] in "\"'":
        candidate = candidate[1:-1]
    values[match.group(1)] = candidate

legacy_token = values.pop("AUDIO_RESOLVER_API_TOKEN", "")
if legacy_token:
    if values.get("DIEGOMUSIC_API_TOKEN"):
        print("Aviso: .env define DIEGOMUSIC_API_TOKEN y el alias antiguo AUDIO_RESOLVER_API_TOKEN; se usa DIEGOMUSIC_API_TOKEN. Borra el alias.", file=sys.stderr)
    else:
        print("Aviso: AUDIO_RESOLVER_API_TOKEN está obsoleta; renómbrala a DIEGOMUSIC_API_TOKEN en .env.", file=sys.stderr)
        values["DIEGOMUSIC_API_TOKEN"] = legacy_token

for name, value in values.items():
    if value.startswith(("REEMPLAZAR", "TU_", "EL_MISMO")) or "$(" in value:
        print(f"{name} conserva un valor de ejemplo en .env; sustitúyelo por el real.", file=sys.stderr)
        raise SystemExit(1)

key = values.get("YOUTUBE_DATA_KEY", "")
if not key:
    print("YOUTUBE_DATA_KEY es obligatoria y falta o está vacía en .env (sin ella no hay búsqueda ni catálogo).", file=sys.stderr)
    raise SystemExit(1)
if not re.fullmatch(r"[A-Za-z0-9_,\s-]+", key):
    print("YOUTUBE_DATA_KEY contiene caracteres no válidos para xcconfig.", file=sys.stderr)
    raise SystemExit(1)

base_url = values.get("AUDIO_RESOLVER_BASE_URL", "")
token = values.get("DIEGOMUSIC_API_TOKEN", "")
# Sin el resolutor la app no puede iniciar sesión ni reproducir: el par es obligatorio.
for name, value in (("AUDIO_RESOLVER_BASE_URL", base_url), ("DIEGOMUSIC_API_TOKEN", token)):
    if not value:
        print(f"{name} es obligatoria y falta o está vacía en .env (sin ella no hay inicio de sesión ni audio).", file=sys.stderr)
        raise SystemExit(1)

parsed = urlsplit(base_url)
if re.search(r"[\s$]", base_url):
    print("AUDIO_RESOLVER_BASE_URL contiene caracteres no válidos para xcconfig.", file=sys.stderr)
    raise SystemExit(1)
if parsed.scheme != "https" or not parsed.netloc or parsed.query or parsed.fragment:
    print("AUDIO_RESOLVER_BASE_URL debe ser HTTPS y no incluir query ni fragmento.", file=sys.stderr)
    raise SystemExit(1)
base_url = base_url.rstrip("/")

if (len(token) < 32 or not re.fullmatch(r"[A-Za-z0-9._~-]+", token)):
    print("DIEGOMUSIC_API_TOKEN debe tener 32 caracteres o más de [A-Za-z0-9._~-] (openssl rand -hex 32).", file=sys.stderr)
    raise SystemExit(1)

for name, value in values.items():
    if any(character in value for character in "\r\n"):
        print(f"{name} contiene caracteres no válidos.", file=sys.stderr)
        raise SystemExit(1)

# En xcconfig, // inicia un comentario. $() conserva las dos barras al expandir.
escaped_base_url = base_url.replace("://", ":/$()/")
content = (
    "// Generado localmente por scripts/generate-secrets.sh. No versionar.\n"
    f"YOUTUBE_DATA_KEY = {key}\n"
    f"AUDIO_RESOLVER_BASE_URL = {escaped_base_url}\n"
    f"DIEGOMUSIC_API_TOKEN = {token}\n"
)

output_path.parent.mkdir(parents=True, exist_ok=True)
temporary = output_path.with_suffix(".xcconfig.tmp")
temporary.write_text(content, encoding="utf-8")
os.chmod(temporary, 0o600)
temporary.replace(output_path)
PY

echo "Configuración local generada sin mostrar credenciales."
