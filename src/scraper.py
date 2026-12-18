"""Récupération et pré-filtrage du circulaire Maxi via l'API JSON de Flipp."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import re
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

FLIPP_BASE_URL = "https://backflipp.wishabi.com/flipp"
DEFAULT_TIMEOUT = 15

# Catégories Flipp (_L1) clairement hors-alimentation
EXCLUDED_L1_CATEGORIES = {
    "Animals & Pet Supplies",
    "Apparel & Accessories",
    "Baby & Toddler",
    "Electronics",
    "Furniture",
    "Hardware",
    "Health & Beauty",
    "Home & Garden",
    "Luggage & Bags",
    "Media",
    "Office Supplies",
    "Sporting Goods",
    "Toys & Games",
    "Vehicles & Parts",
}

# Expressions régulières ciblées (avec frontières de mots pour éviter les faux positifs
# comme "basa" / "bass" ou "emballage multiple") pour filtrer les articles non alimentaires.
NON_FOOD_PATTERNS = [
    # Pharmacie, hygiène et soins personnels
    r"\bdentifrices?\b",
    r"\btoothpaste\b",
    r"\bbrosses?\s+à\s+dents\b",
    r"\btoothbrush(?:es)?\b",
    r"\bpoligrip\b",
    r"\bshampoings?\b",
    r"\bshampoos?\b",
    r"\brevitalisants?\b",
    r"\bsavons?\b",
    r"\bsoaps?\b",
    r"\bbody\s+wash\b",
    r"\bnettoyants?\s+pour\s+le\s+corps\b",
    r"\bdéodorants?\b",
    r"\bdeodorants?\b",
    r"\bvaporisateurs?\s+à\s+sec\b",
    r"\brasoirs?\b",
    r"\brazors?\b",
    r"\bcouches?\b",
    r"\bdiapers?\b",
    r"\btampons?\b",
    r"\bprotège-dessous\b",
    r"\bliners\b",
    r"\bmouchoirs?\b",
    r"\bkleenex\b",
    r"\badvil\b",
    r"\btylenol\b",
    r"\bibuprofène\b",
    r"\bacétaminophène\b",
    r"\bvitamines?\b",
    r"\blotions?\b",
    r"\bmaquillage\b",
    r"\bmascara\b",
    # Produits ménagers et papier
    r"\bpapier\s+hygiénique\b",
    r"\btoilet\s+paper\b",
    r"\bessuie-tout\b",
    r"\bpaper\s+towels?\b",
    r"\bserviettes?\s+sans\s+nom\b",
    r"\bserviettes?\s+de\s+table\b",
    r"\bnapkins?\b",
    r"\bdétergents?\b",
    r"\blessive\b",
    r"\blaundry\b",
    r"\bassouplissants?\b",
    r"\blave-vaisselle\b",
    r"\bdishwasher\b",
    r"\bvaisselle\b",
    r"\bnettoyants?\s+tout\s+usage\b",
    r"\beffaceurs?\s+magiques?\b",
    r"\bassainisseurs?\b",
    r"\bfebreze\b",
    r"\bair\s+fresheners?\b",
    r"\beau\s+de\s+javel\b",
    r"\bsacs?\s+à\s+ordures\b",
    r"\bgarbage\s+bags?\b",
    r"\bpapier\s+d'aluminium\b",
    r"\bpiles?\b",
    r"\bbatteries\b",
    r"\bbougies?\b",
    # Animaux de compagnie
    r"\bpour\s+chiens?\b",
    r"\bpour\s+chats?\b",
    r"\blitière\b",
    r"\bgâteries\s+(?:dentaires\s+)?pour\b",
    r"\bmeow\s+mix\b",
    r"\bmilk\s+bone\b",
    r"\bwhiskas\b",
    r"\bpedigree\b",
    r"\bpurina\b",
    r"\bfriskies\b",
    r"\bgreenie\b",
    r"\bdentastix\b",
    # Maison, fleurs, articles promotionnels, alcool
    r"\bpoinsettias?\b",
    r"\bbouquets?\s+de\s+fleurs\b",
    r"\bcollection\s+de\s+couteaux\b",
    r"\bbatterie\s+de\s+cuisine\b",
    r"\bcartes?-cadeaux?\b",
    r"\bgift\s+cards?\b",
    r"\bbières?\b",
    r"\bcaisse\s+de\s+\d+\s+canettes\b",
    r"^\s*vin\b",
    r"\bvin\s+(?:rouge|blanc|rosé)\b",
    r"\b(?:budweiser|bud\s+light|sleeman|michelob|corona|stella\s+artois|heineken|coors|molson)\b",
]

NON_FOOD_REGEX = re.compile("|".join(NON_FOOD_PATTERNS), re.IGNORECASE)

# Bannières purement graphiques présentes dans le circulaire sans produit réel
BANNER_NAMES = {"pc optimum", "fresh", "frais", "circulaire", "maxi", "aubaines"}

# Détection de prix unitaire dans la description ou le texte de prix
UNIT_PRICE_REGEX = re.compile(
    r"(\d+[.,]\d+\s*\$?\s*/\s*(?:kg|lb|100\s*g|100\s*ml|l|un\.?)|/\s*(?:kg|lb|100\s*g|100\s*ml|ch\.?|ea\.?))",
    re.IGNORECASE,
)


@dataclass
class FlyerMetadata:
    """Métadonnées du circulaire actif récupéré depuis Flipp."""

    flyer_id: int
    name: str
    merchant: str
    merchant_id: int | None
    valid_from: str
    valid_to: str
    postal_code: str


@dataclass
class ScrapeResult:
    """Résultat structuré du scraping et du pré-filtrage."""

    flyer: FlyerMetadata
    total_raw_items: int
    filtered_items: list[dict[str, Any]] = field(default_factory=list)
    removed_non_food: int = 0
    removed_banners: int = 0


def normalize_postal_code(postal_code: str) -> str:
    """Nettoie un code postal canadien au format attendu par Flipp (ex: 'H1A1A1')."""
    cleaned = re.sub(r"\s+", "", postal_code.strip().upper())
    if not cleaned:
        raise ValueError("Le code postal ne peut pas être vide.")
    return cleaned


def _build_session() -> requests.Session:
    """Crée une session HTTP réutilisable avec retries automatiques."""
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=16, pool_maxsize=16)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json",
        }
    )
    return session


def _parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _short_date(value: str | None) -> str | None:
    """Convertit une date ISO en 'YYYY-MM-DD' pour économiser des tokens."""
    if not value:
        return None
    return value[:10]


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text or None


def _parse_price(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    text = str(value).strip().replace("$", "").replace(",", ".")
    try:
        return round(float(text), 2)
    except ValueError:
        return None


def _extract_unit_price(
    post_price_text: str | None,
    description: str | None,
    current_price: float | None,
) -> str | None:
    """Extrait un prix unitaire lisible (ex: '6.99 $/lb | 15,41/kg') s'il est présent."""
    parts: list[str] = []
    if post_price_text and re.search(r"/(?:lb|kg|100\s*g|100\s*ml|ch\.?|ea\.?)", post_price_text, re.I):
        if current_price is not None:
            parts.append(f"{current_price:.2f} ${post_price_text.strip()}")
        else:
            parts.append(post_price_text.strip())

    if description:
        for match in UNIT_PRICE_REGEX.findall(description):
            cleaned = match.strip()
            if cleaned and cleaned not in " ".join(parts):
                parts.append(cleaned)

    return " | ".join(parts) if parts else None


