# Note de cadrage — Assistant documentaire multi-pays gouverné

| | |
|---|---|
| Statut | **Modèle de cadrage appliqué à un cas fictif** (Maison Nova). Ce n'est pas un engagement client. |
| Objet | Cadrer l'extension d'un assistant d'IA générative interne à plusieurs pays et business units, en garantissant que chacun n'accède qu'aux documents auxquels il a droit. |
| Démonstrateur associé | [`docs/multinational/README.md`](README.md) |
| Besoins détaillés | [`besoins-metier.md`](besoins-metier.md) |
| Version | 1.0 — décembre 2026 |

---

## 1. Contexte

Maison Nova (maison de luxe fictive) opère dans **14 pays**, répartis en
3 zones (EMEA, Amériques, APAC), et **4 business units** : boutiques (Retail),
distribution (Wholesale), e-commerce et Travel Retail.

Le groupe dispose d'un **GPT interne**. Une entité a déjà construit un
assistant qui répond aux questions des équipes commerciales sur la politique
commerciale. D'autres pays et BU demandent le même service.

Les règles commerciales diffèrent selon les pays (remises, délais de paiement,
retours, conformité) et certains documents sont confidentiels (avenants de
distribution, accords de concession).

## 2. Problème à résoudre

Dupliquer l'assistant pays par pays pose trois problèmes :

1. **Mauvaise réponse** : un conseiller suisse reçoit la remise applicable en
   France, ou une version de politique remplacée.
2. **Fuite d'information** : un document d'un autre pays, d'une autre BU ou
   réservé à certains rôles se retrouve dans le contexte envoyé au modèle.
   Une consigne « ne divulgue pas » dans le prompt ne protège pas ce contexte.
3. **Coût de maintenance** : 14 pays × 4 BU donnent jusqu'à 56 copies
   d'assistant qui divergent.

## 3. Objectifs

| Objectif | Formulation vérifiable |
|---|---|
| Bonne information | La réponse cite le document du pays et de la BU de l'utilisateur. |
| Bonne version | La version remplacée n'est jamais utilisée quand une version en vigueur existe. |
| Bonne personne | Aucun document refusé par les règles d'accès n'entre dans le contexte du modèle. |
| Source vérifiable | Chaque réponse cite l'identifiant du document source. |
| Un seul assistant | Un socle commun + des règles d'accès, au lieu d'une copie par pays. |

## 4. Périmètre

**Inclus**

- Documents commerciaux : politiques commerciales, grilles tarifaires, CGV,
  retours, clienteling VIP, conformité locale, Travel Retail.
- Documents contractuels confidentiels : avenants de distribution, accords de
  concession.
- Règles d'accès par pays, BU, rôle et habilitation.
- Résolution de la version qui fait foi.
- Réponses sourcées en français.

**Exclus (à ce stade)**

- Données clients nominatives et CRM.
- Écriture ou modification de documents par l'assistant.
- Intégration aux systèmes transactionnels (ERP, caisse).
- Réponses dans les langues locales (à cadrer : voir § 12).
- Industrialisation en production (supervision, PRA, support).

## 5. Parties prenantes

| Acteur | Rôle dans le projet |
|---|---|
| Équipe Transformation | Sponsor, priorisation des cas d'usage |
| Directions pays | Expression des besoins, validation des réponses attendues |
| Directions commerciales de zone | Arbitrage des règles communes vs locales |
| Équipes Wholesale / Key Account | Besoins sur documents contractuels |
| Juridique | Classification des documents confidentiels, règles de diffusion |
| DSI / Sécurité | Identités (groupes, rôles, attributs), plateforme GPT interne, validation sécurité |
| Propriétaires documentaires | Mise à jour, statut et version des documents |
| Consultant (cadrage / prototype) | Recueil, formalisation, prototype, recommandations |

## 6. Hypothèses

- Les groupes d'appartenance (pays, BU) et les rôles existent dans l'annuaire
  (Entra ID) ou peuvent y être ajoutés. **À vérifier avec la DSI.**
- Une habilitation (niveau de confidentialité) peut être portée par un attribut
  utilisateur. **À vérifier : source de vérité (annuaire ou SIRH).**
- Chaque document a un propriétaire, un statut et une date d'entrée en vigueur.
  **À vérifier : qualité réelle des métadonnées.**
- La plateforme GPT interne permet de filtrer les sources **avant** l'appel au
  modèle (connecteur respectant les droits, ou index dédié). **Point critique à
  vérifier en premier.**

## 7. Contraintes

