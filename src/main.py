"""Point d'entrée principal orchestrant le scraping, l'analyse Gemini et l'envoi Gmail."""

from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
import sys
from typing import Any

from dotenv import load_dotenv

from src.analyzer import analyze_deals
from src.notifier import build_email_subject, markdown_to_html, send_email
from src.scraper import ScrapeResult, scrape_maxi_deals

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROFILE_PATH = PROJECT_ROOT / "profile.json"
EXAMPLE_PROFILE_PATH = PROJECT_ROOT / "profile.example.json"


def configure_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )


def load_profile(profile_path: Path) -> dict[str, Any]:
    if profile_path.exists():
        with profile_path.open("r", encoding="utf-8") as fp:
            return json.load(fp)
    if profile_path == DEFAULT_PROFILE_PATH and EXAMPLE_PROFILE_PATH.exists():
        logging.getLogger("maxi_pipeline").warning(
            "profile.json introuvable : utilisation du modèle %s.",
            EXAMPLE_PROFILE_PATH.name,
        )
        with EXAMPLE_PROFILE_PATH.open("r", encoding="utf-8") as fp:
            return json.load(fp)
    raise FileNotFoundError(
        f"Fichier de profil introuvable : {profile_path}. "
        "Copiez profile.example.json vers profile.json pour configurer vos préférences."
    )


def _format_item_line(item: dict[str, Any]) -> str:
    parts = [item["name"]]
    if "current_price" in item:
        price_str = f"{item['current_price']:.2f} $"
        if item.get("post_price_text"):
            price_str += f" {item['post_price_text']}"
        if item.get("pre_price_text"):
            price_str = f"[{item['pre_price_text']}] {price_str}"
        parts.append(price_str)
    elif item.get("pre_price_text"):
        parts.append(f"[{item['pre_price_text']}]")

    extras = []
    if item.get("unit_price"):
        extras.append(f"unitaire: {item['unit_price']}")
    if item.get("description") and item.get("description") not in str(item.get("unit_price", "")):
        extras.append(item["description"])
    if item.get("sale_story"):
        extras.append(f"promo: {item['sale_story']}")
    if extras:
        parts.append(f"({' | '.join(extras)})")

    return " — ".join(parts)


