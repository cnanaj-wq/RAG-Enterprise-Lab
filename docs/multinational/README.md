# Lab multi-pays — périmètres géographiques, business units, rôles et habilitations

> Statut : **prototype de démonstration**, données 100 % fictives.
> Ce n'est ni une réalisation client ni une solution prête pour la production.

Documents associés :

- [Note de cadrage](note-de-cadrage.md) : pourquoi, pour qui, périmètre, livrables, risques.
- [Besoins métier](besoins-metier.md) : personas, user stories, règles d'accès, critères d'acceptation.

## Objectif

Montrer, en 5 minutes, qu'un assistant documentaire d'entreprise peut répondre
**différemment à la même question selon le pays, la business unit, le rôle et
l'habilitation** de la personne qui la pose, sans jamais envoyer au LLM un
document qu'elle n'a pas le droit de voir.

Cas d'usage visé : un groupe international qui déploie un GPT interne et veut
étendre un assistant d'une entité à d'autres pays ou BU.

## Scénario

Maison fictive : **Maison Nova** (aucun lien avec une marque existante).

| Élément | Valeur |
|---|---|
| Pays | 14 (FR, CH, DE, IT, BE, ES, GB, AE, US, BR, JP, CN, SG, KR) |
| Zones | EMEA, AMERICAS, APAC |
| Business units | RETAIL, WHOLESALE, ECOMMERCE, TRAVEL_RETAIL (selon les pays) |
| Documents | 165 : 163 documents pays + 2 chartes groupe |
| Utilisateurs | 59 : un profil par BU et par pays, 14 directions pays, 3 directions de zone, 1 direction groupe, 2 profils de contrôle RBAC/ABAC |

Volumétrie par pays : FR 22, CH 7, DE 17, IT 11, BE 5 (fixés). Les 9 autres
pays reçoivent un volume aléatoire entre 4 et 20, **reproductible** (graine
`2026`) : ES 14, GB 5, AE 19, US 10, BR 15, JP 9, CN 11, SG 14, KR 4.

Types documentaires : politique commerciale, grille tarifaire, avenant au
contrat de distribution (confidentiel), conditions générales de vente,
politique de retours, procédure clienteling VIP, accord de concession grand
magasin (confidentiel), note de conformité locale, politique Travel Retail,
charte groupe. Les pays de 10 documents ou plus ont aussi une **politique
commerciale 2025 remplacée** par la version 2026, pour tester la version qui
fait foi.

## Modèle d'accès

Trois étages déterministes, évalués dans cet ordre par le moteur commun
`security.authorization.decide`. Le premier qui refuse arrête l'évaluation.

### 1. ACL — où la personne travaille

| Groupe | Voit |
|---|---|
| `RAG_ALL_EMPLOYEES` | chartes groupe |
| `RAG_COUNTRY_{PAYS}` | documents pays (politique commerciale, CGV, conformité) |
| `RAG_COUNTRY_{PAYS}_{BU}` | documents de la BU dans ce pays (grilles, avenants, concessions…) |
| `RAG_ZONE_{ZONE}_MANAGEMENT` | tous les documents des pays de la zone |
| `RAG_GROUP_COMMERCIAL_DIRECTION` | tous les documents pays |

Un document de BU **n'est pas** visible par le groupe pays : un conseiller
boutique France ne voit pas les avenants Wholesale France.

### 2. RBAC — ce que la personne fait

| Documents | Rôles autorisés |
|---|---|
| Avenants de distribution, accords de concession | `KEY_ACCOUNT_MANAGER`, `COUNTRY_MANAGER`, `ZONE_DIRECTOR`, `GROUP_DIRECTOR` |
| Tous les autres | pas d'exigence de rôle (ACL seule) |

### 3. ABAC — dans quelles conditions

| Documents | Habilitation minimale |
|---|---|
| Avenants de distribution, accords de concession | `ELEVATED` |
| Tous les autres | pas d'exigence |

Habilitations attribuées : conseillers, e-commerce et Travel Retail `STANDARD` ;
Key Account Managers et directions pays `ELEVATED` ; directions de zone et
groupe `EXECUTIVE`. Règles : `src/rag_enterprise_lab/multinational/policy.py`.

### Profils de contrôle

Ils ont **exactement les mêmes groupes** que le Key Account Manager Wholesale
France : l'ACL seule les laisserait lire les avenants.

| Profil | Rôle | Habilitation | Avenant Wholesale France |
|---|---|---|---|
| `NV-FR-WHOLESALE` (KAM) | KEY_ACCOUNT_MANAGER | ELEVATED | autorisé |
| `NV-FR-WHOLESALE-INTERN` (stagiaire) | INTERN | STANDARD | refusé par **RBAC** |
| `NV-FR-WHOLESALE-EXTERNAL` (consultant externe) | KEY_ACCOUNT_MANAGER | STANDARD | refusé par **ABAC** |