def find_active_flyer(
    session: requests.Session,
    postal_code: str,
    merchant: str = "Maxi",
    locale: str = "fr-ca",
) -> FlyerMetadata:
    """Trouve le circulaire actif le plus pertinent pour le marchand et le code postal."""
    norm_postal = normalize_postal_code(postal_code)
    masked_postal = f"{norm_postal[:3]}***" if len(norm_postal) >= 3 else "***"
    url = f"{FLIPP_BASE_URL}/flyers"
    params = {"locale": locale, "postal_code": norm_postal}

    logger.info("Recherche du circulaire %s (secteur %s)...", merchant, masked_postal)
    resp = session.get(url, params=params, timeout=DEFAULT_TIMEOUT)
    resp.raise_for_status()
    payload = resp.json()

    flyers = payload.get("flyers", [])
    matching = [
        f
        for f in flyers
        if str(f.get("merchant", "")).strip().lower() == merchant.strip().lower()
    ]
    if not matching:
        matching = [
            f
            for f in flyers
            if merchant.strip().lower() in str(f.get("merchant", "")).strip().lower()
        ]

    if not matching:
        raise RuntimeError(
            f"Aucun circulaire trouvé pour '{merchant}' au code postal {norm_postal}."
        )

    now = datetime.now(timezone.utc)

    def _flyer_rank(f: dict[str, Any]) -> tuple[int, int, int, float]:
        vf = _parse_iso_dt(f.get("valid_from"))
        vt = _parse_iso_dt(f.get("valid_to"))
        is_currently_valid = int(bool(vf and vt and vf <= now <= vt))
        categories = [str(c).lower() for c in (f.get("categories") or [])]
        is_grocery = int("groceries" in categories or "weekly" in str(f.get("name", "")).lower())
        priority = int(f.get("priority") or 0)
        vf_ts = vf.timestamp() if vf else 0.0
        return (is_currently_valid, is_grocery, priority, vf_ts)

    best = max(matching, key=_flyer_rank)
    metadata = FlyerMetadata(
        flyer_id=int(best["id"]),
        name=str(best.get("name") or "Circulaire hebdomadaire"),
        merchant=str(best.get("merchant") or merchant),
        merchant_id=int(best["merchant_id"]) if best.get("merchant_id") is not None else None,
        valid_from=_short_date(best.get("valid_from")) or "",
        valid_to=_short_date(best.get("valid_to")) or "",
        postal_code=norm_postal,
    )
    logger.info(
        "Circulaire trouvé : #%s (%s) — valide du %s au %s",
        metadata.flyer_id,
        metadata.name,
        metadata.valid_from,
        metadata.valid_to,
    )
    return metadata


