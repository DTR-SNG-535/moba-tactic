"""Monitor automático de parches MLBB y estado de mobatactic.com con alertas a Discord.

Uso:
  python scripts/monitor_mlbb_patches.py            # Verifica y avisa si hay novedades o fallos
  python scripts/monitor_mlbb_patches.py --dry-run  # Solo imprime en consola, sin enviar ni guardar
  python scripts/monitor_mlbb_patches.py --test-alert  # Envía un mensaje de prueba al webhook
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "data" / "monitor_state.json"

FANDOM_API_URL = (
    "https://mobile-legends.fandom.com/api.php"
    "?action=query&list=categorymembers&cmtitle=Category:Patch_Notes"
    "&cmsort=timestamp&cmdir=desc&cmlimit=15&format=json"
)
CDN_MANIFEST_URL = "https://cdn.mobatactic.com/data/content_manifest.json"
WEB_HOME_URL = "https://mobatactic.com/"
CDN_APK_URL = "https://cdn.mobatactic.com/releases/MOBA-TACTIC-latest.apk"

_PATCH_RE = re.compile(r"(\d+\.\d+\.\d+[a-zA-Z]?)")
_VER_TUPLE_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)([a-zA-Z]*)")
_USER_AGENT = "MOBA-TACTIC-PatchMonitor/1.0 (+https://mobatactic.com)"


def parse_ver(label: str) -> tuple[int, int, int, str]:
    m = _VER_TUPLE_RE.search(str(label or ""))
    if not m:
        return (0, 0, 0, "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4).lower())


def load_state() -> dict:
    if not STATE_FILE.is_file():
        return {"last_seen_patch": "0.0.0", "last_seen_page_title": "", "checked_at": ""}
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"last_seen_patch": "0.0.0", "last_seen_page_title": "", "checked_at": ""}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def fetch_latest_patch_note(timeout_s: float = 15.0) -> tuple[str, str, str] | None:
    """Devuelve (patch_version, page_title, page_url) más reciente en Fandom Wiki."""
    req = urllib.request.Request(FANDOM_API_URL, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    members = data.get("query", {}).get("categorymembers", [])
    best: tuple[tuple[int, int, int, str], str, str, str] | None = None
    for item in members:
        title = str(item.get("title") or "")
        low = title.lower()
        # Evita confundir notas del Advance Server con el parche oficial.
        if "advance" in low or "original server" not in low and "patch notes" not in low:
            continue
        m = _PATCH_RE.search(title)
        if not m:
            continue
        ver_str = m.group(1)
        vt = parse_ver(ver_str)
        url = "https://mobile-legends.fandom.com/wiki/" + title.replace(" ", "_")
        if best is None or vt > best[0]:
            best = (vt, ver_str, title, url)
    if best is None:
        return None
    return best[1], best[2], best[3]


def check_url_head(url: str, timeout_s: float = 10.0) -> tuple[bool, int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT}, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return True, int(getattr(resp, "status", 200)), resp.headers.get("Content-Length", "")
    except urllib.error.HTTPError as exc:
        return False, exc.code, ""
    except Exception as exc:
        return False, 0, str(exc)


def fetch_cdn_manifest(timeout_s: float = 10.0) -> dict | None:
    req = urllib.request.Request(CDN_MANIFEST_URL, headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return None


def send_discord_webhook(webhook_url: str, embeds: list[dict], content: str = "") -> None:
    payload: dict = {"username": "MOBA TACTIC Monitor", "embeds": embeds}
    if content:
        payload["content"] = content
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": _USER_AGENT,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15.0) as resp:
        _ = resp.read()


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitor de parches MLBB y estado de MOBA TACTIC")
    parser.add_argument("--dry-run", action="store_true", help="No envía webhook ni modifica estado")
    parser.add_argument("--test-alert", action="store_true", help="Envía una alerta de prueba a Discord")
    args = parser.parse_args()

    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if args.test_alert:
        if not webhook_url:
            print("Falta la variable DISCORD_WEBHOOK_URL.")
            return 1
        send_discord_webhook(
            webhook_url,
            embeds=[
                {
                    "title": "✅ Alerta de prueba · MOBA TACTIC",
                    "description": "Tu canal de Discord ya está conectado al monitor automático de parches y estado de **mobatactic.com**.",
                    "color": 0x34D399,
                    "timestamp": now_iso,
                }
            ],
        )
        print("Alerta de prueba enviada a Discord.")
        return 0

    state = load_state()
    prev_ver = parse_ver(state.get("last_seen_patch", "0.0.0"))
    embeds: list[dict] = []
    state_changed = False

    # 1. Revisar nuevo parche oficial en Fandom Wiki API
    try:
        latest = fetch_latest_patch_note()
    except Exception as exc:
        latest = None
        print(f"[WARN] Error consultando Fandom API: {exc}")

    if latest is not None:
        patch_str, page_title, page_url = latest
        print(f"Último parche detectado en Wiki: {patch_str} ({page_title}) | previo: {state.get('last_seen_patch')}")
        if parse_ver(patch_str) > prev_ver:
            embeds.append(
                {
                    "title": f"🚨 Nuevo parche oficial de MLBB detectado: {patch_str}",
                    "description": (
                        f"Se publicó **{page_title}**.\n\n"
                        "Revisa si ya salió en el servidor oficial (no Advance Server) "
                        "y actualiza `hero_balances.json`, `news.json` y `tools/upload_ota_data.ps1` "
                        "para publicarlo **sin recompilar el APK**."
                    ),
                    "url": page_url,
                    "color": 0xF5C451,
                    "timestamp": now_iso,
                }
            )
            state["last_seen_patch"] = patch_str
            state["last_seen_page_title"] = page_title
            state_changed = True
    else:
        print("No se obtuvo información de parche en esta ejecución.")

    # 2. Revisar salud de web, manifest OTA y APK en cdn.mobatactic.com
    web_ok, web_status, _ = check_url_head(WEB_HOME_URL)
    apk_ok, apk_status, apk_len = check_url_head(CDN_APK_URL)
    manifest = fetch_cdn_manifest()
    print(f"Salud: web={web_status} apk={apk_status} ({apk_len} B) manifest_patch={(manifest or {}).get('patch')}")

    issues: list[str] = []
    if not web_ok:
        issues.append(f"- `mobatactic.com` respondió `{web_status}`")
    if not apk_ok:
        issues.append(f"- `cdn.mobatactic.com/releases/MOBA-TACTIC-latest.apk` respondió `{apk_status}`")
    if manifest is None:
        issues.append("- `cdn.mobatactic.com/data/content_manifest.json` no se pudo leer")

    if issues:
        embeds.append(
            {
                "title": "⚠️ Problema detectado en mobatactic.com / CDN",
                "description": "\n".join(issues),
                "color": 0xFB7185,
                "timestamp": now_iso,
            }
        )

    state["checked_at"] = now_iso

    if args.dry_run:
        print(f"[DRY-RUN] Embeds generados: {len(embeds)}")
        if embeds:
            print(json.dumps(embeds, ensure_ascii=False, indent=2))
        return 0

    if embeds and webhook_url:
        send_discord_webhook(webhook_url, embeds=embeds)
        print(f"Enviadas {len(embeds)} alerta(s) a Discord.")
    elif embeds and not webhook_url:
        print("Hay alertas pendientes pero DISCORD_WEBHOOK_URL no está configurado.")

    if state_changed:
        save_state(state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
