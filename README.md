# 🛒 Circulaire Épicerie & Meal Prep Automatisé (Flipp + Gemini + Gmail)

Recevez chaque jeudi matin dans votre boîte Gmail un résumé personnalisé des meilleurs rabais de votre épicerie locale (**Maxi**, **Super C**, **IGA**, **Metro**, **Provigo**, **Walmart**, etc.) ainsi que **2 à 3 idées de meal prep** basées uniquement sur les spéciaux de la semaine.

### Comment ça fonctionne ?
1. **Scraping JSON fiable (`Flipp`)** : Récupère tous les articles du circulaire de votre quartier à partir de votre code postal, y compris les **prix unitaires** (`/lb`, `/kg`), les **formats multi-achats** et les **offres Membres / points** (ex. *PC Optimum*, *Scène+*, *Moi*).
2. **Pré-filtrage intelligent** : Retire automatiquement les articles hors-alimentation (pharmacie, produits ménagers, animaux, bannières) pour réduire le bruit et les tokens.
3. **Analyse IA (`Gemini`)** : Compare les rabais à vos préférences et à vos prix cibles (`profile.json`) et génère un rapport structuré :
   - 🔥 **Top Protéines**
   - 🥦 **Accompagnements & Essentiels**
   - 🍳 **2 à 3 idées de meal prep (5 à 10 portions)**
4. **Courriel mobile-friendly (`Gmail`)** : Convertit le Markdown en HTML propre et lisible sur téléphone (avec fallback texte brut) et l'envoie via Gmail SMTP SSL.

---

## 🚀 Démarrage rapide — Option 1 : 100 % automatique sur GitHub (Recommandé, gratuit)

Vous n'avez **rien à installer** sur votre ordinateur : GitHub Actions exécute le script pour vous chaque jeudi matin.

### 1. Forker ce dépôt
Cliquez sur **Fork** en haut à droite de cette page pour créer votre propre copie du projet.

### 2. Personnaliser vos préférences alimentaires (`profile.json`)
Ouvrez le fichier `profile.json` dans votre fork (cliquez sur l'icône crayon ✏️ pour l'éditer directement sur GitHub) et adaptez :
- `store.merchant` : votre épicerie (ex. `"Maxi"`, `"Super C"`, `"IGA"`, `"Metro"`, `"Provigo"`, `"Walmart"`).
- `objective` : votre objectif (ex. prise de masse, végétarien, budget étudiant, famille de 4…).
- `preferences` : vos protéines favorites, légumes/féculents et exclusions.
- `prix_cibles` : les prix à partir desquels vous considérez un rabais comme intéressant.

> 🔒 **Vie privée :** Laissez `"postal_code": ""` vide dans `profile.json` si votre dépôt est public ! Vous allez mettre votre vrai code postal dans les **Secrets GitHub** à l'étape suivante pour qu'il reste 100 % privé.

### 3. Ajouter vos 4 secrets sur GitHub
Dans votre fork, allez dans **Settings → Secrets and variables → Actions → New repository secret** et créez ces 4 secrets :

| Nom du secret | Valeur à mettre |
| :--- | :--- |
| `POSTAL_CODE` | Votre code postal canadien (ex. `H1A 1A1` ou `G1R 4P5`) |
| `GEMINI_API_KEY` | Votre clé API Google Gemini *(voir ci-dessous)* |
| `GMAIL_ADDRESS` | Votre adresse Gmail (expéditeur et destinataire par défaut) |
| `GMAIL_APP_PASSWORD` | Un **Mot de passe d'application Google** de 16 lettres *(voir ci-dessous)* |

