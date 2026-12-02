# Déploiement de la démo publique sur Google Cloud Run

Objectif : rendre l'interface Maison Nova accessible sur **https://lab.cedricnana.fr**,
24 h/24, sans dépendre d'un poste local, et sans toucher aux DNS du site ni à la
messagerie (le domaine reste géré chez Hostinger).

## Ce qui est déployé

- **Portail des labs** à la racine (`/`) : liste animée des labs, volet de droite avec
  contexte et démonstration intégrée. Le catalogue est la constante `LABS` de
  `src/rag_enterprise_lab/multinational/static/portal.html` (rubriques : constante `THEMES`).
- **Lab Maison Nova** sur `/maison-nova/` (interface Assistant + Journal d'audit).

- Image : `Dockerfile` à la racine (Python 3.12 slim, utilisateur non root).
- Mode **démo publique** (`RAG_LAB_PUBLIC_DEMO=1`) :
  - moteur local uniquement : aucune base de données, aucune clé API, aucun appel LLM ;
  - chaque visiteur a un identifiant de session ; **le journal d'audit ne montre que
    ses propres questions** (le contrôle d'accès au journal reste actif) ;
  - limite de débit : 30 requêtes par minute et par adresse IP (`RAG_LAB_RATE_PER_MINUTE`).
- Région : **europe-west1** (Belgique, UE). Le mappage de domaine Cloud Run n'est pas
  disponible en europe-west9 (Paris), utilisée par le worker Docling de la Phase 3.
- `--max-instances 1` : borne le coût et garde un journal cohérent (il est en mémoire,
  donc remis à zéro à chaque redémarrage de l'instance).

## 1. Déployer (Google Cloud Shell)

```bash
git clone https://github.com/cnanaj-wq/RAG-Enterprise-Lab.git
cd RAG-Enterprise-Lab
gcloud config set project VOTRE_PROJET
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com
gcloud run deploy maison-nova-lab \
  --source . \
  --region europe-west1 \
  --allow-unauthenticated \
  --max-instances 1 \
  --memory 512Mi \
  --set-env-vars RAG_LAB_PUBLIC_DEMO=1,RAG_LAB_RATE_PER_MINUTE=30
```

À la fin, Cloud Run affiche une adresse `https://maison-nova-lab-….europe-west1.run.app` :
la démo y est déjà accessible.

## 2. Rattacher lab.cedricnana.fr

```bash
gcloud domains list-user-verified
gcloud beta run domain-mappings create \
  --service maison-nova-lab \
  --domain lab.cedricnana.fr \
  --region europe-west1
```

Si `cedricnana.fr` n'apparaît pas dans la liste des domaines vérifiés :
`gcloud domains verify cedricnana.fr` (vérification via Google Search Console).

## 3. Ajouter un enregistrement chez Hostinger

hPanel > Domaines > cedricnana.fr > **DNS / Serveurs de noms** > Ajouter un enregistrement :

| Type | Nom | Cible | TTL |
|---|---|---|---|
| CNAME | `lab` | `ghs.googlehosted.com.` | par défaut |

Aucun autre enregistrement n'est modifié : site et messagerie inchangés.
Le certificat HTTPS est créé automatiquement par Google (de quelques minutes à
environ une heure après la propagation DNS).

## Vérifier

```bash
gcloud beta run domain-mappings describe --domain lab.cedricnana.fr --region europe-west1
```

## Mettre à jour la démo

Après chaque modification sur `main` : `git pull` dans Cloud Shell, puis relancer la
commande `gcloud run deploy` de l'étape 1.

## Limites

- Pas d'authentification : les identités sont choisies dans l'interface (simulation).
- Journal en mémoire : il est vidé au redémarrage de l'instance (après une période
  d'inactivité, Cloud Run arrête l'instance ; le premier visiteur suivant attend
  quelques secondes).
- Coût : très faible pour un trafic de démonstration, mais à surveiller dans la
  facturation Google Cloud (aucun chiffre garanti ici).