def print_scrape_summary(result: ScrapeResult, max_preview: int = 25) -> None:
    """Affiche un résumé clair des rabais récupérés dans le terminal."""
    flyer = result.flyer
    pc_items = [
        it
        for it in result.filtered_items
        if any(
            kw in f"{it.get('pre_price_text', '')} {it.get('sale_story', '')}".lower()
            for kw in ("membre", "pc optimum", "pts")
        )
    ]
    unit_items = [it for it in result.filtered_items if it.get("unit_price")]

    print("\n" + "=" * 72)
    print(f"🛒 CIRCULAIRE {flyer.merchant.upper()} — {flyer.postal_code}")
    print(f"   {flyer.name}")
    print(f"   Validité : {flyer.valid_from} -> {flyer.valid_to} (flyer #{flyer.flyer_id})")
    print(
        f"   Articles : {result.total_raw_items} bruts -> {len(result.filtered_items)} alimentaires conservés "
        f"({result.removed_non_food} hors-catégorie, {result.removed_banners} bannières retirées)"
    )
    print(
        f"   Détails capturés : {len(pc_items)} offres PC Optimum / Membres, "
        f"{len(unit_items)} articles avec prix unitaire (/lb, /kg...)"
    )
    print("=" * 72)

    if pc_items:
        print("\n⭐ Aperçu d'offres Membres PC Optimum détectées :")
        for item in pc_items[:8]:
            print(f"  • {_format_item_line(item)}")

    print(f"\n📋 Aperçu des {min(max_preview, len(result.filtered_items))} premiers articles alimentaires :")
    for item in result.filtered_items[:max_preview]:
        print(f"  • {_format_item_line(item)}")
    print()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Récupère un circulaire d'épicerie via Flipp, analyse les rabais avec Gemini et envoie un courriel Gmail."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Exécute le pipeline sans envoyer de courriel (affiche le résultat dans le terminal).",
    )
    parser.add_argument(
        "--scrape-only",
        action="store_true",
        help="Exécute uniquement le scraping et le pré-filtrage Flipp sans appeler Gemini ni Gmail.",
    )
    parser.add_argument(
        "--no-enrich",
        action="store_true",
        help="Désactive l'enrichissement par article (/items/{id}) pour un test ultra-rapide.",
    )
    parser.add_argument(
        "--postal-code",
        type=str,
        default=None,
        help="Surcharge le code postal (ex: 'H1A 1A1'). Sinon lit POSTAL_CODE ou profile.json.",
    )
    parser.add_argument(
        "--merchant",
        type=str,
        default=None,
        help="Surcharge l'épicerie ciblée (ex: 'Maxi', 'Super C', 'IGA', 'Metro').",
    )
    parser.add_argument(
        "--profile",
        type=Path,
        default=DEFAULT_PROFILE_PATH,
        help="Chemin vers le fichier profile.json.",
    )
    parser.add_argument(
        "--save-json",
        type=Path,
        default=None,
        help="Sauvegarde les articles pré-filtrés dans un fichier JSON pour inspection.",
    )
    parser.add_argument(
        "--save-html",
        type=Path,
        default=None,
        help="Sauvegarde l'aperçu HTML du courriel généré dans un fichier local.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Active les logs détaillés (DEBUG).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    load_dotenv(PROJECT_ROOT / ".env")
    args = parse_args(argv)
    configure_logging(verbose=args.verbose)
    logger = logging.getLogger("maxi_pipeline")

    try:
        profile = load_profile(args.profile)
        store_cfg = profile.get("store", {})
        postal_code = (
            args.postal_code
            or os.getenv("POSTAL_CODE")
            or store_cfg.get("postal_code")
            or ""
        ).strip()
        if not postal_code:
            raise RuntimeError(
                "Code postal manquant : définissez POSTAL_CODE dans votre fichier .env "
                "(ou dans les secrets GitHub), passez --postal-code, ou remplissez "
                "store.postal_code dans profile.json."
            )
        merchant = (
            args.merchant
            or os.getenv("MERCHANT")
            or store_cfg.get("merchant")
            or "Maxi"
        ).strip()
        locale = (os.getenv("LOCALE") or store_cfg.get("locale") or "fr-ca").strip()

        # 1. Scraping Flipp + pré-filtrage
        scrape_result = scrape_maxi_deals(
            postal_code=postal_code,
            merchant=merchant,
            locale=locale,
            enrich_details=not args.no_enrich,
        )

        if args.save_json:
            args.save_json.write_text(
                json.dumps(
                    {
                        "flyer": scrape_result.flyer.__dict__,
                        "items": scrape_result.filtered_items,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            logger.info("Articles pré-filtrés sauvegardés dans %s", args.save_json)

        if args.scrape_only:
            print_scrape_summary(scrape_result)
            return 0

        # 2. Analyse via Gemini
        gemini_key = os.getenv("GEMINI_API_KEY")
        if args.dry_run and not gemini_key:
            logger.warning(
                "Mode --dry-run sans GEMINI_API_KEY : affichage du résumé de scraping uniquement. "
                "Définissez GEMINI_API_KEY dans .env pour tester aussi l'analyse Gemini."
            )
            print_scrape_summary(scrape_result)
            return 0

        report_md = analyze_deals(
            items=scrape_result.filtered_items,
            profile=profile,
            flyer=scrape_result.flyer,
            api_key=gemini_key,
        )

        subject = build_email_subject(scrape_result.flyer)

        if args.save_html:
            html_content = markdown_to_html(report_md, scrape_result.flyer)
            args.save_html.write_text(html_content, encoding="utf-8")
            logger.info("Aperçu HTML sauvegardé dans %s", args.save_html)

        # 3. Envoi Gmail (ou affichage terminal en dry-run)
        if args.dry_run:
            print_scrape_summary(scrape_result, max_preview=10)
            print("=" * 72)
            print(f"OBJET DU COURRIEL : {subject}")
            print("=" * 72)
            print(report_md)
            print("=" * 72)
            logger.info("Mode --dry-run terminé : aucun courriel envoyé.")
            return 0

        send_email(markdown_report=report_md, flyer=scrape_result.flyer)
        logger.info("Pipeline hebdomadaire Maxi complété avec succès.")
        return 0

    except KeyboardInterrupt:
        logger.warning("Exécution interrompue par l'utilisateur.")
        return 130
    except Exception as exc:
        logger.exception("Erreur fatale dans le pipeline Maxi : %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
