"""Kavo · Bot curador de noticias, videos e imágenes para MOBACHAT (Foro de MOBA TACTIC).

Fuentes verificadas (sin scraping agresivo ni API keys obligatorias):
  1. RSS oficial YouTube · Mobile Legends: Bang Bang (UCqmld-BIYME2i_ooRTo1EOg)
  2. RSS oficial YouTube · MLBB eSports (UCMncR-XXNXhMyJELEgCrHlg)
  3. API oficial de MediaWiki · Patch Notes en Fandom (filtra Advance Server)
  4. Artículos e imágenes web de GamingonPhone MLBB (RSS + `og:image` + banners CDN)
  5. Noticias curadas en `data/news.json` (opcional, con banners CDN automáticos)

Seguridad y transparencia:
  - Identidad clara de bot: `Kavo · Radar MLBB` (`@kavo`).
  - No descarga ni resube videos con derechos de autor: usa `youtube_id` (embed oficial).
  - Deduplica contra `forum_posts` en vivo y contra `data/kavo_bot_state.json`.
  - Límite antispam por defecto: máx. 2 publicaciones por ejecución.
  - Redacción opcional con Gemini (`GEMINI_API_KEY`, Interactions REST `gemini-3.5-flash-lite`);
    sin clave usa plantilla limpia en español sin inventar datos.
  - `SUPABASE_SERVICE_ROLE_KEY` se lee SOLO de variables de entorno (GitHub Secrets);
    jamás debe ir en código ni en el APK.

Uso:
  python scripts/kavo_forum_bot.py --dry-run --max-posts 4
  python scripts/kavo_forum_bot.py --publish --max-posts 2
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import html
import json
import os
from pathlib import Path
import re
import ssl
import sys
from typing import Any
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "data" / "kavo_bot_state.json"
NEWS_FILE = ROOT / "data" / "news.json"
TIKTOK_QUEUE_FILE = ROOT / "data" / "tiktok_queue.json"
TIKTOK_ID_RE = re.compile(r"^\d{15,22}$")
TIKTOK_URL_PATTERNS = (
    re.compile(r"tiktok\.com/@[^/?#]+/video/(\d{15,22})"),
    re.compile(r"tiktok\.com/(?:v|embed(?:/v2)?|player/v1)/(\d{15,22})"),
    re.compile(r"tiktok\.com/.*?/video/(\d{15,22})"),
)

DEFAULT_SUPABASE_URL = "https://gepaqivrewsylvjxmxtd.supabase.co"
DEFAULT_SUPABASE_PUBLIC_KEY = "sb_publishable_yNgfySm04RfQuUzrilk7Mw_96WNGE7S"

KAVO_AUTHOR_NAME = "Kavo · Radar MLBB"
KAVO_HANDLE = "@kavo"
KAVO_AVATAR_COLOR = "#38BDF8"
CDN_HERO_BANNERS_BASE = "https://cdn.mobatactic.com/assets/heroes"
WEB_PACK_FILE = ROOT / "data" / "web_pack.json"
HERO_BALANCES_FILE = ROOT / "data" / "hero_balances.json"
DAILY_DRAFTS_FILE = ROOT / "data" / "daily_drafts.json"
ARTICLE_FEEDS: tuple[tuple[str, str], ...] = (
    ("https://gamingonphone.com/tag/mobile-legends/feed/", "GamingonPhone"),
)

YOUTUBE_FEEDS: tuple[tuple[str, str, str, str], ...] = (
    # Foco principal: Latinoamérica / habla hispana (evita duplicados EN+ES del mismo video oficial)
    (
        "UCpmG0gEnkVPx8-JhYRrDmbg",
        "Mobile Legends: Bang Bang Español",
        "mlbb_latam",
        "es",
    ),
    (
        "UCJHgtiy9GIvrQYoeWKQ-lTg",
        "MLBB ES Esports",
        "mlbb_esports",
        "es",
    ),
    (
        "UCGDBvV0HAzYAbtkC4Ao1Dbw",
        "Joyami",
        "creator_es",
        "es",
    ),
    (
        "UC4QwU-7q5WVICx8qOsM6r1g",
        "MOBADOS",
        "creator_es",
        "es",
    ),
    (
        "UCDOa12rTvL90u9rAuo8bXeA",
        "Chino Oda",
        "creator_es",
        "es",
    ),
    # Respaldo oficial global (solo entra si el mismo tema/héroe+evento NO salió en español)
    (
        "UCqmld-BIYME2i_ooRTo1EOg",
        "Mobile Legends: Bang Bang",
        "mlbb_oficial",
        "en",
    ),
)

FANDOM_API_URL = (
    "https://mobile-legends.fandom.com/api.php"
    "?action=query&list=categorymembers&cmtitle=Category:Patch_Notes"
    "&cmsort=timestamp&cmdir=desc&cmlimit=15&format=json"
)

INTERACTIONS_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"
INTERACTIONS_API_REVISION = "2026-05-20"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

_USER_AGENT = "MOBA-TACTIC-KavoBot/1.0 (+https://mobatactic.com)"
_PATCH_RE = re.compile(r"(\d+\.\d+\.\d+[a-zA-Z]?)")
_VER_TUPLE_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)([a-zA-Z]*)")
_OG_IMAGE_RE = re.compile(
    r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\'](https://[^"\']+)["\']',
    re.IGNORECASE,
)
_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


@dataclass
class CandidateItem:
    dedup_key: str
    source_kind: str  # "youtube" | "patch" | "news"
    source_name: str
    source_url: str
    published_at: datetime
    raw_title: str
    raw_summary: str
    category: str
    banner_tag: str
    banner_title: str
    youtube_id: str = ""
    youtube_author: str = ""
    image_url: str = ""
    score: int = 0
    draft_title: str = ""
    draft_body: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi  # type: ignore

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _http_get(url: str, *, headers: dict[str, str] | None = None, timeout_s: float = 15.0) -> bytes:
    hdrs = {"User-Agent": _USER_AGENT}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout_s, context=_ssl_context()) as resp:
        return resp.read()


def _http_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout_s: float = 15.0,
) -> tuple[int, Any]:
    hdrs = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    data = None
    if body is not None:
        hdrs["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout_s, context=_ssl_context()) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, (json.loads(raw) if raw.strip() else None)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw.strip() else None
        except Exception:
            parsed = raw
        return exc.code, parsed


def parse_ver(label: str) -> tuple[int, int, int, str]:
    m = _VER_TUPLE_RE.search(str(label or ""))
    if not m:
        return (0, 0, 0, "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4).lower())


def _parse_iso(raw: str) -> datetime:
    text = (raw or "").strip()
    if text:
        try:
            norm = text.replace("Z", "+00:00")
            if len(norm) == 10 and norm[4] == "-":
                norm += "T12:00:00+00:00"
            dt = datetime.fromisoformat(norm)
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
    return datetime.now(timezone.utc)


_PROMO_LINE_RE = re.compile(
    r"(diamantes?\s+gratis|diamantes?\s+m[aá]s\s+baratos|c[oó]digo.*descuento|descuento|grupo\s+de\s+vicio|"
    r"grupo\s+de\s+trading|trading\s+oficial|whatsapp|discord|instagram|tiktok|facebook|twitter|telegram|"
    r"s[ií]gueme|suscr[ií]b|sorteo|premios|recarga|patrocin|sponsor|mi\s+tienda|use\s+code|col[oó]cate\s+auriculares|"
    r"directos?\s+en|twich|twitch|kick\.com|paypal|donate|donaci[oó]n|"
    r"id\s+mobile\s+legends|m[uú]sica\s+sin\s+copyright|music\s+by|no\s+copyright|background\s+music)",
    re.IGNORECASE,
)


def _clean_text(raw: str, *, strip_promo: bool = False) -> str:
    txt = html.unescape(raw or "")
    txt = re.sub(r"https?://\S+", "", txt)
    txt = re.sub(r"#\w+", "", txt)
    if strip_promo:
        kept: list[str] = []
        for ln in txt.splitlines():
            clean_ln = ln.strip()
            if not clean_ln:
                continue
            if _PROMO_LINE_RE.search(clean_ln):
                continue
            # Evitar líneas dominadas por emojis/flechas promocionales sin contenido real
            alpha_cnt = sum(1 for ch in clean_ln if ch.isalpha())
            if alpha_cnt < 8:
                continue
            kept.append(clean_ln)
        txt = "\n".join(kept)
    txt = re.sub(r"[ \t\r]+", " ", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt.strip()


def _has_any_word(text: str, words: tuple[str, ...]) -> bool:
    for w in words:
        if re.search(rf"(?<![a-z0-9áéíóúñ]){re.escape(w)}(?![a-z0-9áéíóúñ])", text):
            return True
    return False


def _classify(title: str, desc: str, source_tag: str) -> tuple[str, str, int]:
    """Devuelve `(category, banner_tag, relevance_score)` usando límites de palabra reales."""
    t_low = (title or "").lower()
    blob = f"{t_low} {(desc or '').lower()}"
    if source_tag in ("mlbb_esports", "mlbb_latam_live") or _has_any_word(
        t_low if source_tag in ("creator_es", "creator_en", "article") else blob,
        ("m8", "world championship", "mpl", "wild card", "cross group", "en vivo", "esports", "team falcons", "navi", "fnatic", "onic", "rrq", "liquid", "saigon phantom", "fut esports"),
    ):
        return "m8", "ESPORTS · MUNDIAL M8", 94
    if _has_any_word(
        t_low if source_tag in ("creator_es", "creator_en", "article") else blob,
        ("patch", "parche", "miniparche", "balance", "adjustment", "ajustes", "revamp", "buff", "buffs", "nerf", "nerfs", "patch notes", "update notes"),
    ):
        return "parches", "PARCHES Y ACTUALIZACIONES", 90
    if _has_any_word(
        t_low,
        ("skin", "skins", "starlight", "collector", "exquisite", "avatar", "collab", "colaboración", "katara", "aang", "zodiac", "epic", "free skin", "friend fest", "spongebob", "m-pass", "customization", "personalización", "leyenda de aang"),
    ):
        return "skins", "SKINS Y EVENTOS", 86
    if _has_any_word(
        t_low,
        ("hero spotlight", "new hero", "nuevo héroe", "guide", "guía", "combo", "combos", "build", "builds", "strategy", "estrategia", "dori", "skill draft", "bang bang mode", "bonds", "top 1 global", "top global", "meta", "tier list"),
    ):
        return "estrategia", "HÉROES, MODOS Y META", 82
    return "videos", "VIDEO · MLBB", 70


def _short_banner_title(title: str) -> str:
    clean = re.sub(r"\s*\|\s*Mobile Legends.*$", "", title, flags=re.IGNORECASE).strip()
    clean = re.sub(r"[/|]+", " · ", clean)
    clean = re.sub(r"[^\w\s:·\-&!¡¿?\"'áéíóúÁÉÍÓÚñÑ]", "", clean).strip()
    clean = re.sub(r"\s{2,}", " ", clean)
    return (clean[:36] + "…") if len(clean) > 37 else clean.upper()


_HERO_PATTERNS: list[tuple[re.Pattern[str], str]] | None = None


def _hero_patterns() -> list[tuple[re.Pattern[str], str]]:
    global _HERO_PATTERNS
    if _HERO_PATTERNS is not None:
        return _HERO_PATTERNS
    entries: list[tuple[str, str]] = [("dori", "Dori")]
    seen: set[str] = {"dori"}
    if WEB_PACK_FILE.is_file():
        try:
            data = json.loads(WEB_PACK_FILE.read_text(encoding="utf-8"))
            for h in data.get("heroes") or []:
                hid = str(h.get("id") or "").strip()
                name = str(h.get("name") or "").strip()
                if hid and name and hid not in seen:
                    seen.add(hid)
                    entries.append((hid, name))
        except Exception:
            pass
    entries.sort(key=lambda pair: len(pair[1]), reverse=True)
    _HERO_PATTERNS = [
        (re.compile(rf"(?<![a-z0-9áéíóúñ]){re.escape(name)}(?![a-z0-9áéíóúñ])", re.IGNORECASE), hid)
        for hid, name in entries
        if len(name) >= 3
    ]
    return _HERO_PATTERNS


def _match_hero_ids(title: str, body: str = "", *, limit: int = 4) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for segment in (title, body):
        for pat, hid in _hero_patterns():
            if hid in seen:
                continue
            if pat.search(segment):
                seen.add(hid)
                found.append(hid)
                if len(found) >= limit:
                    return found
    return found


def _encode_image_field(urls: list[str], ratios: list[float] | None = None) -> str:
    clean_urls = [str(u).strip() for u in urls if str(u).strip()][:10]
    if not clean_urls:
        return ""
    clean_ratios = [
        round(float(ratios[i]), 4) if (ratios and i < len(ratios) and ratios[i] > 0) else 1.7778
        for i in range(len(clean_urls))
    ]
    return json.dumps({"v": 2, "urls": clean_urls, "ratios": clean_ratios}, ensure_ascii=False)


def _hero_banners_field(title: str, body: str = "", *, limit: int = 4) -> str:
    hids = _match_hero_ids(title, body, limit=limit)
    if not hids:
        return ""
    urls = [f"{CDN_HERO_BANNERS_BASE}/{hid}_banner.webp" for hid in hids]
    return _encode_image_field(urls, [1.7778] * len(urls))


def _og_image_conflicts_with_hero(img_url: str, hero_ids: list[str]) -> bool:
    """Detecta portadas genéricas de otro héroe (ej. Baxia en noticia de Franco)."""
    if not img_url or not hero_ids:
        return False
    low_url = img_url.lower()
    primary = hero_ids[0].lower().replace("_", "-")
    if primary in low_url or hero_ids[0].lower() in low_url:
        return False
    for _pat, hid in _hero_patterns():
        if hid in hero_ids or len(hid) < 4:
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(hid)}(?![a-z0-9])", low_url):
            return True
    return False


def fetch_youtube_candidates(cutoff: datetime) -> list[CandidateItem]:
    items: list[CandidateItem] = []
    ns = {
        "a": "http://www.w3.org/2005/Atom",
        "yt": "http://www.youtube.com/xml/schemas/2015",
        "m": "http://search.yahoo.com/mrss/",
    }
    for channel_id, channel_name, source_tag, lang in YOUTUBE_FEEDS:
        url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
        try:
            raw = _http_get(url, timeout_s=18.0)
            root = ET.fromstring(raw)
        except Exception as exc:
            print(f"[WARN] RSS YouTube ({channel_name}) falló: {exc}")
            continue
        for entry in root.findall("a:entry", ns):
            vid = (entry.findtext("yt:videoId", "", ns) or "").strip()
            if not _YOUTUBE_ID_RE.match(vid):
                continue
            title = (entry.findtext("a:title", "", ns) or "").strip()
            pub = _parse_iso(entry.findtext("a:published", "", ns) or "")
            if pub < cutoff:
                continue
            desc = _clean_text(entry.findtext("m:group/m:description", "", ns) or "", strip_promo=True)
            thumb_el = entry.find("m:group/m:thumbnail", ns)
            thumb = thumb_el.attrib.get("url", "") if thumb_el is not None else ""
            if not thumb:
                thumb = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
            stats_el = entry.find("m:group/m:community/m:statistics", ns)
            views = int(stats_el.attrib.get("views", "0")) if (stats_el is not None and stats_el.attrib.get("views", "").isdigit()) else 0
            # Limpia hashtags y sufijos repetidos del título
            clean_title = re.sub(r"#\w+", "", title)
            clean_title = re.sub(r"\s*\|\s*Mobile Legends:\s*Bang Bang\s*$", "", clean_title, flags=re.IGNORECASE)
            clean_title = re.sub(r"\s{2,}", " ", clean_title).strip(" -|")
            cat, btag, base_score = _classify(clean_title, desc, source_tag)
            # Prioriza exclusivamente el ecosistema LatAm / español; EN oficial solo respaldo
            if source_tag == "mlbb_latam":
                lang_bonus = 34
            elif lang == "es":
                lang_bonus = 24
            else:
                lang_bonus = -14
            age_h = max(0.0, (datetime.now(timezone.utc) - pub).total_seconds() / 3600.0)
            recency_bonus = max(0, int(12 - min(12.0, age_h / 12.0)))
            view_bonus = 6 if views >= 50000 else (3 if views >= 10000 else 0)
            # Evitar videos puramente de agradecimiento / shorts genéricos salvo que sean muy relevantes
            if any(skip in clean_title.lower() for skip in ("appreciation video", "short clip", "meme")):
                base_score -= 18
            link_el = entry.find("a:link", ns)
            link_href = (link_el.attrib.get("href", "") if link_el is not None else "").lower()
            is_short = "/shorts/" in link_href
            if not is_short:
                try:
                    class _NoRedir(urllib.request.HTTPRedirectHandler):
                        def redirect_request(self, req, fp, code, msg, headers, newurl):
                            return None
                    op = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_ssl_context()), _NoRedir())
                    req_s = urllib.request.Request(
                        f"https://www.youtube.com/shorts/{vid}",
                        method="HEAD",
                        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                    )
                    with op.open(req_s, timeout=4.0) as sr:
                        is_short = int(getattr(sr, "status", 0) or 0) == 200
                except Exception:
                    is_short = False
            if is_short and "SHORT" not in btag.upper():
                btag = f"{btag} · SHORT"
            is_third_party = source_tag in ("creator_es", "creator_en")
            items.append(
                CandidateItem(
                    dedup_key=f"yt:{vid}",
                    source_kind="youtube",
                    source_name=channel_name,
                    source_url=f"https://www.youtube.com/shorts/{vid}" if is_short else f"https://www.youtube.com/watch?v={vid}",
                    published_at=pub,
                    raw_title=clean_title,
                    raw_summary=desc[:900],
                    category=cat,
                    banner_tag=btag,
                    banner_title=_short_banner_title(clean_title),
                    youtube_id=vid,
                    youtube_author=channel_name,
                    image_url="",  # En MOBACHAT el embed de YouTube ya muestra portada HD
                    score=base_score + lang_bonus + recency_bonus + view_bonus,
                    extra={
                        "views": views,
                        "thumbnail_url": thumb,
                        "lang": lang,
                        "is_third_party": is_third_party,
                        "source_tag": source_tag,
                        "is_short": is_short,
                    },
                )
            )
    return items


def _fetch_og_image(url: str) -> str:
    try:
        raw = _http_get(url, timeout_s=8.0)[:160000].decode("utf-8", errors="ignore")
        m = _OG_IMAGE_RE.search(raw)
        if m:
            img = html.unescape(m.group(1)).strip()
            if img.startswith("https://"):
                return img
    except Exception:
        pass
    return ""


def fetch_fandom_patch_candidate() -> list[CandidateItem]:
    try:
        raw = _http_get(FANDOM_API_URL, timeout_s=12.0)
        data = json.loads(raw.decode("utf-8", errors="ignore"))
    except Exception as exc:
        print(f"[WARN] Fandom API falló: {exc}")
        return []
    members = data.get("query", {}).get("categorymembers", [])
    best: tuple[tuple[int, int, int, str], str, str, str] | None = None
    for m_item in members:
        title = str(m_item.get("title") or "")
        low = title.lower()
        if "advance" in low or ("patch notes" not in low and "original server" not in low):
            continue
        match = _PATCH_RE.search(title)
        if not match:
            continue
        ver_str = match.group(1)
        vt = parse_ver(ver_str)
        url = "https://mobile-legends.fandom.com/wiki/" + urllib.parse.quote(title.replace(" ", "_"), safe="_:()")
        if best is None or vt > best[0]:
            best = (vt, ver_str, title, url)
    if best is None:
        return []
    _, ver_str, page_title, page_url = best
    img_field = ""
    try:
        pi_url = (
            "https://mobile-legends.fandom.com/api.php"
            f"?action=query&titles={urllib.parse.quote(page_title)}&prop=pageimages&pithumbsize=1024&format=json"
        )
        pi_data = json.loads(_http_get(pi_url, timeout_s=10.0).decode("utf-8", errors="ignore"))
        for page_obj in (pi_data.get("query", {}).get("pages") or {}).values():
            src = str((page_obj.get("thumbnail") or {}).get("source") or "").strip()
            if src.startswith("https://"):
                img_field = _encode_image_field([src], [1.7778])
                break
    except Exception:
        pass
    if not img_field:
        og_img = _fetch_og_image(page_url)
        img_field = _encode_image_field([og_img], [1.7778]) if og_img else _hero_banners_field(page_title)
    return [
        CandidateItem(
            dedup_key=f"patch:{ver_str}",
            source_kind="patch",
            source_name="MLBB Patch Notes (Wiki)",
            source_url=page_url,
            published_at=datetime.now(timezone.utc),
            raw_title=f"Notas del Parche Oficial {ver_str} ({page_title})",
            raw_summary=(
                f"Se detectaron las notas oficiales del parche {ver_str} para Mobile Legends: Bang Bang. "
                f"Consulta todos los buffs, nerfs y ajustes completos en la wiki oficial: {page_url}"
            ),
            category="parches",
            banner_tag=f"PARCHE OFICIAL · {ver_str}",
            banner_title=f"PATCH NOTES {ver_str}",
            image_url=img_field,
            score=96,
            extra={"patch_version": ver_str},
        )
    ]


def fetch_web_article_candidates(cutoff: datetime, *, max_per_feed: int = 6) -> list[CandidateItem]:
    """Obtiene artículos recientes con imagen real (y respaldo de banners CDN de héroes)."""
    out: list[CandidateItem] = []
    for feed_url, source_name in ARTICLE_FEEDS:
        try:
            raw = _http_get(feed_url, timeout_s=15.0)
            root = ET.fromstring(raw)
        except Exception as exc:
            print(f"[WARN] RSS artículos ({source_name}) falló: {exc}")
            continue
        for item_el in root.findall(".//item")[:max_per_feed]:
            title = html.unescape((item_el.findtext("title") or "").strip())
            link = (item_el.findtext("link") or "").strip()
            pub_raw = (item_el.findtext("pubDate") or "").strip()
            if not title or not link:
                continue
            try:
                from email.utils import parsedate_to_datetime
                pub = parsedate_to_datetime(pub_raw).astimezone(timezone.utc)
            except Exception:
                pub = _parse_iso(pub_raw)
            if pub < cutoff:
                continue
            raw_desc = html.unescape(item_el.findtext("description") or "")
            raw_desc_txt = re.sub(r"<[^>]+>", " ", raw_desc)
            raw_desc_txt = re.sub(r"\s*The post\s+.*?appeared first on\s+.*$", "", raw_desc_txt, flags=re.IGNORECASE | re.DOTALL)
            raw_desc_txt = re.sub(r"\s{2,}", " ", raw_desc_txt).strip()
            c_enc = ""
            for ch in item_el:
                if ch.tag.endswith("encoded"):
                    c_enc = ch.text or ""
            imgs = re.findall(r'<img[^>]+src=["\'](https://[^"\']+)["\']', raw_desc + " " + c_enc)
            img_url = imgs[0].strip() if imgs else _fetch_og_image(link)
            hero_ids = _match_hero_ids(title, raw_desc_txt, limit=4)
            if img_url and _og_image_conflicts_with_hero(img_url, hero_ids):
                img_url = ""
            if img_url:
                image_field = _encode_image_field([img_url], [1.7778])
            else:
                image_field = _hero_banners_field(title, raw_desc_txt, limit=4)
            if not image_field:
                continue
            cat, btag, base_score = _classify(title, raw_desc_txt, "article")
            is_adv = "advanced server" in title.lower()
            if is_adv:
                btag = "SERVIDOR AVANZADO · NOTA"
                cat = "parches"
            slug = re.sub(r"[^a-zA-Z0-9]+", "_", link.rstrip("/").split("/")[-1])[:36].strip("_") or "art"
            out.append(
                CandidateItem(
                    dedup_key=f"art:{slug}",
                    source_kind="article",
                    source_name=source_name,
                    source_url=link,
                    published_at=pub,
                    raw_title=title[:135],
                    raw_summary=raw_desc_txt[:900],
                    category=cat,
                    banner_tag=btag,
                    banner_title=_short_banner_title(title),
                    image_url=image_field,
                    score=base_score + (6 if not is_adv else -2) + 8,
                    extra={"is_third_party": True, "is_advance_server": is_adv, "has_image": True},
                )
            )
    return out


def _extract_tiktok_id(raw: str) -> str:
    text = (raw or "").strip()
    if TIKTOK_ID_RE.match(text):
        return text
    for pat in TIKTOK_URL_PATTERNS:
        m = pat.search(text)
        if m and TIKTOK_ID_RE.match(m.group(1)):
            return m.group(1)
    return ""


def _resolve_tiktok_short_url(url: str, timeout_s: float = 8.0) -> str:
    clean = (url or "").strip()
    if _extract_tiktok_id(clean):
        return clean.split("?")[0]
    try:
        req = urllib.request.Request(clean, headers={"User-Agent": _USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout_s, context=_ssl_context()) as resp:
            final_url = str(resp.geturl() or "").strip()
            if "tiktok.com" in final_url.lower():
                return final_url.split("?")[0]
    except Exception:
        pass
    return clean.split("?")[0]


def _tiktok_handle_from_url(url: str) -> str:
    m = re.search(r"tiktok\.com/(@[A-Za-z0-9_.\-]+)", (url or "").strip())
    return m.group(1) if m else ""


def _is_readable_latin_title(title: str) -> bool:
    """Filtra clips con título solo emojis o en alfabetos no latinos (cirílico, birmano, etc.)."""
    clean = re.sub(r"https?://\S+|#\w+", "", title or "").strip()
    latin = 0
    other_alpha = 0
    for ch in clean:
        if not ch.isalpha():
            continue
        code = ord(ch)
        if (0x0041 <= code <= 0x007A) or ch in "áéíóúÁÉÍÓÚñÑüÜçÇãõÃÕêÊôÔâÂàÀ":
            latin += 1
        elif code > 0x00FF:
            other_alpha += 1
    if latin < 5:
        return False
    return other_alpha * 2 <= latin


_OFFICIAL_MLBB_TIKTOK_HANDLES = frozenset({
    "mobilelegendslatam",
    "mlbblatam",
    "mlbblatamesports",
    "mlbbespanol",
    "mlbbes",
    "mobilelegendses",
    "mlbbofficial",
    "mobilelegendsgame",
    "mobilelegends",
    "mlbbesports",
})
_NON_LATAM_TIKTOK_MARKERS = (
    "biawak", "mesir", "mlbbid", "mlbbindo", "indo", "pinoy", "tagalog", "mlbbph",
    "mlbbmy", "mlbbvn", "mlbbth", "mlbbkh", "mlbbmm", "mlbbru", "mlbbbr", "bruno_br",
    "yang", "dan", "ini", "itu", "bisa", "ada", "aja", "nya", "banget", "gak", "tidak",
    "buat", "kalau", "aku", "kamu", "kalian", "parah", "gacor", "ngakak", "jago", "anjir",
    "wkwk", "sana", "naman", "kasi", "lang", "yung", "parang", "grabe", "lodi", "charot",
    "você", "voce", "não", "nao", "com", "mais", "melhor", "tudo",
)
_EN_ONLY_WORDS = (
    "the", "you", "your", "this", "that", "when", "what", "how", "with", "from", "already",
    "just", "got", "did", "can", "will", "they", "their", "would", "should", "asf", "bro",
    "dude", "sneak", "peek", "results", "are", "irritated", "one", "get", "guys", "wait",
    "watch", "until", "insane", "crazy", "overpowered", "nerfed", "buffed", "because",
    "don't", "isn't", "i'm", "can't", "why", "who",
)
_ES_MARKERS = (
    "el", "la", "los", "las", "del", "al", "un", "una", "unos", "unas", "que", "qué",
    "para", "como", "cómo", "con", "por", "sin", "sobre", "este", "esta", "estos", "estas",
    "pero", "muy", "más", "mas", "ya", "no", "si", "sí", "mi", "tu", "su", "sus", "mis",
    "héroe", "heroe", "héroes", "heroes", "parche", "guía", "guia", "jugada", "jugadas",
    "mejor", "mejores", "equipo", "nueva", "nuevo", "nuevas", "nuevos", "llega", "llegan",
    "gratis", "cuándo", "cuando", "mira", "vean", "truco", "trucos", "consejo", "consejos",
    "partida", "partidas", "rango", "mítico", "mitico", "épico", "epico", "leyenda", "latam",
    "español", "espanol", "daño", "dano", "escudo", "torre", "torres", "tortuga", "oro",
    "jungla", "línea", "linea", "combos", "actualización", "actualizacion", "así", "asi",
    "todos", "todo", "toda", "todas", "hoy", "ahora", "aquí", "aqui", "contra", "puedes",
    "pueden", "tiene", "tienen", "hacer", "usar", "subir", "jugar",
)


def _is_latam_spanish_or_official_tiktok(
    author: str,
    raw_url: str,
    title: str,
    summary: str = "",
) -> bool:
    """Acepta solo TikToks en español/LatAm o de cuentas oficiales de MLBB."""
    handle_norm = re.sub(r"[^a-z0-9]", "", (author or _tiktok_handle_from_url(raw_url)).lower())
    if handle_norm in _OFFICIAL_MLBB_TIKTOK_HANDLES:
        return True
    blob_low = f"{author} {raw_url} {title} {summary}".lower()
    if any(
        re.search(rf"(?<![a-z0-9]){re.escape(m)}(?![a-z0-9])", blob_low)
        for m in ("mlbbid", "mlbbindo", "mlbbph", "mlbbmy", "mlbbvn", "mlbbth", "mlbbru", "mlbbbr", "biawak")
    ):
        return False
    text_low = f"{title} {summary}".lower()
    non_latam_hits = sum(1 for w in _NON_LATAM_TIKTOK_MARKERS if re.search(rf"(?<![a-z0-9áéíóúñ]){re.escape(w)}(?![a-z0-9áéíóúñ])", text_low))
    if non_latam_hits >= 1:
        return False
    es_hits = sum(1 for w in _ES_MARKERS if re.search(rf"(?<![a-z0-9áéíóúñ]){re.escape(w)}(?![a-z0-9áéíóúñ])", text_low))
    has_es_char = any(ch in text_low for ch in ("á", "é", "í", "ó", "ú", "ñ", "¿", "¡"))
    en_hits = sum(1 for w in _EN_ONLY_WORDS if re.search(rf"(?<![a-z0-9']){re.escape(w)}(?![a-z0-9'])", text_low))
    if has_es_char and es_hits >= 1 and en_hits == 0:
        return True
    if es_hits >= 2 and es_hits > en_hits:
        return True
    return False


def _fetch_tiktok_oembed(url: str, timeout_s: float = 10.0) -> dict[str, str] | None:
    """Usa el endpoint oficial público oEmbed de TikTok (sin API key ni bypass)."""
    clean_url = _resolve_tiktok_short_url(url, timeout_s=min(6.0, timeout_s))
    url_handle = _tiktok_handle_from_url(clean_url)
    endpoint = f"https://www.tiktok.com/oembed?url={urllib.parse.quote(clean_url, safe='')}"
    try:
        raw = _http_get(endpoint, headers={"Accept": "application/json"}, timeout_s=timeout_s)
        data = json.loads(raw.decode("utf-8", errors="replace"))
        tid = _extract_tiktok_id(str(data.get("embed_product_id") or "")) or _extract_tiktok_id(clean_url)
        if not tid:
            m_html = re.search(r"video/(\d{15,22})", str(data.get("html") or ""))
            if m_html:
                tid = m_html.group(1)
        if not tid:
            return None
        raw_author = str(data.get("author_name") or "").strip()
        uid_author = str(data.get("author_unique_id") or "").strip().lstrip("@")
        if raw_author and raw_author.lower() != "tiktok":
            author = raw_author
        elif uid_author:
            author = f"@{uid_author}"
        else:
            author = url_handle or "TikTok"
        return {
            "tiktok_id": tid,
            "canonical_url": clean_url if _extract_tiktok_id(clean_url) else f"https://www.tiktok.com/embed/v2/{tid}",
            "title": str(data.get("title") or "").strip(),
            "author": author,
            "thumbnail_url": str(data.get("thumbnail_url") or "").strip(),
        }
    except Exception as exc:
        print(f"[WARN] TikTok oEmbed falló para {url}: {exc}")
        return None


def _build_tiktok_candidate(
    raw_url: str,
    *,
    pub: datetime | None = None,
    custom_title: str = "",
    custom_summary: str = "",
    fallback_thumb: str = "",
    filter_lang: bool = False,
) -> CandidateItem | None:
    if not raw_url or "tiktok.com" not in raw_url.lower():
        return None
    if filter_lang and custom_title and not _is_readable_latin_title(custom_title):
        return None
    info = _fetch_tiktok_oembed(raw_url)
    if info is None:
        return None
    tid = info["tiktok_id"]
    author = info["author"] or _tiktok_handle_from_url(raw_url) or "TikTok"
    title = _clean_text(custom_title or info["title"] or f"Video de {author} en TikTok")
    if filter_lang and not _is_readable_latin_title(title):
        return None
    summary = _clean_text(custom_summary or "")
    if filter_lang and not _is_latam_spanish_or_official_tiktok(author, info["canonical_url"], title, summary):
        return None
    thumb = info["thumbnail_url"] or (fallback_thumb if fallback_thumb.startswith("https://") else "")
    cat, btag, base_score = _classify(title, summary, "creator_es")
    if cat == "general":
        cat = "videos"
    if "TIKTOK" not in btag.upper():
        btag = f"{btag} · TIKTOK"
    # Bonus a clips en español para priorizarlos sobre inglés
    es_bonus = 18 if _has_any_word(title.lower(), ("el", "la", "los", "las", "de", "con", "para", "como", "cómo", "que", "qué", "mejor", "guía", "parche", "nuevo", "nueva", "héroe")) else 0
    image_field = json.dumps(
        {
            "v": 3,
            "video_url": info["canonical_url"],
            "poster_url": thumb,
            "meta": {
                "provider": "tiktok",
                "tiktok_id": tid,
                "author": author,
                "ratio": 0.5625,
                "is_short": True,
            },
        },
        ensure_ascii=False,
    )
    return CandidateItem(
        dedup_key=f"tt:{tid}",
        source_kind="tiktok",
        source_name=author,
        source_url=info["canonical_url"],
        published_at=pub or datetime.now(timezone.utc),
        raw_title=title[:135],
        raw_summary=summary[:700],
        category=cat,
        banner_tag=btag,
        banner_title=_short_banner_title(title),
        youtube_id="",
        youtube_author=author,
        image_url=image_field,
        score=max(base_score, 84) + 12 + es_bonus,
        extra={
            "is_third_party": True,
            "tiktok_id": tid,
            "thumbnail_url": thumb,
            "lang": "es" if es_bonus > 0 else "en",
        },
    )


def fetch_tiktok_candidates(cutoff: datetime) -> list[CandidateItem]:
    """Lee videos de TikTok desde `data/tiktok_queue.json` y/o feeds RSS públicos en `TIKTOK_RSS_FEEDS`."""
    out: list[CandidateItem] = []
    seen_urls: set[str] = set()
    if TIKTOK_QUEUE_FILE.is_file():
        try:
            qdata = json.loads(TIKTOK_QUEUE_FILE.read_text(encoding="utf-8"))
            entries = qdata.get("items") if isinstance(qdata, dict) else qdata
            for entry in entries or []:
                if isinstance(entry, str):
                    u, ct, cs, dt = entry.strip(), "", "", None
                elif isinstance(entry, dict):
                    u = str(entry.get("url") or "").strip()
                    ct = str(entry.get("title") or "").strip()
                    cs = str(entry.get("summary") or "").strip()
                    dt = _parse_iso(str(entry.get("date") or "")) if entry.get("date") else None
                else:
                    continue
                if not u or u in seen_urls:
                    continue
                seen_urls.add(u)
                cand = _build_tiktok_candidate(u, pub=dt, custom_title=ct, custom_summary=cs)
                if cand is not None:
                    out.append(cand)
        except Exception as exc:
            print(f"[WARN] No se pudo leer data/tiktok_queue.json: {exc}")

    # Feeds RSS/Atom opcionales (separados por coma en el secret TIKTOK_RSS_FEEDS)
    raw_feeds = os.environ.get("TIKTOK_RSS_FEEDS", "").strip()
    for feed_url in [x.strip() for x in raw_feeds.split(",") if x.strip()]:
        try:
            raw = _http_get(feed_url, timeout_s=15.0)
            root = ET.fromstring(raw)
        except Exception as exc:
            print(f"[WARN] RSS TikTok ({feed_url}) falló: {exc}")
            continue
        links: list[tuple[str, str, datetime | None, str]] = []
        for item_el in root.findall(".//item")[:25]:
            lnk = (item_el.findtext("link") or "").strip()
            ttl = html.unescape((item_el.findtext("title") or "").strip())
            pub_raw = (item_el.findtext("pubDate") or "").strip()
            pub_dt: datetime | None = None
            if pub_raw:
                try:
                    from email.utils import parsedate_to_datetime
                    pub_dt = parsedate_to_datetime(pub_raw).astimezone(timezone.utc)
                except Exception:
                    pub_dt = _parse_iso(pub_raw)
            raw_desc = html.unescape(item_el.findtext("description") or "")
            m_img = re.search(r'<img[^>]+src=["\'](https://[^"\']+)["\']', raw_desc)
            thumb_fb = m_img.group(1).strip() if m_img else ""
            if lnk and "tiktok.com" in lnk.lower():
                links.append((lnk, ttl, pub_dt, thumb_fb))
        for entry_el in root.findall(".//{http://www.w3.org/2005/Atom}entry")[:25]:
            link_el = entry_el.find("{http://www.w3.org/2005/Atom}link")
            lnk = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
            ttl = (entry_el.findtext("{http://www.w3.org/2005/Atom}title") or "").strip()
            pub_raw = (entry_el.findtext("{http://www.w3.org/2005/Atom}published") or "").strip()
            pub_dt = _parse_iso(pub_raw) if pub_raw else None
            if lnk and "tiktok.com" in lnk.lower():
                links.append((lnk, ttl, pub_dt, ""))
        picked_from_feed = 0
        for lnk, ttl, pub_dt, thumb_fb in links:
            if picked_from_feed >= 10:
                break
            if lnk in seen_urls or (pub_dt is not None and pub_dt < cutoff):
                continue
            seen_urls.add(lnk)
            cand = _build_tiktok_candidate(
                lnk,
                pub=pub_dt,
                custom_title=ttl,
                fallback_thumb=thumb_fb,
                filter_lang=True,
            )
            if cand is not None:
                out.append(cand)
                picked_from_feed += 1
    return out


def _hero_display_name(hid: str) -> str:
    return " ".join(part.capitalize() for part in str(hid or "").replace("-", "_").split("_") if part)


def fetch_meta_and_draft_candidates() -> list[CandidateItem]:
    """Genera publicaciones visuales (sin video) de meta, bans, roles y drafts 5v5 desde los datos en vivo."""
    out: list[CandidateItem] = []
    now = datetime.now(timezone.utc)
    if HERO_BALANCES_FILE.is_file():
        try:
            bal = json.loads(HERO_BALANCES_FILE.read_text(encoding="utf-8"))
            patch = str(bal.get("patch") or "2.2.38").strip()
            season = str(bal.get("season") or "Temporada 43").strip()
            bans = bal.get("bans") or []
            if bans:
                top_bans = bans[:5]
                b_hids = [str(b.get("hero") or "").strip() for b in top_bans if b.get("hero")]
                b_lines = [f"• {_hero_display_name(b['hero'])}: {float(b.get('rate') or 0):.1f}% de ban" for b in top_bans if b.get("hero")]
                imgs = _encode_image_field([f"{CDN_HERO_BANNERS_BASE}/{h}_banner.webp" for h in b_hids[:4]], [1.7778] * min(4, len(b_hids)))
                out.append(
                    CandidateItem(
                        dedup_key=f"meta:top_bans:{patch}",
                        source_kind="meta",
                        source_name="MOBA TACTIC Meta",
                        source_url="https://mobatactic.com/#hub",
                        published_at=now,
                        raw_title=f"Top 5 bans del meta actual · {season} (Parche {patch})",
                        raw_summary=(
                            "Los bloqueos más prioritarios en Mítico y Gloria ahora mismo:\n"
                            + "\n".join(b_lines)
                            + "\n\nRevisa el tier list completo y counters en la pestaña Héroes de MOBA TACTIC."
                        ),
                        category="estrategia",
                        banner_tag=f"META · {patch}",
                        banner_title="TOP 5 BANS DEL META",
                        image_url=imgs,
                        score=97,
                        extra={"has_image": True, "is_editorial": True},
                    )
                )
            role_labels = {"mid": "Mid Lane", "jungla": "Jungla", "adc": "Carril Oro", "exp": "Carril EXP", "roam": "Roamer"}
            for role_obj in bal.get("roles") or []:
                rid = str(role_obj.get("id") or "").strip().lower()
                picks = role_obj.get("picks") or []
                if not rid or not picks:
                    continue
                top_picks = picks[:5]
                r_hids = [str(p.get("hero") or "").strip() for p in top_picks if p.get("hero")]
                p_lines = [f"• {_hero_display_name(p['hero'])}: {float(p.get('win') or 0):.1f}% winrate" for p in top_picks if p.get("hero")]
                rlbl = role_labels.get(rid, rid.upper())
                imgs = _encode_image_field([f"{CDN_HERO_BANNERS_BASE}/{h}_banner.webp" for h in r_hids[:4]], [1.7778] * min(4, len(r_hids)))
                out.append(
                    CandidateItem(
                        dedup_key=f"meta:role:{rid}:{patch}",
                        source_kind="meta",
                        source_name="MOBA TACTIC Meta",
                        source_url="https://mobatactic.com/#hub",
                        published_at=now,
                        raw_title=f"Mejores héroes de {rlbl} en el parche {patch}",
                        raw_summary=(
                            f"Top picks de {rlbl} por porcentaje de victorias en {season}:\n"
                            + "\n".join(p_lines)
                            + "\n\nArma sus builds ordenadas ítem por ítem en MOBA TACTIC."
                        ),
                        category="estrategia",
                        banner_tag=f"META · {rlbl.upper()}",
                        banner_title=f"TOP {rlbl.upper()} · {patch}",
                        image_url=imgs,
                        score=92,
                        extra={"has_image": True, "is_editorial": True},
                    )
                )
            changes = bal.get("hero_changes") or []
            buffs = [c for c in changes if str(c.get("tipo") or "").lower() == "buff"]
            nerfs = [c for c in changes if str(c.get("tipo") or "").lower() == "nerf"]
            if buffs:
                b_hids = [str(c.get("hero") or "").strip() for c in buffs[:5] if c.get("hero")]
                lines = [f"• {_hero_display_name(c['hero'])}: {str(c.get('nota') or '')[:110]}" for c in buffs[:5]]
                imgs = _encode_image_field([f"{CDN_HERO_BANNERS_BASE}/{h}_banner.webp" for h in b_hids[:4]], [1.7778] * min(4, len(b_hids)))
                out.append(
                    CandidateItem(
                        dedup_key=f"meta:buffs:{patch}",
                        source_kind="meta",
                        source_name="MOBA TACTIC Parches",
                        source_url="https://mobatactic.com/#hub",
                        published_at=now,
                        raw_title=f"Buffs destacados del parche {patch} ({season})",
                        raw_summary="Héroes reforzados para subir en clasificatorias:\n" + "\n".join(lines),
                        category="parches",
                        banner_tag=f"BUFFS · {patch}",
                        banner_title="BUFFS CLAVE DEL PARCHE",
                        image_url=imgs,
                        score=95,
                        extra={"has_image": True, "is_editorial": True},
                    )
                )
            if nerfs:
                n_hids = [str(c.get("hero") or "").strip() for c in nerfs[:5] if c.get("hero")]
                lines = [f"• {_hero_display_name(c['hero'])}: {str(c.get('nota') or '')[:110]}" for c in nerfs[:5]]
                imgs = _encode_image_field([f"{CDN_HERO_BANNERS_BASE}/{h}_banner.webp" for h in n_hids[:4]], [1.7778] * min(4, len(n_hids)))
                out.append(
                    CandidateItem(
                        dedup_key=f"meta:nerfs:{patch}",
                        source_kind="meta",
                        source_name="MOBA TACTIC Parches",
                        source_url="https://mobatactic.com/#hub",
                        published_at=now,
                        raw_title=f"Nerfs clave a tener en cuenta · Parche {patch}",
                        raw_summary="Ajustes a la baja más importantes del parche actual:\n" + "\n".join(lines),
                        category="parches",
                        banner_tag=f"NERFS · {patch}",
                        banner_title="NERFS DEL PARCHE",
                        image_url=imgs,
                        score=93,
                        extra={"has_image": True, "is_editorial": True},
                    )
                )
        except Exception as exc:
            print(f"[WARN] No se pudo generar meta desde hero_balances.json: {exc}")

    if DAILY_DRAFTS_FILE.is_file():
        try:
            dd = json.loads(DAILY_DRAFTS_FILE.read_text(encoding="utf-8"))
            patch = str(dd.get("patch") or "2.2.38").strip()
            for idx, d in enumerate(dd.get("drafts") or []):
                title = str(d.get("title") or "").strip()
                summary = str(d.get("summary") or "").strip()
                picks = d.get("picks") or []
                if not title or len(picks) < 3:
                    continue
                slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:28] or f"draft_{idx}"
                d_hids = [str(pair[1]).strip() for pair in picks if isinstance(pair, list) and len(pair) >= 2]
                role_txt = " · ".join(f"{str(pair[0]).upper()}: {_hero_display_name(pair[1])}" for pair in picks if isinstance(pair, list) and len(pair) >= 2)
                imgs = _encode_image_field([f"{CDN_HERO_BANNERS_BASE}/{h}_banner.webp" for h in d_hids[:5]], [1.7778] * min(5, len(d_hids)))
                out.append(
                    CandidateItem(
                        dedup_key=f"draft:{slug}:{patch}",
                        source_kind="draft",
                        source_name="MOBA TACTIC Drafts",
                        source_url="https://mobatactic.com/#hub",
                        published_at=now,
                        raw_title=f"Composición 5v5: {title}",
                        raw_summary=f"{summary}\n\nAlineación recomendada:\n{role_txt}\n\nPruébala en el Simulador de Draft de MOBA TACTIC.",
                        category="estrategia",
                        banner_tag=f"DRAFT 5V5 · {patch}",
                        banner_title=_short_banner_title(title),
                        image_url=imgs,
                        score=90,
                        extra={"has_image": True, "is_editorial": True},
                    )
                )
        except Exception as exc:
            print(f"[WARN] No se pudo generar drafts desde daily_drafts.json: {exc}")
    return out


def fetch_local_news_candidates(cutoff: datetime) -> list[CandidateItem]:
    if not NEWS_FILE.is_file():
        return []
    try:
        data = json.loads(NEWS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []
    out: list[CandidateItem] = []
    for n in data.get("items") or []:
        nid = str(n.get("id") or "").strip()
        if not nid:
            continue
        pub = _parse_iso(str(n.get("date") or ""))
        if pub < cutoff:
            continue
        tag = str(n.get("tag") or "general").lower()
        cat = {
            "parche": "parches",
            "meta": "estrategia",
            "evento": "skins",
            "app": "general",
        }.get(tag, "general")
        title = str(n.get("title") or "").strip()
        summary = str(n.get("summary") or "").strip()
        url = str(n.get("url") or "https://mobatactic.com/").strip()
        if not title or not summary:
            continue
        raw_imgs = n.get("images")
        explicit_img = str(n.get("image_url") or "").strip()
        if isinstance(raw_imgs, list) and raw_imgs:
            img_field = _encode_image_field([str(u) for u in raw_imgs if str(u).startswith("https://")])
        elif explicit_img.startswith("https://"):
            img_field = _encode_image_field([explicit_img], [1.7778])
        else:
            img_field = _hero_banners_field(title, summary, limit=4)
            if not img_field and url.startswith("https://") and "mobatactic.com" not in url:
                og = _fetch_og_image(url)
                if og:
                    img_field = _encode_image_field([og], [1.7778])
        out.append(
            CandidateItem(
                dedup_key=f"news:{nid}",
                source_kind="news",
                source_name="MOBA TACTIC Noticias",
                source_url=url,
                published_at=pub,
                raw_title=title,
                raw_summary=summary,
                category=cat,
                banner_tag=f"NOTICIA · {tag.upper()}",
                banner_title=_short_banner_title(title),
                image_url=img_field,
                score=82 if tag in ("parche", "meta") else 72,
                extra={"has_image": bool(img_field)},
            )
        )
    return out


def _extract_interaction_text(payload: dict[str, Any]) -> str:
    steps = payload.get("steps")
    if isinstance(steps, list):
        trailing: list[str] = []
        for step in reversed(steps):
            if not isinstance(step, dict):
                continue
            if step.get("type") == "model_output":
                content = step.get("content") or []
                parts = [
                    str(item["text"])
                    for item in (content if isinstance(content, list) else [])
                    if isinstance(item, dict) and item.get("type") == "text" and item.get("text")
                ]
                if parts:
                    trailing.insert(0, "".join(parts))
            elif trailing:
                break
        if trailing:
            return "\n".join(trailing).strip()
    return str(payload.get("output_text") or "").strip()


def _credit_footer(item: CandidateItem) -> str:
    if item.extra.get("is_third_party"):
        return f"Créditos: contenido perteneciente a {item.source_name}. Este material es ajeno y todos los derechos corresponden a su creador original."
    if item.source_kind == "youtube":
        return f"Créditos: video oficial perteneciente a {item.source_name}. Todos los derechos corresponden a su autor."
    return f"Fuente y créditos: {item.source_name}."


def _norm_compare(txt: str) -> str:
    s = re.sub(r"[^\wáéíóúñü]+", " ", (txt or "").lower()).strip()
    return re.sub(r"\s+", " ", s)


def _strip_redundant_title(title: str, snippet: str) -> str:
    """Evita que la descripción repita literalmente el título del video."""
    t_norm = _norm_compare(title)
    s_clean = (snippet or "").strip()
    if not s_clean or not t_norm:
        return s_clean
    if _norm_compare(s_clean) == t_norm:
        return ""
    lines = [ln.strip() for ln in s_clean.splitlines() if ln.strip()]
    while lines and _norm_compare(lines[0]) == t_norm:
        lines.pop(0)
    joined = "\n".join(lines).strip()
    # Si el texto aún empieza con el título exacto seguido de puntuación/espacio, recórtalo
    raw_pat = re.escape((title or "").strip())
    if raw_pat:
        joined = re.sub(rf"^{raw_pat}[\s:\-–—|.!¡¿?]*", "", joined, flags=re.IGNORECASE).strip()
    if _norm_compare(joined) == t_norm:
        return ""
    return joined


def _ensure_credit_line(body: str, item: CandidateItem) -> str:
    clean_body = (body or "").strip()
    # En YouTube y TikTok la app ya dibuja el pie legal automático usando `youtube_author`
    # — no duplicar el bloque de "Créditos: ..." dentro de `body`.
    if item.source_kind in ("youtube", "tiktok") and item.youtube_author:
        return clean_body[:1900]
    credit = _credit_footer(item)
    if item.source_name.lower() in clean_body.lower() and "crédito" in clean_body.lower():
        return clean_body[:1900]
    sep = "\n\n" if clean_body else ""
    return f"{clean_body}{sep}{credit}"[:1900]


def draft_with_gemini(item: CandidateItem, api_key: str) -> tuple[str, str] | None:
    """Reescribe título y cuerpo en español natural usando Gemini Interactions API (sin alucinar datos)."""
    prompt = (
        "Eres Kavo, el bot curador de noticias de MOBACHAT (el foro de la app MOBA TACTIC para "
        "jugadores de Mobile Legends: Bang Bang).\n"
        "Redacta UNA publicación breve, atractiva y 100% fiel a la fuente (NO inventes fechas, cifras, "
        "habilidades ni datos que no estén explícitamente en la fuente).\n"
        "Si el contenido está en inglés, tradúcelo y adáptalo a español natural.\n"
        "Usa vocabulario auténtico de MLBB: 'jugadores', 'héroes', 'Tierra del Amanecer' (Land of Dawn), 'rankeds' / 'clasificatorias'.\n"
        "PROHIBIDO usar palabras de otros juegos como 'invocadores', 'la Grieta' o 'campeones'.\n"
        "Devuelve JSON estricto con:\n"
        '- "title": máximo 110 caracteres, en español claro y llamativo.\n'
        '- "body": entre 120 y 420 caracteres en español natural, tono táctico y cercano. '
        "PROHIBIDO repetir el título literal al inicio del cuerpo y PROHIBIDO escribir 'Créditos:'. "
        "Cierra con una pregunta breve para abrir debate en comentarios.\n\n"
        f"Fuente / creador: {item.source_name}\n"
        f"Categoría: {item.category}\n"
        f"Fecha: {item.published_at.strftime('%Y-%m-%d')}\n"
        f"Título original: {item.raw_title}\n"
        f"Descripción original: {item.raw_summary}\n"
        f"Enlace: {item.source_url}\n"
    )
    body = {
        "model": os.environ.get("KAVO_GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL,
        "input": prompt,
        "store": False,
        "response_format": {
            "type": "text",
            "mime_type": "application/json",
            "schema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "body": {"type": "string"},
                },
                "required": ["title", "body"],
            },
        },
    }
    status, payload = _http_json(
        "POST",
        INTERACTIONS_ENDPOINT,
        headers={
            "x-goog-api-key": api_key,
            "Api-Revision": INTERACTIONS_API_REVISION,
        },
        body=body,
        timeout_s=20.0,
    )
    if status >= 400 or not isinstance(payload, dict):
        print(f"[WARN] Gemini falló (HTTP {status}), usando plantilla.")
        return None
    raw_text = _extract_interaction_text(payload)
    try:
        parsed = json.loads(raw_text)
        title = str(parsed.get("title") or "").strip()[:135]
        msg = _ensure_credit_line(str(parsed.get("body") or "").strip(), item)
        if title and msg:
            return title, msg
    except Exception:
        pass
    return None


def draft_template(item: CandidateItem) -> tuple[str, str]:
    """Plantilla determinista en español cuando no hay `GEMINI_API_KEY`."""
    raw_desc = (item.raw_summary or "").strip()
    lines = [ln.strip() for ln in raw_desc.splitlines() if ln.strip()]
    if item.source_kind in ("meta", "draft", "news"):
        snippet = "\n".join(lines).strip() if lines else ""
        if len(snippet) > 680:
            snippet = snippet[:677].rsplit(" ", 1)[0] + "…"
    else:
        snippet = " ".join(lines).strip() if lines else ""
        if len(snippet) > 360:
            snippet = snippet[:357].rsplit(" ", 1)[0] + "…"

    if item.source_kind in ("youtube", "tiktok"):
        cat_prompt = {
            "m8": "¿A qué equipo ves más fuerte en el Mundial M8? Déjalo en comentarios.",
            "skins": "¿Qué te parece esta novedad o skin? ¿Vale la pena ahorrar diamantes?",
            "parches": "¿Cómo ves estos cambios para el meta actual? Comparte tu opinión.",
            "estrategia": "¿Ya probaste este héroe o modo? Cuenta qué build o estrategia te funciona.",
        }.get(item.category, "¿Qué opinas de este video? Te leo en comentarios.")
        title = item.raw_title[:135]
        dedup_snippet = _strip_redundant_title(title, snippet)
        body_parts = []
        if dedup_snippet:
            body_parts.append(dedup_snippet)
        else:
            author_lbl = item.youtube_author or item.source_name
            plat_lbl = "TikTok" if item.source_kind == "tiktok" else "YouTube"
            is_short = bool(item.extra.get("is_short"))
            fmt_lbl = "clip" if item.source_kind == "tiktok" else ("short" if is_short else "video")
            body_parts.append(f"Nuevo {fmt_lbl} de {author_lbl} en {plat_lbl} sobre Mobile Legends.")
        body_parts.append(cat_prompt)
        return title, _ensure_credit_line("\n\n".join(body_parts), item)

    if item.source_kind == "patch":
        return (
            item.raw_title[:135],
            _ensure_credit_line(
                f"{snippet}\n\nConsulta el enlace: {item.source_url}\n\n¿Qué héroes crees que subirán o bajarán en tier con este parche?",
                item,
            ),
        )

    return (
        item.raw_title[:135],
        _ensure_credit_line(
            f"{snippet}\n\nEnlace: {item.source_url}\n\n¿Cómo estás viendo el meta esta semana?",
            item,
        ),
    )


def load_state() -> dict[str, Any]:
    if not STATE_FILE.is_file():
        return {"posted_keys": [], "recent_sources": [], "last_run_at": ""}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("recent_sources", [])
            return data
    except Exception:
        pass
    return {"posted_keys": [], "recent_sources": [], "last_run_at": ""}


def save_state(state: dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    # Limita historial local a los últimos 400 elementos para mantener el repo liviano
    keys = list(dict.fromkeys(str(k) for k in (state.get("posted_keys") or [])))[-400:]
    state["posted_keys"] = keys
    recent = [str(s) for s in (state.get("recent_sources") or []) if str(s).strip()][-20:]
    state["recent_sources"] = recent
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


_EVENT_TOPIC_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("m8_pass", ("m8", "m-pass", "pase de la m8", "pase m8", "skins exclusivas del m8", "m8 exclusive skins")),
    ("m7_skins", ("m7",)),
    ("oni_kabuto", ("oni kabuto", "festival vip 2026", "starlight fest 2026")),
    ("starlight", ("starlight",)),
    ("exquisite", ("exquisite collection", "gilded warden")),
    ("zilong_aang", ("aang",)),
    ("katara", ("katara",)),
    ("wildfang", ("wildfang",)),
    ("nazar_sentinel", ("nazar sentinel", "nazar")),
    ("wildcard_final", ("wild card", "wildcard", "cross group", "saigon phantom", "fut esports")),
    ("visual_effects", ("efectos visuales", "visual effects", "sneak peek")),
    ("items_removal", ("ítems medios", "items medios", "tiempo fugaz", "lanza del dragón")),
    ("top_global", ("top 1 global", "top global")),
)
_STOPWORDS_DEDUP = frozenset({
    "el", "la", "los", "las", "de", "del", "en", "y", "a", "al", "un", "una", "por", "para",
    "con", "sin", "que", "qué", "como", "cómo", "este", "esta", "estos", "estas", "su", "sus",
    "tu", "tus", "mi", "mis", "ya", "más", "mas", "muy", "es", "son", "the", "of", "and", "in",
    "to", "for", "with", "on", "mlbb", "mobile", "legends", "bang", "tierra", "amanecer",
    "nueva", "nuevo", "nuevas", "nuevos", "llega", "llegan", "skin", "skins", "video", "clip",
    "oficial", "official", "mira", "descubre", "atención", "atencion", "jugadores", "esta",
})


def _extract_topic_pairs(title: str, summary: str = "") -> set[tuple[str, str]]:
    """Huellas `(héroe, evento)` independientes del idioma para evitar duplicados ES+EN."""
    low = f"{title} {summary}".lower()
    hids = _match_hero_ids(title, summary, limit=4)
    events = [
        ev_key
        for ev_key, phrases in _EVENT_TOPIC_ALIASES
        if any(ph in low for ph in phrases)
    ]
    pairs: set[tuple[str, str]] = set()
    for h in hids:
        for ev in events:
            pairs.add((h, ev))
    if "wildcard_final" in events:
        pairs.add(("*", "wildcard_final"))
    if "items_removal" in events:
        pairs.add(("*", "items_removal"))
    if "m7_skins" in events and ("lapu_lapu" in hids or "grock" in hids):
        pairs.add(("lapu_lapu", "m7_skins"))
        pairs.add(("grock", "m7_skins"))
    if "oni_kabuto" in events:
        pairs.add(("aldous", "oni_kabuto"))
    return pairs


def _title_tokens(title: str) -> set[str]:
    norm = re.sub(r"[^\wáéíóúñü]+", " ", (title or "").lower())
    return {w for w in norm.split() if len(w) >= 3 and w not in _STOPWORDS_DEDUP}


def _is_similar_topic(
    title: str,
    summary: str,
    existing_tokens: list[set[str]],
    existing_pairs: set[tuple[str, str]],
) -> bool:
    pairs = _extract_topic_pairs(title, summary)
    if pairs and (pairs & existing_pairs):
        return True
    toks = _title_tokens(title)
    if len(toks) >= 3:
        for ex in existing_tokens:
            if len(ex) < 3:
                continue
            inter = len(toks & ex)
            if inter >= 3 and (inter / max(1, len(toks | ex))) >= 0.45:
                return True
    return False


def _canonical_image_sig(image_field: str) -> str:
    raw = (image_field or "").strip()
    if not raw:
        return ""
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and isinstance(parsed.get("urls"), list):
            urls = sorted(str(u).strip() for u in parsed["urls"] if u)
            return "|".join(urls)
    except Exception:
        pass
    return raw


def fetch_existing_remote_dedup(supabase_url: str, public_key: str) -> tuple[set[str], set[str], set[str], set[str], list[set[str]], set[tuple[str, str]]]:
    """Lee últimos 250 posts remotos para deduplicar por YT, TikTok, imagen, tokens y tema."""
    yt_ids: set[str] = set()
    tt_ids: set[str] = set()
    img_sigs: set[str] = set()
    titles: set[str] = set()
    title_toks: list[set[str]] = []
    topic_pairs: set[tuple[str, str]] = set()
    url = f"{supabase_url.rstrip('/')}/rest/v1/forum_posts?select=youtube_id,title,image_url&order=created_at.desc&limit=250"
    for attempt in range(2):
        try:
            status, payload = _http_json("GET", url, headers={"apikey": public_key}, timeout_s=10.0)
            if status < 400 and isinstance(payload, list):
                for r in payload:
                    yid = str(r.get("youtube_id") or "").strip()
                    if yid:
                        yt_ids.add(yid)
                    imf = str(r.get("image_url") or "").strip()
                    if imf:
                        if "tiktok" in imf.lower():
                            tid = _extract_tiktok_id(imf)
                            if tid:
                                tt_ids.add(tid)
                            else:
                                try:
                                    j = json.loads(imf)
                                    tid2 = str((j.get("meta") or {}).get("tiktok_id") or "").strip()
                                    if tid2:
                                        tt_ids.add(tid2)
                                except Exception:
                                    pass
                        else:
                            sig = _canonical_image_sig(imf)
                            if sig:
                                img_sigs.add(sig)
                    t = str(r.get("title") or "").strip()
                    if t:
                        titles.add(t.lower())
                        toks = _title_tokens(t)
                        if toks:
                            title_toks.append(toks)
                        topic_pairs.update(_extract_topic_pairs(t))
                return yt_ids, tt_ids, img_sigs, titles, title_toks, topic_pairs
            print(f"[WARN] Lectura remota de dedup devolvió HTTP {status}.")
            return yt_ids, tt_ids, img_sigs, titles, title_toks, topic_pairs
        except Exception as exc:
            if attempt == 0:
                continue
            print(f"[WARN] No se pudo leer forum_posts remoto ({exc}); usando solo estado local.")
    return yt_ids, tt_ids, img_sigs, titles, title_toks, topic_pairs


def select_diverse_candidates(
    candidates: list[CandidateItem],
    max_posts: int,
    *,
    recent_sources: list[str] | None = None,
    max_per_source: int = 2,
    min_editorial: int = 0,
) -> list[CandidateItem]:
    """Elige candidatos sin repetir tema ni imagen, rotando fuentes y asegurando contenido no-video.

    - Garantiza al menos `min_editorial` publicaciones de imagen/meta/draft/noticias/parche/app
      dentro del lote cuando hay disponibilidad.
    - Bloquea que entren 2 videos del mismo `(héroe, evento)` o título muy similar en la misma ronda.
    """
    recent_counts: dict[str, int] = {}
    for s in (recent_sources or [])[-12:]:
        k = (s or "").strip().lower()
        if k:
            recent_counts[k] = recent_counts.get(k, 0) + 1

    editorial_kinds = ("meta", "draft", "news", "patch", "article")

    def _effective_rank(c: CandidateItem) -> tuple[int, datetime]:
        penalty = min(45, recent_counts.get(c.source_name.strip().lower(), 0) * 15)
        kind_bonus = 14 if c.source_kind in editorial_kinds else 0
        img_bonus = 6 if (c.image_url and not c.youtube_id) else 0
        return (c.score + kind_bonus + img_bonus - penalty, c.published_at)

    ranked = sorted(candidates, key=_effective_rank, reverse=True)
    selected: list[CandidateItem] = []
    chosen_keys: set[str] = set()
    used_cats: set[str] = set()
    source_counts: dict[str, int] = {}
    chosen_tokens: list[set[str]] = []
    chosen_pairs: set[tuple[str, str]] = set()
    chosen_imgs: set[str] = set()

    def _conflicts(c: CandidateItem) -> bool:
        if c.dedup_key in chosen_keys:
            return True
        if c.source_kind not in ("tiktok", "youtube") and c.image_url:
            sig = _canonical_image_sig(c.image_url)
            if sig and sig in chosen_imgs:
                return True
        return _is_similar_topic(c.raw_title, c.raw_summary, chosen_tokens, chosen_pairs)

    def _add(c: CandidateItem) -> None:
        sk = c.source_name.strip().lower()
        selected.append(c)
        chosen_keys.add(c.dedup_key)
        used_cats.add(c.category)
        source_counts[sk] = source_counts.get(sk, 0) + 1
        toks = _title_tokens(c.raw_title)
        if toks:
            chosen_tokens.append(toks)
        chosen_pairs.update(_extract_topic_pairs(c.raw_title, c.raw_summary))
        if c.source_kind not in ("tiktok", "youtube") and c.image_url:
            sig = _canonical_image_sig(c.image_url)
            if sig:
                chosen_imgs.add(sig)

    # Pasada 0: asegurar al menos `min_editorial` posts de imagen/meta/draft/noticias/app
    if min_editorial > 0:
        for c in ranked:
            if len(selected) >= min(max_posts, min_editorial):
                break
            if c.source_kind in editorial_kinds and not _conflicts(c):
                _add(c)

    # Pasada 1: 1 por canal Y 1 por categoría
    for c in ranked:
        if len(selected) >= max_posts:
            break
        sk = c.source_name.strip().lower()
        if source_counts.get(sk, 0) == 0 and c.category not in used_cats and not _conflicts(c):
            _add(c)
    # Pasada 2: 1 por canal aunque se repita categoría
    if len(selected) < max_posts:
        for c in ranked:
            if len(selected) >= max_posts:
                break
            sk = c.source_name.strip().lower()
            if source_counts.get(sk, 0) == 0 and not _conflicts(c):
                _add(c)
    # Pasada 3: respaldo estricto (máx. 2 del mismo canal si faltan fuentes nuevas)
    if len(selected) < max_posts:
        for c in ranked:
            if len(selected) >= max_posts:
                break
            sk = c.source_name.strip().lower()
            if source_counts.get(sk, 0) < max_per_source and not _conflicts(c):
                _add(c)
    return selected


def publish_to_supabase(
    item: CandidateItem,
    *,
    supabase_url: str,
    service_role_key: str,
    pin_first: bool = False,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": "kavo_" + re.sub(r"[^a-zA-Z0-9_]", "_", item.dedup_key)[:48],
        "author_name": KAVO_AUTHOR_NAME,
        "handle": KAVO_HANDLE,
        "avatar_color": KAVO_AVATAR_COLOR,
        "category": item.category if item.category in ("general", "m8", "skins", "parches", "videos", "estrategia") else "general",
        "title": item.draft_title[:140],
        "body": item.draft_body[:2000],
        "youtube_id": item.youtube_id or None,
        "youtube_author": (item.youtube_author[:80] if item.youtube_author else None),
        "image_url": (item.image_url or None),
        "banner_tag": item.banner_tag[:60],
        "banner_title": item.banner_title[:60],
        "is_trending": True,
        "is_pinned": pin_first,
    }
    headers = {
        "apikey": service_role_key,
        "Authorization": f"Bearer {service_role_key}",
        "Prefer": "return=representation,resolution=ignore-duplicates",
    }
    status, payload = _http_json(
        "POST",
        f"{supabase_url.rstrip('/')}/rest/v1/forum_posts",
        headers=headers,
        body=row,
        timeout_s=12.0,
    )
    if status >= 400:
        raise RuntimeError(f"Supabase rechazó publicación (HTTP {status}): {payload}")
    return payload[0] if isinstance(payload, list) and payload else row


def send_discord_summary(webhook_url: str, published: list[CandidateItem]) -> None:
    if not webhook_url or not published:
        return
    embeds = []
    for c in published[:5]:
        embeds.append(
            {
                "title": f"🤖 Kavo publicó en MOBACHAT · {c.category.upper()}",
                "description": f"**{c.draft_title}**\n{c.draft_body[:260]}…",
                "url": c.source_url,
                "color": 0x38BDF8,
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        )
    _http_json(
        "POST",
        webhook_url,
        body={"username": "Kavo · MOBACHAT Bot", "embeds": embeds},
        timeout_s=12.0,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Kavo Bot curador de noticias/videos para MOBACHAT")
    parser.add_argument("--dry-run", action="store_true", help="Investiga y redacta sin publicar ni guardar estado")
    parser.add_argument("--publish", action="store_true", help="Publica en Supabase usando SUPABASE_SERVICE_ROLE_KEY")
    parser.add_argument("--max-posts", type=int, default=5, help="Máximo de publicaciones YouTube/noticias/imágenes por corrida (default: 5)")
    parser.add_argument("--max-tiktok", type=int, default=4, help="Máximo de videos TikTok por corrida (default: 4)")
    parser.add_argument("--days", type=int, default=7, help="Ventana de días hacia atrás (default: 7)")
    parser.add_argument("--include-news-json", action="store_true", help="También incluye items recientes de data/news.json")
    parser.add_argument("--json-out", default="", help="Opcional: guarda el borrador completo en un archivo JSON")
    args = parser.parse_args()

    max_posts = max(1, min(10, int(args.max_posts)))
    max_tiktok = max(0, min(10, int(args.max_tiktok)))
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, int(args.days)))
    supabase_url = os.environ.get("SUPABASE_URL", DEFAULT_SUPABASE_URL).strip() or DEFAULT_SUPABASE_URL
    public_key = os.environ.get("SUPABASE_PUBLISHABLE_KEY", DEFAULT_SUPABASE_PUBLIC_KEY).strip() or DEFAULT_SUPABASE_PUBLIC_KEY
    service_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    discord_webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()

    do_publish = bool(args.publish and not args.dry_run)
    if do_publish and not service_key:
        print("[ERROR] Falta SUPABASE_SERVICE_ROLE_KEY para --publish. Usa --dry-run para previsualizar.")
        return 1

    state = load_state()
    seen_keys = set(str(k) for k in (state.get("posted_keys") or []))
    remote_yt, remote_tt, remote_imgs, remote_titles, remote_toks, remote_pairs = fetch_existing_remote_dedup(supabase_url, public_key)
    print(
        f"[Kavo] En foro remoto: {len(remote_yt)} YT, {len(remote_tt)} TT, "
        f"{len(remote_imgs)} imgs, {len(remote_titles)} títulos | estado local: {len(seen_keys)}"
    )
    recent_sources = [str(s) for s in (state.get("recent_sources") or []) if str(s).strip()]

    candidates: list[CandidateItem] = []
    # Transmisiones / finales oficiales destacadas en español (se publican una sola vez si no están en el foro)
    candidates.append(
        CandidateItem(
            dedup_key="yt:fOYqfyb_ZlQ",
            source_kind="youtube",
            source_name="Mobile Legends: Bang Bang Español",
            source_url="https://www.youtube.com/watch?v=fOYqfyb_ZlQ",
            published_at=datetime.now(timezone.utc),
            raw_title="[EN VIVO] M8 WILD CARD Día 4 | Final Cross Group (SSP vs FUT Esports)",
            raw_summary=(
                "Gran final del Cross Group del M8 Wild Card en español: Saigon Phantom (SSP) vs "
                "FUT Esports (FUT), serie al mejor de 5 (Bo5) por el último boleto al Main Stage del "
                "Campeonato Mundial M8. Transmisión oficial de Mobile Legends: Bang Bang Español."
            ),
            category="m8",
            banner_tag="FINAL WILD CARD · M8",
            banner_title="M8 WILD CARD · DÍA 4",
            youtube_id="fOYqfyb_ZlQ",
            youtube_author="Mobile Legends: Bang Bang Español",
            image_url="",
            score=160,
            extra={"lang": "es", "is_third_party": False, "source_tag": "mlbb_latam_live"},
        )
    )
    candidates.extend(fetch_meta_and_draft_candidates())
    candidates.extend(fetch_youtube_candidates(cutoff))
    candidates.extend(fetch_tiktok_candidates(cutoff))
    candidates.extend(fetch_fandom_patch_candidate())
    candidates.extend(fetch_web_article_candidates(cutoff))
    if args.include_news_json:
        candidates.extend(fetch_local_news_candidates(cutoff))

    fresh: list[CandidateItem] = []
    for c in candidates:
        if c.dedup_key in seen_keys:
            continue
        if c.youtube_id and c.youtube_id in remote_yt:
            continue
        if c.source_kind == "tiktok":
            tid = str(c.extra.get("tiktok_id") or "")
            if tid and tid in remote_tt:
                continue
        if c.source_kind not in ("youtube", "tiktok") and c.image_url:
            if _canonical_image_sig(c.image_url) in remote_imgs:
                continue
        if c.raw_title.strip().lower() in remote_titles:
            continue
        # Evita republicar el parche 2.2.38 si ya existe un post de parche 2.2.38 en remoto
        if c.source_kind == "patch":
            ver = str(c.extra.get("patch_version") or "")
            if ver and any(ver in t for t in remote_titles):
                continue
        # Bloqueo inteligente de temas duplicados ES+EN (ej. Aldous Oni Kabuto, M7 Lapu-Lapu/Grock, Freya M8)
        if _is_similar_topic(c.raw_title, c.raw_summary, remote_toks, remote_pairs):
            continue
        fresh.append(c)

    fresh_tiktok = [c for c in fresh if c.source_kind == "tiktok"]
    fresh_main = [c for c in fresh if c.source_kind != "tiktok"]
    print(
        f"[Kavo] Encontrados {len(candidates)} items recientes -> "
        f"{len(fresh_main)} YouTube/noticias/imágenes/meta + {len(fresh_tiktok)} TikTok LatAm nuevos sin duplicar"
    )
    min_ed = 1 if max_posts >= 3 else 0
    chosen_main = select_diverse_candidates(
        fresh_main,
        max_posts=max_posts,
        recent_sources=recent_sources,
        min_editorial=min_ed,
    )
    chosen_tiktok = select_diverse_candidates(fresh_tiktok, max_posts=max_tiktok, recent_sources=recent_sources) if max_tiktok > 0 else []
    chosen = [*chosen_main, *chosen_tiktok]
    if not chosen:
        print("[Kavo] Sin novedades pendientes por publicar.")
        return 0

    for c in chosen:
        ai_draft = draft_with_gemini(c, gemini_key) if gemini_key else None
        if ai_draft is not None:
            c.draft_title, c.draft_body = ai_draft
            c.extra["writer"] = f"gemini:{DEFAULT_GEMINI_MODEL}"
        else:
            c.draft_title, c.draft_body = draft_template(c)
            c.extra["writer"] = "template_es"

    preview_payload = [
        {
            "dedup_key": c.dedup_key,
            "category": c.category,
            "author_name": KAVO_AUTHOR_NAME,
            "handle": KAVO_HANDLE,
            "source_kind": c.source_kind,
            "source_url": c.source_url,
            "published_at": c.published_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "score": c.score,
            "writer": c.extra.get("writer"),
            "title": c.draft_title,
            "body": c.draft_body,
            "youtube_id": c.youtube_id,
            "youtube_author": c.youtube_author,
            "image_url": c.image_url or c.extra.get("thumbnail_url", ""),
            "banner_tag": c.banner_tag,
            "banner_title": c.banner_title,
        }
        for c in chosen
    ]

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(preview_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== BORRADORES GENERADOS POR KAVO ===")
    for idx, p in enumerate(preview_payload, 1):
        print(f"\n[{idx}] [{p['category'].upper()}] ({p['score']} pts · {p['writer']}) · {p['published_at'][:10]}")
        print(f"    Título : {p['title']}")
        print(f"    Fuente : {p['source_url']}")
        if p["youtube_id"]:
            print(f"    YouTube: {p['youtube_id']} ({p['youtube_author']})")
        elif p["image_url"]:
            print(f"    Imagen : {p['image_url']}")
        print(f"    Cuerpo :\n      " + p["body"].replace("\n", "\n      "))

    if not do_publish:
        print("\n[DRY-RUN] Nada fue publicado en Supabase ni guardado en estado.")
        return 0

    published: list[CandidateItem] = []
    for c in chosen:
        try:
            publish_to_supabase(c, supabase_url=supabase_url, service_role_key=service_key)
            published.append(c)
            seen_keys.add(c.dedup_key)
            print(f"[OK] Publicado en MOBACHAT: {c.dedup_key} -> {c.draft_title}")
        except Exception as exc:
            print(f"[ERROR] No se pudo publicar {c.dedup_key}: {exc}")

    if published:
        state["posted_keys"] = list(seen_keys)
        state["recent_sources"] = [*recent_sources, *(c.source_name for c in published)][-20:]
        state["last_run_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        save_state(state)
        if discord_webhook:
            try:
                send_discord_summary(discord_webhook, published)
            except Exception as exc:
                print(f"[WARN] Discord webhook falló: {exc}")
    if do_publish and chosen and not published:
        print("[ERROR] No se pudo publicar ningún elemento en Supabase.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