- **Sécurité** : contrôle d'accès déterministe, appliqué avant la recherche ;
  le modèle ne décide jamais des droits.
- **Confidentialité** : les documents contractuels ne sortent pas du périmètre
  autorisé, y compris dans les journaux.
- **RGPD** : pas de données personnelles clients dans le corpus du périmètre.
- **Traçabilité** : chaque réponse doit pouvoir être rapprochée de sa source et
  de la décision d'accès.
- **Données** : pas de corpus massif dans le dépôt de code ; secrets hors Git.

## 8. Démarche proposée

| Étape | Contenu | Sortie |
|---|---|---|
| 1. Cadrage | Entretiens pays et BU, inventaire documentaire, règles d'accès | Fiches de cas d'usage, matrice d'accès validée |
| 2. Prototype | Un pays, deux BU, 20 à 30 documents réels, questions de test fournies par le métier | Démo + taux de bonnes réponses mesuré |
| 3. Pilote | 2 à 3 pays, utilisateurs réels, recueil des retours | Décision d'extension |
| 4. Extension | Déploiement progressif par zone | Socle commun + règles par pays |

Les durées dépendent du nombre d'entités, de la qualité des métadonnées et des
accès à la plateforme. **Elles ne sont pas estimées dans cette note.**

## 9. Livrables

- Note de cadrage (ce document) et [expression des besoins métier](besoins-metier.md).
- Matrice d'accès pays × BU × rôle × habilitation, validée par la sécurité.
- Jeu de questions de test avec réponses attendues, par pays.
- Démonstrateur (existant sur données fictives — voir § 13).
- Recommandation d'architecture pour la plateforme GPT interne.

## 10. Critères de réussite (proposés, à valider)

| Critère | Cible proposée |
|---|---|
| Documents non autorisés dans le contexte du modèle | **0**, sur l'ensemble du jeu de test |
| Réponses citant le bon document (pays, BU, version) | seuil à fixer avec le métier après le prototype |
| Questions hors droits | message de refus standard, sans indice sur le contenu |
| Réponses sans source | 0 : sinon « preuves insuffisantes » |
| Adoption pilote | indicateur à définir avec l'équipe Transformation |

## 11. Risques et parades

| Risque | Impact | Parade |
|---|---|---|
| Plateforme GPT interne sans filtrage des sources avant le modèle | Fuite | Index dédié par périmètre, ou connecteur respectant les droits ; à défaut, un agent par périmètre |
| Métadonnées documentaires incomplètes (pays, statut, version) | Mauvaise réponse | Contrôle qualité à l'ingestion, quarantaine des documents incomplets |
| Rôles et habilitations absents de l'annuaire | RBAC/ABAC impossibles | Démarrer en ACL, plan d'enrichissement de l'annuaire avec la DSI |
| Règles d'accès implicites (« tout le monde sait que… ») | Fuite ou blocage | Ateliers avec juridique et directions pays, validation écrite |
| Prompt utilisé comme barrière de sécurité | Fuite | Interdit par conception : filtrage avant recherche |
| Attentes surdimensionnées sur l'IA | Déception | Démonstrations sur cas réels, critères de réussite mesurés |

## 12. Décisions attendues et questions ouvertes

1. Quelle plateforme GPT interne, et permet-elle de filtrer les sources par utilisateur avant l'appel au modèle ?
2. Où sont la source de vérité des rôles et celle des habilitations ?
3. Quels documents sont confidentiels, et qui en décide ?
4. Les réponses doivent-elles être dans la langue du pays ?
5. Quel premier pays et quelles BU pour le prototype ?
6. Qui valide les réponses attendues du jeu de test ?

## 13. État du démonstrateur (données fictives)

| Élément | État |
|---|---|
| 14 pays, 4 BU, 165 documents PDF, 61 profils | fait |
| Rôles rattachés à un périmètre (double rattachement pays) | fait (moteur local et PostgreSQL) |
| Journal d'audit des requêtes (qui a demandé quoi), lecture réservée à l'audit | fait (mémoire ou `audit_events`) |
| ACL pays / BU avant le ranking | fait (moteur local et SQL) |
| RBAC (rôle) et ABAC (habilitation) | fait (moteur local et PostgreSQL, parité testée) |
| Version qui fait foi | fait (politique 2025 remplacée par 2026) |
| Réponse sourcée, refus standard | fait |
| Génération par Claude sur extraits autorisés | optionnelle (clé API requise) |
| Interface web de démonstration (profils, demande, accès / refus, temps de réponse) | fait (identités simulées) |
| Identités réelles (Entra ID), langues locales, données réelles | non fait |
