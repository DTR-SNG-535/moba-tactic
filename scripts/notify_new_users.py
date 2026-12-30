"""Notifica al administrador en Discord cada vez que se vincula un nuevo usuario con ID `MT-`.

Lee `public.user_profiles` con `is_linked=true` usando `SUPABASE_SERVICE_ROLE_KEY`
(solo en GitHub Actions; nunca en el cliente móvil/desktop), persiste los IDs ya
notificados en `data/notified_users.json` y envía un resumen limpio a `DISCORD_WEBHOOK_URL`.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "data" / "notified_users.json"


def _load_state() -> set[str]:
    if not STATE_PATH.is_file():
        return set()
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("notified_user_ids"), list):
            return {str(x) for x in data["notified_user_ids"] if x}
    except Exception:
        pass
    return set()


def _save_state(ids: set[str]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "total_notified": len(ids),
        "notified_user_ids": sorted(ids),
    }
    STATE_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _http_get_json(url: str, headers: dict[str, str]) -> list[dict]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw) if raw.strip() else []
        return data if isinstance(data, list) else []


def _post_discord(webhook_url: str, content: str) -> None:
    body = json.dumps({"content": content[:1950]}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "MOBA-TACTIC-Registry/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        resp.read()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    supa_url = (os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")
    service_key = (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    webhook = (os.environ.get("DISCORD_WEBHOOK_URL") or "").strip()

    if not supa_url or not service_key:
        print("SUPABASE_URL o SUPABASE_SERVICE_ROLE_KEY ausente; omitiendo reporte de usuarios.")
        return 0

    query_url = (
        f"{supa_url}/rest/v1/user_profiles"
        "?select=user_id,public_id,display_name,provider,email,created_at"
        "&is_linked=eq.true&order=created_at.asc&limit=500"
    )
    headers = {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
        "Accept": "application/json",
    }
    try:
        rows = _http_get_json(query_url, headers)
    except urllib.error.HTTPError as exc:
        print(f"Error consultando user_profiles: HTTP {exc.code}", file=sys.stderr)
        return 0
    except Exception as exc:
        print(f"Error consultando user_profiles: {exc}", file=sys.stderr)
        return 0

    notified = _load_state()
    new_users = [r for r in rows if str(r.get("user_id") or "") and str(r.get("user_id")) not in notified]
    print(f"Vinculados totales={len(rows)} nuevos={len(new_users)}")
    if not new_users:
        return 0

    lines = [f"**Nuevos usuarios vinculados en MOBA TACTIC ({len(new_users)})** · Total: {len(rows)}"]
    for u in new_users[:20]:
        pid = str(u.get("public_id") or "sin-ID")
        name = str(u.get("display_name") or "Jugador")
        prov = str(u.get("provider") or "email").upper()
        email = str(u.get("email") or "sin-correo")
        created = str(u.get("created_at") or "")[:16].replace("T", " ")
        lines.append(f"- `{pid}` · **{name}** · {prov} · `{email}` · {created} UTC")
    if len(new_users) > 20:
        lines.append(f"… y {len(new_users) - 20} usuario(s) más en `user_profiles`.")
    msg = "\n".join(lines)

    if args.dry_run or not webhook:
        print(msg)
        if not webhook:
            print("DISCORD_WEBHOOK_URL no configurado; no se actualizó estado.")
        return 0

    try:
        _post_discord(webhook, msg)
    except Exception as exc:
        print(f"Error enviando webhook Discord: {exc}", file=sys.stderr)
        return 0

    for u in new_users:
        notified.add(str(u["user_id"]))
    _save_state(notified)
    print(f"Notificados {len(new_users)} usuario(s) y guardado {STATE_PATH.name}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