def _fetch_search_index(
    session: requests.Session,
    postal_code: str,
    merchant: str,
    flyer_id: int,
    locale: str = "fr-ca",
) -> dict[int, dict[str, Any]]:
    """Interroge /flipp/items/search pour obtenir les catégories (_L1/_L2) et métadonnées."""
    url = f"{FLIPP_BASE_URL}/items/search"
    params = {"locale": locale, "postal_code": postal_code, "q": merchant}
    try:
        resp = session.get(url, params=params, timeout=DEFAULT_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as exc:
        logger.warning("Impossible de charger l'index de recherche Flipp : %s", exc)
        return {}

    index: dict[int, dict[str, Any]] = {}
    for item in data.get("items", []):
        item_flyer_id = item.get("flyer_id")
        merchant_name = str(item.get("merchant_name") or "").strip().lower()
        if item_flyer_id == flyer_id or merchant_name == merchant.strip().lower():
            item_id = item.get("id") or item.get("flyer_item_id")
            if item_id is not None:
                index[int(item_id)] = item
    logger.info("Index /items/search : %d articles %s récupérés.", len(index), merchant)
    return index


def _fetch_flyer_items(
    session: requests.Session,
    flyer_id: int,
    locale: str = "fr-ca",
) -> list[dict[str, Any]]:
    """Récupère l'ensemble des articles du circulaire (sans la limite de 150 de /search)."""
    url = f"{FLIPP_BASE_URL}/flyers/{flyer_id}"
    resp = session.get(url, params={"locale": locale}, timeout=DEFAULT_TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    items = data.get("items", [])
    logger.info("Circulaire #%s : %d articles bruts récupérés.", flyer_id, len(items))
    return items


def _fetch_item_detail(
    session: requests.Session,
    item_id: int,
    locale: str = "fr-ca",
) -> dict[str, Any]:
    """Récupère les champs secondaires d'un article (description, price_text, pre_price_text, sale_story)."""
    url = f"{FLIPP_BASE_URL}/items/{item_id}"
    try:
        resp = session.get(url, params={"locale": locale}, timeout=DEFAULT_TIMEOUT)
        resp.raise_for_status()
        payload = resp.json()
        return payload.get("item") or {}
    except requests.RequestException as exc:
        logger.debug("Détail indisponible pour l'article %s : %s", item_id, exc)
        return {}


def _is_non_food(name: str, brand: str | None, search_meta: dict[str, Any]) -> bool:
    """Détermine si un article est clairement hors-catégorie alimentaire."""
    l1 = search_meta.get("_L1")
    if l1 and l1 in EXCLUDED_L1_CATEGORIES:
        return True

    combined = f"{name} {brand or ''}".strip()
    if NON_FOOD_REGEX.search(combined):
        return True

    return False


def _merge_item(
    raw_item: dict[str, Any],
    search_meta: dict[str, Any],
    detail_meta: dict[str, Any],
    flyer: FlyerMetadata,
) -> dict[str, Any] | None:
    """Fusionne les champs utiles en un dictionnaire compact prêt pour Gemini."""
    name = _clean_text(detail_meta.get("name") or raw_item.get("name") or search_meta.get("name"))
    if not name or name.lower() in BANNER_NAMES:
        return None

    current_price = _parse_price(
        detail_meta.get("current_price")
        if detail_meta.get("current_price") not in (None, "")
        else raw_item.get("price")
    )
    if current_price is None:
        current_price = _parse_price(search_meta.get("current_price"))

    original_price = _parse_price(
        detail_meta.get("original_price") or search_meta.get("original_price")
    )

    pre_price_text = _clean_text(
        detail_meta.get("pre_price_text") or search_meta.get("pre_price_text")
    )
    # Dans /items/{id}, le texte après le prix (ex: '/lb', '+tx') est stocké dans 'price_text'.
    post_parts = []
    for candidate in (detail_meta.get("price_text"), search_meta.get("post_price_text")):
        cleaned = _clean_text(candidate)
        if cleaned and cleaned not in post_parts:
            post_parts.append(cleaned)
    post_price_text = " ".join(post_parts) if post_parts else None

    description = _clean_text(detail_meta.get("description"))
    sale_story = _clean_text(detail_meta.get("sale_story") or search_meta.get("sale_story"))
    disclaimer = _clean_text(detail_meta.get("disclaimer_text"))

    # Écarter les bannières sans prix et sans offre texte/points (ex: 'fresh', 'pc optimum')
    if current_price is None and not sale_story and not pre_price_text and not description:
        return None

    # Vérification supplémentaire sur la description/catégorie détaillée pour les hors-catégories
    detail_category = _clean_text(detail_meta.get("category"))
    if detail_category and detail_category in EXCLUDED_L1_CATEGORIES:
        return None

    unit_price = _extract_unit_price(post_price_text, description, current_price)
    brand = _clean_text(detail_meta.get("brand") or raw_item.get("brand"))
    discount = detail_meta.get("percent_off") or raw_item.get("discount")

    valid_from = (
        _short_date(detail_meta.get("valid_from") or raw_item.get("valid_from"))
        or flyer.valid_from
    )
    valid_to = (
        _short_date(detail_meta.get("valid_to") or raw_item.get("valid_to"))
        or flyer.valid_to
    )

    # Garder uniquement les champs non nuls pour économiser des tokens LLM
    compact: dict[str, Any] = {"name": name}
    if brand and brand.lower() not in name.lower():
        compact["brand"] = brand
    if current_price is not None:
        compact["current_price"] = current_price
    if original_price is not None:
        compact["original_price"] = original_price
    if unit_price:
        compact["unit_price"] = unit_price
    if pre_price_text:
        compact["pre_price_text"] = pre_price_text
    if post_price_text:
        compact["post_price_text"] = post_price_text
    if description:
        compact["description"] = description
    if sale_story:
        compact["sale_story"] = sale_story
    if disclaimer:
        compact["disclaimer"] = disclaimer
    if discount is not None:
        compact["discount_pct"] = discount
    if valid_from and valid_from != flyer.valid_from:
        compact["valid_from"] = valid_from
    if valid_to and valid_to != flyer.valid_to:
        compact["valid_to"] = valid_to

    return compact


def scrape_maxi_deals(
    postal_code: str,
    merchant: str = "Maxi",
    locale: str = "fr-ca",
    enrich_details: bool = True,
    max_workers: int = 10,
) -> ScrapeResult:
    """Pipeline complet de scraping Flipp pour Maxi avec pré-filtrage alimentaire.

    1. Trouve le circulaire actif Maxi pour le code postal.
    2. Télécharge tous les articles du circulaire (/flyers/{id}) et les catégories (/items/search).
    3. Pré-filtre les articles hors-catégorie évidents (pharmacie, ménage, animaux, alcool...).
    4. Enrichit les articles alimentaires restants via /items/{id} pour récupérer
       `description`, `pre_price_text`, `price_text` (/lb, /kg, multi-achats) et `sale_story`
       (rabais et points Membres PC Optimum).
    """
    session = _build_session()
    try:
        flyer = find_active_flyer(
            session=session,
            postal_code=postal_code,
            merchant=merchant,
            locale=locale,
        )
        raw_items = _fetch_flyer_items(session, flyer.flyer_id, locale=locale)
        search_index = _fetch_search_index(
            session,
            postal_code=flyer.postal_code,
            merchant=flyer.merchant,
            flyer_id=flyer.flyer_id,
            locale=locale,
        )

        # Pré-filtrage rapide avant l'enrichissement détaillé
        candidates: list[tuple[dict[str, Any], dict[str, Any]]] = []
        removed_non_food = 0
        removed_banners = 0

        for raw in raw_items:
            name = _clean_text(raw.get("name"))
            if not name or name.lower() in BANNER_NAMES:
                removed_banners += 1
                continue

            item_id = int(raw["id"])
            search_meta = search_index.get(item_id, {})
            if _is_non_food(name, _clean_text(raw.get("brand")), search_meta):
                removed_non_food += 1
                continue

            candidates.append((raw, search_meta))

        logger.info(
            "Pré-filtrage initial : %d candidats alimentaires conservés (%d hors-catégorie, %d bannières retirées).",
            len(candidates),
            removed_non_food,
            removed_banners,
        )

        details_by_id: dict[int, dict[str, Any]] = {}
        if enrich_details and candidates:
            logger.info(
                "Enrichissement des champs secondaires (PC Optimum, prix unitaire, multi-achats) sur %d articles...",
                len(candidates),
            )
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                future_to_id = {
                    executor.submit(_fetch_item_detail, session, int(raw["id"]), locale): int(raw["id"])
                    for raw, _ in candidates
                }
                for future in as_completed(future_to_id):
                    item_id = future_to_id[future]
                    details_by_id[item_id] = future.result()

        cleaned_items: list[dict[str, Any]] = []
        seen_signatures: set[tuple[Any, ...]] = set()

        for raw, search_meta in candidates:
            item_id = int(raw["id"])
            detail_meta = details_by_id.get(item_id, {})
            merged = _merge_item(raw, search_meta, detail_meta, flyer)
            if merged is None:
                removed_banners += 1
                continue

            # Dédoublonnage simple sur nom + prix + texte promotionnel
            sig = (
                merged.get("name", "").lower(),
                merged.get("current_price"),
                merged.get("sale_story"),
                merged.get("pre_price_text"),
            )
            if sig in seen_signatures:
                continue
            seen_signatures.add(sig)
            cleaned_items.append(merged)

        logger.info(
            "Scraping terminé : %d articles alimentaires propres prêts pour l'analyse.",
            len(cleaned_items),
        )
        return ScrapeResult(
            flyer=flyer,
            total_raw_items=len(raw_items),
            filtered_items=cleaned_items,
            removed_non_food=removed_non_food,
            removed_banners=removed_banners,
        )
    finally:
        session.close()