## Chaîne de traitement

```text
Identité (groupes, rôle, habilitation)
  -> ACL -> RBAC -> ABAC        : documents refusés retirés (deny-by-default)
  -> Filtrage des candidats     : pays demandé, ou pays de l'utilisateur
  -> Ranking                    : BM25 (moteur local)
  -> Résolution d'autorité      : version non remplacée, valid_from décroissant
  -> Réponse                    : extractive sourcée, ou Claude sur les seuls extraits autorisés
```

Les documents refusés sont retirés **avant** le calcul des scores : ils
n'influencent ni le classement ni les statistiques
(`test_unauthorized_documents_do_not_influence_ranking`).

La démo affiche une **trace d'audit** : nombre de documents admis par l'ACL puis
refusés par RBAC ou ABAC. Elle sert à l'explication ; elle ne révèle aucun
contenu.

## Lancer la démo

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe scripts\demo_multinational.py --from-pdf
```

Sous VS Code : tâche **« Lab multi-pays : démo »**, ou configuration de
lancement **« Démo multi-pays (scénario complet) »**.

Question libre :

```powershell
.\.venv\Scripts\python.exe scripts\demo_multinational.py --user NV-FR-WHOLESALE-INTERN --question "Quelle est la marge distributeur prévue par l'avenant ?"
.\.venv\Scripts\python.exe scripts\demo_multinational.py --list-users
```

Avec Claude (optionnel, clé dans `.env`, jamais dans Git) :

```powershell
.\.venv\Scripts\python.exe scripts\demo_multinational.py --from-pdf --llm claude
```

La démo affiche quatre blocs :

1. **Même question, 14 pays** : chaque conseiller obtient la remise VIP de son pays, avec la source.
2. **ACL** : refus d'un autre pays, management de zone, avenant invisible depuis la BU Retail, version 2025 écartée.
3. **RBAC / ABAC** : mêmes groupes, trois résultats (KAM autorisé, stagiaire refusé par rôle, externe refusé par habilitation).
4. **Anti-pattern** : ce qu'un ranking sans filtrage préalable aurait envoyé au LLM.

## Outillage

| Commande | Effet |
|---|---|
| `scripts/multinational_lab.py seed` | régénère `data/seed/multinational/` (manifeste, documents, utilisateurs) |
| `scripts/multinational_lab.py pdf` | génère les 165 PDF dans `.local/multinational/pdf/` (non versionné) |
| `scripts/multinational_lab.py sql` | produit `.local/multinational/load.sql` |
| `scripts/multinational_lab.py sql --apply <DSN>` | charge le lab dans PostgreSQL (idempotent, aucune suppression) |

Chemin SQL : appliquer `database/migrations/0001` à `0003`, puis charger le lab.
La fonction `search_authorized_chunks_in_scope(query, groups, countries, embedding, limit)`
applique l'ACL, puis le périmètre pays, puis le ranking hybride.

## Ce qui est vérifié

- 30 tests dédiés (`tests/test_multinational_lab.py`), dont un test d'intégration
  PostgreSQL 16 + pgvector exécuté en CI (`postgres-integration`).
- Pour les 59 profils et 7 questions types, aucun document refusé par
  ACL, RBAC ou ABAC n'apparaît dans le contexte transmis au LLM.
- Ordre des refus vérifié : `ACL_NO_MATCH`, puis `RBAC_ROLE_MISSING`, puis
  `ABAC_CLEARANCE_INSUFFICIENT`.
- Le texte ré-extrait des 165 PDF est identique au texte source.

## Limites à annoncer

- **RBAC/ABAC appliqués sur le moteur local uniquement.** La fonction SQL
  `search_authorized_chunks_in_scope` n'applique que l'ACL ; les exigences de
  rôle et d'habilitation sont seulement exportées dans `metadata` pour trace.
  Un appel SQL direct par un stagiaire Wholesale renverrait les avenants.
- ABAC limité à **un attribut** (habilitation). Le type de contrat
  (`employment_type`) est porté par le profil mais n'est pas une règle.
- Identités **simulées** : en cible, groupes, rôles et habilitations viendraient
  d'Entra ID (groupes et attributs) ou du SIRH.
- Extraction PDF par **pypdf** en local ; en cible, Docling sur Cloud Run (Phase 3).
- Le moteur local est **lexical (BM25)** ; le sémantique n'existe que sur le chemin
  SQL, si des embeddings sont calculés.
- Détection du pays visé par **mots-clés** (noms et alias) ; une question ambiguë
  d'un profil multi-pays déclenche une demande de précision.
- Le refus sur catégorie sensible (avenants, concessions) repose sur des mots-clés
  de la question, jamais sur la lecture d'un document interdit.
- Sans clé API, la réponse est **extractive** (phrase source citée), pas générée.
- Les montants et taux sont aléatoires et ne reflètent aucune pratique réelle.
