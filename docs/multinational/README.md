# Lab multi-pays — périmètres géographiques et business units

> Statut : **prototype de démonstration**, données 100 % fictives.
> Ce n'est ni une réalisation client ni une solution prête pour la production.

## Objectif

Montrer, en 5 minutes, qu'un assistant documentaire d'entreprise peut répondre
**différemment à la même question selon le pays et la business unit** de la
personne qui la pose, sans jamais envoyer au LLM un document qu'elle n'a pas le
droit de voir.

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
| Utilisateurs | 57 : un profil par BU et par pays, 14 directions pays, 3 directions de zone, 1 direction groupe |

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

| Groupe | Voit |
|---|---|
| `RAG_ALL_EMPLOYEES` | chartes groupe |
| `RAG_COUNTRY_{PAYS}` | documents pays (politique commerciale, CGV, conformité) |
| `RAG_COUNTRY_{PAYS}_{BU}` | documents de la BU dans ce pays (grilles, avenants, concessions…) |
| `RAG_ZONE_{ZONE}_MANAGEMENT` | tous les documents des pays de la zone |
| `RAG_GROUP_COMMERCIAL_DIRECTION` | tous les documents pays |

Un document de BU **n'est pas** visible par le groupe pays : un conseiller
boutique France ne voit pas les avenants Wholesale France.

## Chaîne de traitement

```text
Identité (groupes)
  -> Autorisation ACL           : chunks non autorisés retirés
  -> Filtrage des candidats     : pays demandé, ou pays de l'utilisateur
  -> Ranking                    : BM25 local / FTS + pgvector + RRF en SQL
  -> Résolution d'autorité      : version non remplacée, valid_from décroissant
  -> Réponse                    : extractive sourcée, ou Claude sur les seuls extraits autorisés
```

Les documents non autorisés sont retirés **avant** le calcul des scores : ils
n'influencent ni le classement ni les statistiques. C'est vérifié par un test
(`test_unauthorized_documents_do_not_influence_ranking`).

## Lancer la démo

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe scripts\demo_multinational.py --from-pdf
```

Sous VS Code : tâche **« Lab multi-pays : démo »**, ou configuration de
lancement **« Démo multi-pays (scénario complet) »**.

Question libre :

```powershell
.\.venv\Scripts\python.exe scripts\demo_multinational.py --user NV-CH-RETAIL --question "Quelle est la remise maximale autorisée pour un client VIP ?"
.\.venv\Scripts\python.exe scripts\demo_multinational.py --list-users
```

Avec Claude (optionnel, clé dans `.env`, jamais dans Git) :

```powershell
.\.venv\Scripts\python.exe scripts\demo_multinational.py --from-pdf --llm claude
```

La démo affiche trois blocs :

1. **Même question, 14 pays** : chaque conseiller obtient la remise VIP de son pays, avec la source.
2. **Contrôle d'accès** : refus d'un autre pays, management de zone, avenant confidentiel réservé au Wholesale, version 2025 écartée.
3. **Anti-pattern** : ce qu'un ranking sans filtrage préalable aurait envoyé au LLM.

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

- 23 tests dédiés (`tests/test_multinational_lab.py`), dont un test d'intégration
  PostgreSQL 16 + pgvector exécuté en CI (`postgres-integration`).
- Pour les 57 profils et 7 questions types, aucun document non autorisé n'apparaît
  dans le contexte transmis au LLM.
- Le texte ré-extrait des 165 PDF est identique au texte source.

## Limites à annoncer

- **ACL uniquement** sur ce chemin : les groupes portent le pays et la BU. Le
  moteur RBAC/ABAC déterministe existe dans `security/authorization.py` mais
  n'est pas branché ici.
- Identités **simulées** : en cible, les groupes viendraient d'Entra ID.
- Extraction PDF par **pypdf** en local ; en cible, Docling sur Cloud Run (Phase 3).
- Le moteur local est **lexical (BM25)** ; le sémantique n'existe que sur le chemin
  SQL, si des embeddings sont calculés.
- Détection du pays visé par **mots-clés** (noms et alias) ; une question ambiguë
  d'un profil multi-pays déclenche une demande de précision.
- Le refus sur catégorie sensible (avenants, concessions) repose sur des mots-clés
  de la question, jamais sur la lecture d'un document interdit.
- Sans clé API, la réponse est **extractive** (phrase source citée), pas générée.
- Les montants et taux sont aléatoires et ne reflètent aucune pratique réelle.