*(Optionnel : ajoutez le secret `RECIPIENT_EMAIL` pour envoyer le rapport à une autre adresse courriel, ou la variable `MERCHANT` dans l'onglet **Variables** pour surcharger le magasin.)*

### 4. Activer et tester le workflow
1. Allez dans l'onglet **Actions** de votre fork et activez les workflows si demandé.
2. Cliquez sur **Circulaire Épicerie Hebdomadaire** → **Run workflow**.
3. Cochez `dry_run` pour faire un premier essai dans les logs sans envoyer de courriel, ou laissez décoché pour recevoir votre premier courriel immédiatement !

Par défaut, le workflow tourne automatiquement **chaque jeudi à 8h00 EST** (`0 13 * * 4` UTC).

---

## 💻 Option 2 : Exécution locale (Mac / Windows / Linux)

### 1. Cloner et installer les dépendances
```bash
git clone https://github.com/<votre-utilisateur>/<nom-du-repo>.git
cd <nom-du-repo>

python3 -m venv .venv
source .venv/bin/activate      # Sur Windows : .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Créer votre fichier `.env` privé
Copiez le modèle `.env.example` vers `.env` (ce fichier est dans `.gitignore` et ne sera jamais publié sur GitHub) :

```bash
cp .env.example .env
```

Ouvrez `.env` et remplissez vos informations :
```env
POSTAL_CODE=H1A 1A1
GEMINI_API_KEY=AIzaSy...
GMAIL_ADDRESS=votre.adresse@gmail.com
GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx
```

### 3. Personnaliser `profile.json`
Si `profile.json` n'existe pas encore, copiez `profile.example.json` vers `profile.json` et modifiez vos préférences alimentaires.

### 4. Lancer le script
```bash
# Test sans envoyer de courriel (affiche le rapport dans le terminal)
python -m src.main --dry-run

# Tester un autre magasin ou code postal ponctuellement
python -m src.main --dry-run --merchant "Super C" --postal-code "G1R 4P5"

# Générer un aperçu HTML local du courriel
python -m src.main --dry-run --save-html preview.html

# Tester uniquement le scraping Flipp (sans appeler Gemini)
python -m src.main --scrape-only

# Exécution complète (scraping + analyse Gemini + envoi Gmail)
python -m src.main
```

---

## 🔑 Obtenir les identifiants gratuits

### Clé API Google Gemini (`GEMINI_API_KEY`)
1. Rendez-vous sur [Google AI Studio — API Keys](https://aistudio.google.com/apikey).
2. Cliquez sur **Create API key** et copiez la clé générée (`AIza...`).
3. Le modèle utilisé par défaut est `gemini-3.5-flash-lite` (modifiable via la variable d'environnement `GEMINI_MODEL`).

### Mot de passe d'application Gmail (`GMAIL_APP_PASSWORD`)
Gmail n'accepte pas votre mot de passe habituel pour l'envoi SMTP automatisé :
1. Activez la **Validation en deux étapes** dans [Sécurité de votre compte Google](https://myaccount.google.com/security).
2. Rendez-vous sur [Mots de passe des applications](https://myaccount.google.com/apppasswords).
3. Créez un mot de passe nommé par exemple `Circulaire Epicerie`.
4. Copiez le code à **16 caractères** généré et collez-le dans `GMAIL_APP_PASSWORD`.

---

## ⚙️ Guide de personnalisation (`profile.json`)

Voici un aperçu des champs que vous pouvez modifier librement dans `profile.json` :

```json
{
  "store": {
    "merchant": "Maxi",
    "postal_code": "",
    "locale": "fr-ca"
  },
  "objective": "Meal prep hebdomadaire riche en protéines et économique",
  "meal_prep_portions": "5 à 10 portions par recette",
  "preferences": {
    "proteines_favorites": ["poitrines de poulet", "tofu ferme", "œufs", "yogourt grec"],
    "feculents_et_legumes": ["riz jasmin", "brocoli", "poivrons", "légumes surgelés"],
    "exclusions": ["produits ultra-transformés chers", "plats préparés surgelés"]
  },
  "prix_cibles": {
    "poitrine_de_poulet": "≤ 4,99 $/lb (ou ~11,00 $/kg)",
    "tofu_ferme": "≤ 2,50 $ / bloc (350-454 g)"
  },
  "pc_optimum_member": true
}
```

- **Changer d'épicerie :** Remplacez `"Maxi"` par le nom exact affiché sur Flipp (`"Super C"`, `"IGA"`, `"Metro"`, `"Provigo"`, `"Walmart"`, `"Adonis"`, `"Supermarché PA"`, etc.).
- **Changer la langue :** Utilisez `"en-ca"` dans `store.locale` si vous préférez les titres de produits en anglais.
- **Changer le jour/heure d'envoi :** Modifiez la ligne `cron` dans `.github/workflows/weekly_maxi.yml` (les heures GitHub Actions sont en UTC ; ex. `0 13 * * 4` = jeudi 8h00 EST / 9h00 EDT).

---

## 🗂️ Structure du projet

```text
├── .github/workflows/weekly_maxi.yml   # Automatisation GitHub Actions (jeudi 8h00 EST + manuel)
├── src/
│   ├── scraper.py                      # API JSON Flipp (circulaire complet + détails unitaires/fidélité)
│   ├── analyzer.py                     # Analyse LLM via le SDK officiel google-genai
│   ├── notifier.py                     # Conversion Markdown -> HTML mobile & envoi Gmail SMTP SSL (465)
│   └── main.py                         # Orchestrateur CLI et gestion d'erreurs
├── profile.example.json                # Modèle de préférences alimentaires
├── profile.json                        # Vos préférences alimentaires (sans code postal si dépôt public)
├── .env.example                        # Modèle des variables secrètes locales
├── requirements.txt                    # Dépendances Python
└── LICENSE                             # Licence MIT
```

## Ordre de priorité des paramètres

Pour éviter toute fuite de données personnelles :
1. **Arguments CLI** (`--postal-code`, `--merchant`)
2. **Variables d'environnement** (`.env` en local ou **Secrets/Variables GitHub** en CI)
3. **Fichier `profile.json`** (ou `profile.example.json` en fallback)

## Licence

Distribué sous licence [MIT](LICENSE). N'hésitez pas à forker et adapter le projet à vos habitudes alimentaires !
