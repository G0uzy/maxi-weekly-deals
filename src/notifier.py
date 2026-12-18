"""Envoi du rapport hebdomadaire Maxi par courriel via Gmail SMTP SSL."""

from __future__ import annotations

from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import logging
import os
import smtplib
import ssl

import markdown

from src.scraper import FlyerMetadata

logger = logging.getLogger(__name__)

GMAIL_SMTP_HOST = "smtp.gmail.com"
GMAIL_SMTP_PORT = 465


def build_email_subject(flyer: FlyerMetadata) -> str:
    """Construit l'objet du courriel au format '🛒 Rabais Maxi – Semaine du JJ/MM'."""
    date_label = ""
    if flyer.valid_from:
        try:
            dt = datetime.strptime(flyer.valid_from[:10], "%Y-%m-%d")
            date_label = dt.strftime("%d/%m")
        except ValueError:
            date_label = ""

    if not date_label:
        date_label = datetime.now().strftime("%d/%m")

    return f"🛒 Rabais {flyer.merchant} – Semaine du {date_label}"


def markdown_to_html(markdown_content: str, flyer: FlyerMetadata) -> str:
    """Convertit le Markdown généré par Gemini en HTML propre et lisible sur mobile."""
    body_html = markdown.markdown(
        markdown_content,
        extensions=["extra", "sane_lists", "nl2br"],
    )

    validity_text = (
        f"Valide du {flyer.valid_from} au {flyer.valid_to}"
        if flyer.valid_from and flyer.valid_to
        else flyer.name
    )

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Rabais {flyer.merchant}</title>
  <style>
    body {{
      margin: 0;
      padding: 0;
      background-color: #f4f5f7;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      color: #1f2937;
      line-height: 1.55;
      -webkit-text-size-adjust: 100%;
    }}
    .wrapper {{
      width: 100%;
      padding: 16px 10px;
      box-sizing: border-box;
    }}
    .card {{
      max-width: 640px;
      margin: 0 auto;
      background-color: #ffffff;
      border-radius: 12px;
      overflow: hidden;
      box-shadow: 0 2px 10px rgba(0, 0, 0, 0.06);
      border: 1px solid #e5e7eb;
    }}
    .header {{
      background-color: #ffe600;
      color: #111827;
      padding: 20px 22px;
      border-bottom: 4px solid #111827;
    }}
    .header h1 {{
      margin: 0 0 6px 0;
      font-size: 21px;
      font-weight: 800;
      letter-spacing: -0.02em;
    }}
    .header p {{
      margin: 0;
      font-size: 13px;
      font-weight: 600;
      color: #374151;
    }}
    .content {{
      padding: 20px 22px 24px 22px;
      font-size: 15px;
    }}
    .content h2 {{
      margin: 24px 0 10px 0;
      padding-bottom: 6px;
      font-size: 17px;
      color: #111827;
      border-bottom: 2px solid #f3f4f6;
    }}
    .content h2:first-child {{
      margin-top: 8px;
    }}
    .content h3 {{
      margin: 16px 0 6px 0;
      font-size: 15px;
      color: #111827;
    }}
    .content p {{
      margin: 0 0 12px 0;
    }}
    .content ul, .content ol {{
      margin: 0 0 14px 0;
      padding-left: 20px;
    }}
    .content li {{
      margin-bottom: 8px;
    }}
    .content strong {{
      color: #111827;
    }}
    .content blockquote {{
      margin: 12px 0;
      padding: 10px 14px;
      background-color: #fefce8;
      border-left: 4px solid #eab308;
      border-radius: 0 6px 6px 0;
      font-size: 14px;
    }}
    .content table {{
      width: 100%;
      border-collapse: collapse;
      margin: 12px 0 16px 0;
      font-size: 14px;
    }}
    .content th, .content td {{
      text-align: left;
      padding: 8px 10px;
      border-bottom: 1px solid #e5e7eb;
    }}
    .content th {{
      background-color: #f9fafb;
      font-weight: 700;
    }}
    .footer {{
      padding: 14px 22px;
      background-color: #f9fafb;
      border-top: 1px solid #e5e7eb;
      font-size: 12px;
      color: #6b7280;
      text-align: center;
    }}
    @media only screen and (max-width: 480px) {{
      .wrapper {{
        padding: 8px 4px;
      }}
      .header, .content, .footer {{
        padding-left: 16px;
        padding-right: 16px;
      }}
    }}
  </style>
</head>
<body>
  <div class="wrapper">
    <div class="card">
      <div class="header">
        <h1>🛒 Rabais {flyer.merchant} ({flyer.postal_code})</h1>
        <p>{validity_text}</p>
      </div>
      <div class="content">
        {body_html}
      </div>
      <div class="footer">
        Généré automatiquement à partir du circulaire Flipp ({flyer.merchant}) et analysé avec Gemini.
      </div>
    </div>
  </div>
</body>
</html>
"""


def send_email(
    markdown_report: str,
    flyer: FlyerMetadata,
    gmail_address: str | None = None,
    gmail_app_password: str | None = None,
    recipient_email: str | None = None,
) -> str:
    """Envoie le rapport par courriel via Gmail SMTP (port 465 SSL) avec fallback texte brut."""
    sender = (gmail_address or os.getenv("GMAIL_ADDRESS") or "").strip()
    app_password = "".join((gmail_app_password or os.getenv("GMAIL_APP_PASSWORD") or "").split())
    recipient = (recipient_email or os.getenv("RECIPIENT_EMAIL") or sender).strip()

    if not sender or not app_password:
        raise RuntimeError(
            "Identifiants Gmail manquants : définissez GMAIL_ADDRESS et GMAIL_APP_PASSWORD "
            "dans votre fichier .env ou dans les secrets GitHub."
        )

    subject = build_email_subject(flyer)
    html_body = markdown_to_html(markdown_report, flyer)

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"Circulaire {flyer.merchant} <{sender}>"
    msg["To"] = recipient

    # Version texte brut (fallback) puis version HTML (prioritaire pour les clients modernes)
    msg.attach(MIMEText(markdown_report, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    logger.info("Connexion à %s:%d (SSL) pour envoyer à %s...", GMAIL_SMTP_HOST, GMAIL_SMTP_PORT, recipient)
    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(GMAIL_SMTP_HOST, GMAIL_SMTP_PORT, context=context, timeout=30) as server:
        server.login(sender, app_password)
        server.sendmail(sender, [recipient], msg.as_string())

    logger.info("Courriel envoyé avec succès : %s", subject)
    return subject
