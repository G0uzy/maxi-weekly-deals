"""Analyse des rabais Maxi et génération d'idées de meal prep via Google Gemini."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from google import genai
from google.genai import types

from src.scraper import FlyerMetadata

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.5-flash-lite"

SYSTEM_INSTRUCTION = """Tu es un nutritionniste-économe expert des épiceries canadiennes et québécoises (Maxi, Super C, IGA, Metro, Provigo, etc.) et de leurs programmes de fidélité (PC Optimum, Scène+, Moi, Prix Membre).
Ta mission : analyser le circulaire hebdomadaire fourni en JSON, repérer les meilleurs rabais alignés sur le profil alimentaire de l'utilisateur (meal prep riche en protéines et économique), et rédiger un rapport clair, concis et lisible sur mobile en français.

Règles strictes :
1. N'INVENTE JAMAIS de produit ni de prix. Utilise EXCLUSIVEMENT les articles présents dans le JSON fourni.
2. Si un article possède `pre_price_text` (ex: "Prix Membre*"), `sale_story` (ex: points fidélité ou économies membres), `post_price_text` (ex: "/lb"), `description` (ex: prix au kg, "Format Club") ou une condition multi-achat (ex: "2/5 $"), MENTIONNE-LE CLAIREMENT.
3. Compare les prix avec les `prix_cibles` du profil et signale les vraies aubaines (ex: ⭐ Sous le prix cible).
4. Respecte les exclusions du profil (ignore les produits ultra-transformés chers, plats préparés surgelés, friandises, boissons gazeuses, alcool).
5. Formate la réponse en Markdown propre, structuré et facile à scanner sur téléphone.
6. Ne mets pas de bloc ```markdown autour de ta réponse : retourne directement le Markdown brut.
"""


def _build_prompt(
    items: list[dict[str, Any]],
    profile: dict[str, Any],
    flyer: FlyerMetadata,
) -> str:
    profile_json = json.dumps(profile, ensure_ascii=False, indent=2)
    items_json = json.dumps(items, ensure_ascii=False, separators=(",", ":"))

    return f"""Voici le contexte de la semaine :
- Magasin : {flyer.merchant} (code postal {flyer.postal_code})
- Circulaire : {flyer.name}
- Dates de validité : du {flyer.valid_from} au {flyer.valid_to}
- Nombre d'articles alimentaires pré-filtrés : {len(items)}

### Profil alimentaire et prix cibles de l'utilisateur
```json
{profile_json}
```

### Articles en rabais cette semaine (JSON nettoyé)
```json
{items_json}
```

### Format de réponse attendu (Markdown strict)
Commence par une ligne courte indiquant la période de validité du circulaire et un verdict en 1 phrase sur la qualité des rabais protéines de cette semaine.
Ensuite, structure exactement en 3 sections :

## 🔥 Top Protéines
Liste à puces des meilleurs rabais protéines de la semaine, triés du meilleur au moins bon ratio protéines/prix.
Pour chaque item : **Nom du produit** — **Prix** (avec prix unitaire `/lb` ou `/kg` si disponible, mention **PC Optimum** ou **multi-achat** si applicable, et comparaison au prix cible).

## 🥦 Accompagnements & Essentiels
Liste à puces concise des meilleurs rabais pour les légumes, fruits (ex: bananes), féculents (riz, pâtes, pommes de terre, pain/tortillas) et produits laitiers/essentiels de garde-manger pertinents pour du meal prep.

## 🍳 Idées de Meal Prep (5 à 10 portions)
Propose **2 à 3 idées de meal prep** riches en protéines basées **uniquement** sur les rabais listés ci-dessus (en supposant seulement des condiments de base déjà à la maison : huile, sel, poivre, épices, sauce soya).
Pour chaque idée :
- **Titre de la recette** (ex: *~6-8 portions · ~X,XX $/portion*)
- **Ingrédients en rabais utilisés** (avec leurs prix du circulaire)
- **Préparation express** en 2-3 phrases max (pratique pour cuisiner en lot le dimanche).
"""


def analyze_deals(
    items: list[dict[str, Any]],
    profile: dict[str, Any],
    flyer: FlyerMetadata,
    api_key: str | None = None,
    model: str | None = None,
) -> str:
    """Envoie les rabais pré-filtrés et le profil utilisateur à Gemini et retourne le rapport Markdown."""
    if not items:
        raise ValueError("Aucun article alimentaire à analyser.")

    resolved_key = (api_key or os.getenv("GEMINI_API_KEY") or "").strip()
    if not resolved_key:
        raise RuntimeError(
            "Variable d'environnement GEMINI_API_KEY manquante. "
            "Ajoutez votre clé API Google Gemini dans .env ou les secrets GitHub."
        )

    resolved_model = (model or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL).strip()
    logger.info(
        "Envoi de %d articles à Gemini (%s) pour analyse et génération du meal prep...",
        len(items),
        resolved_model,
    )

    client = genai.Client(api_key=resolved_key)
    prompt = _build_prompt(items=items, profile=profile, flyer=flyer)

    response = client.models.generate_content(
        model=resolved_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            temperature=0.3,
        ),
    )

    markdown_report = (response.text or "").strip()
    if not markdown_report:
        raise RuntimeError("Gemini a retourné une réponse vide.")

    # Nettoyage défensif au cas où le modèle entourerait sa réponse de balises markdown
    if markdown_report.startswith("```markdown"):
        markdown_report = markdown_report[len("```markdown") :].strip()
    if markdown_report.startswith("```"):
        markdown_report = markdown_report[3:].strip()
    if markdown_report.endswith("```"):
        markdown_report = markdown_report[:-3].strip()

    logger.info("Rapport Gemini généré (%d caractères).", len(markdown_report))
    return markdown_report
