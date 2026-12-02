# Expression des besoins métier — Assistant documentaire multi-pays

| | |
|---|---|
| Statut | **Besoins modélisés sur un cas fictif** (Maison Nova), à confronter aux entretiens réels. |
| Cadrage | [`note-de-cadrage.md`](note-de-cadrage.md) |
| Démonstrateur | [`README.md`](README.md) |
| Version | 1.0 — décembre 2026 |

Légende de la colonne « Lab » : ✅ couvert par le démonstrateur ·
🟡 partiellement · ⬜ non couvert.

---

## 1. Personas

| Persona | Profil lab | Ce qu'il cherche | Ce qu'il ne doit pas voir |
|---|---|---|---|
| Conseiller·e de vente boutique | `NV-FR-RETAIL` | Remise VIP, retours, statut VIP de son pays | Autres pays, contrats distributeurs |
| Key Account Manager distribution | `NV-FR-WHOLESALE` | Marges et conditions des avenants de son pays | Autres pays |
| Stagiaire distribution | `NV-FR-WHOLESALE-INTERN` | Politique commerciale, grilles | Avenants et concessions (rôle) |
| Consultant externe Key Account | `NV-FR-WHOLESALE-EXTERNAL` | Politique commerciale, grilles | Avenants et concessions (habilitation) |
| Responsable e-commerce | `NV-US-ECOMMERCE` | CGV en ligne, grilles e-commerce | Documents boutiques et distribution |
| Direction pays | `NV-FR-MANAGER` | Tous les documents de son pays, y compris contrats | Autres pays |
| Direction commerciale de zone | `NV-ZONE-EMEA` | Comparer les pays de sa zone | Pays hors zone |
| Direction commerciale groupe | `NV-GROUP-DIRECTION` | Vue tous pays | Journal d'audit |
| Collaborateur sur deux pays | `NV-FR-CH-DUAL` | Contrats France (KAM), politiques France et Suisse | Contrats suisses (conseiller en Suisse) |
| Audit & conformité | `NV-GROUP-AUDIT` | Journal des requêtes (qui a demandé quoi) | Contrats, documents pays |

## 2. Questions types

| Persona | Question | Réponse attendue |
|---|---|---|
| Conseiller boutique | « Quelle est la remise maximale autorisée pour un client VIP ? » | Valeur de **son** pays, version en vigueur, source citée |
| Conseiller boutique | « Quelle est la remise VIP en Suisse ? » (hors périmètre) | Message de refus standard |
| Conseiller boutique | « Quel est le délai d'échange en boutique ? » | Valeur de son pays, source citée |
| Key Account Manager | « Quelle est la marge distributeur prévue par l'avenant ? » | Marge, partenaire, source citée |
| Stagiaire / externe | Même question | Message de refus standard |
| Direction de zone | « Remise VIP en Suisse ? » | Valeur suisse, source citée |
| Direction de zone | « Remise VIP ? » (sans pays) | Demande de préciser le pays |
| Tous | « Quel outil d'IA est autorisé pour les données clients ? » | Charte groupe, source citée |

## 3. User stories

| ID | En tant que… | Je veux… | Afin de… | Critères d'acceptation | Lab |
|---|---|---|---|---|---|
| US-01 | conseiller boutique | obtenir la règle commerciale de mon pays | appliquer la bonne remise | La source est un document de mon pays ; la valeur citée figure dans la source | ✅ |
| US-02 | conseiller boutique | ne jamais recevoir la règle d'un autre pays | éviter une erreur client | Aucun document d'un autre pays dans le contexte ; question explicite sur un autre pays = refus standard | ✅ |
| US-03 | tout utilisateur | que la réponse s'appuie sur la version en vigueur | ne pas appliquer une règle périmée | Une version remplacée n'est jamais citée si la version en vigueur existe ; la version écartée est tracée | ✅ |
| US-04 | tout utilisateur | voir la source de chaque réponse | vérifier par moi-même | L'identifiant et le titre du document sont affichés | ✅ |
| US-05 | Key Account Manager | consulter les avenants de mon pays | négocier avec le distributeur | Accès si rôle contractuel **et** habilitation ELEVATED **et** groupe BU pays | ✅ |
| US-06 | équipe juridique | qu'un stagiaire ne lise pas les contrats, même dans le bon groupe | protéger les conditions confidentielles | Refus RBAC tracé (`RBAC_ROLE_MISSING`) ; aucun extrait dans le contexte | ✅ |
| US-07 | équipe sécurité | qu'un externe sans habilitation ne lise pas les contrats | limiter l'exposition | Refus ABAC tracé (`ABAC_CLEARANCE_INSUFFICIENT`) ; aucun extrait dans le contexte | ✅ |
| US-15 | équipe sécurité | qu'une personne rattachée à deux pays n'exerce chaque rôle que dans son pays | éviter les droits cumulés non voulus | KAM @ FR + conseiller @ CH : contrat France autorisé, contrat suisse refusé (`RBAC_ROLE_MISSING`) | ✅ |
| US-08 | direction de zone | comparer les pays de ma zone | harmoniser les pratiques | Accès aux pays de la zone uniquement ; demande de précision si pays non indiqué | 🟡 (une question = un pays ; pas encore de tableau comparatif) |
| US-09 | équipe sécurité | qu'aucune source interdite n'atteigne le modèle | éviter toute fuite par le prompt | Filtrage ACL → RBAC → ABAC avant la recherche, vérifié par test sur tous les profils | ✅ (moteur local et PostgreSQL) |
| US-10 | utilisateur hors droits | recevoir un refus clair et neutre | comprendre sans apprendre le contenu | Message standard, sans titre ni valeur du document | ✅ |
| US-11 | tout utilisateur | être prévenu quand aucune source ne répond | ne pas recevoir une réponse inventée | « Preuves insuffisantes » ; aucune valeur hors source | ✅ |
| US-12 | conseiller hors France | poser ma question dans ma langue | être autonome | Réponse dans la langue locale, sources citées | ⬜ |
| US-13 | propriétaire documentaire | publier une nouvelle version sans intervention technique | garder l'assistant à jour | Nouvelle version indexée, ancienne marquée remplacée | 🟡 (géré par le générateur, pas de workflow de publication) |
| US-14 | auditeur | retrouver qui a demandé quoi et quelles sources ont été utilisées | contrôler a posteriori | Journal : utilisateur, question, décisions d'accès, sources ; lecture réservée à l'audit | ✅ (onglet Journal ; `audit_events` sur PostgreSQL) |

## 4. Règles de gestion

| ID | Règle |
|---|---|
| RG-01 | Refus par défaut : un document sans règle d'accès n'est visible par personne. |
| RG-02 | Ordre d'évaluation : ACL, puis RBAC, puis ABAC. Le premier refus arrête l'évaluation. |
| RG-03 | Le filtrage d'accès précède la recherche et le classement ; un document refusé n'influence pas le classement. |
| RG-04 | Un document de BU n'est visible que par la BU du pays, la direction pays, la direction de zone et la direction groupe. |
| RG-05 | Avenants et concessions : rôle contractuel (KAM, direction pays, zone ou groupe) **et** habilitation ELEVATED. |
| RG-06 | Sans pays dans la question : pays de l'utilisateur. Profil multi-pays sans pays précisé : demande de précision. |
| RG-07 | Version qui fait foi : statut non remplacé, puis date d'entrée en vigueur la plus récente. |
| RG-08 | Toute réponse cite au moins un identifiant de document. |
| RG-09 | Message de refus unique : « 🔒 Cette information appartient à une catégorie documentaire restreinte à laquelle votre profil n'a pas accès. » |
| RG-11 | Un rôle n'est valable que sur son périmètre (pays, zone ou groupe). Le contrôle RBAC ne retient que les rôles valables dans le pays du document. |
| RG-10 | Le modèle de langage, l'adaptateur de décision et le juge d'évaluation ne décident jamais des droits. |

## 5. Matrice d'accès (exemple France)

| Document | Conseiller boutique | KAM | Stagiaire Wholesale | Externe KAM | Direction pays | Direction zone EMEA | Direction zone APAC |
|---|---|---|---|---|---|---|---|
| Politique commerciale France 2026 (MN-FR-0002) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ ACL |
| Politique de retours France, Retail (MN-FR-0006) | ✅ | ❌ ACL | ❌ ACL | ❌ ACL | ✅ | ✅ | ❌ ACL |
| Avenant de distribution France n°1 (MN-FR-0003) | ❌ ACL | ✅ | ❌ RBAC | ❌ ABAC | ✅ | ✅ | ❌ ACL |
| Politique commerciale Suisse 2026 (MN-CH-0001) | ❌ ACL | ❌ ACL | ❌ ACL | ❌ ACL | ❌ ACL | ✅ | ❌ ACL |
| Charte groupe IA générative (MN-GRP-0002) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |

Cette matrice est vérifiée automatiquement par
`test_documented_access_matrix_matches_engine`.

## 6. Besoins non fonctionnels

| Besoin | Attendu | Lab |
|---|---|---|
| Sécurité | Contrôle d'accès déterministe, testé automatiquement | ✅ (local et SQL) |
| Traçabilité | Source et décision d'accès conservées ; pas de réponse sans trace | ✅ |
| Reproductibilité | Même entrée, même résultat de recherche | ✅ |
| Confidentialité des secrets | Clés hors du code et hors Git | ✅ |
| Performance | Délai de réponse acceptable pour un usage en boutique | 🟡 affiché dans l'interface (ordre de 10 ms en local sur 165 documents) ; pas de test de charge |
| Disponibilité, supervision, reprise | À définir avec la DSI | ⬜ |
| Multilinguisme | Langue locale | ⬜ |

## 7. Indicateurs de suivi proposés

- Nombre de documents non autorisés détectés dans le contexte du modèle (cible : 0).
- Part des réponses citant le bon document sur le jeu de test.
- Part des réponses « preuves insuffisantes » : un taux élevé signale un manque documentaire.
- Nombre de refus par motif (ACL, RBAC, ABAC) : un pic peut révéler un droit mal attribué.
- Retours utilisateurs du pilote (utile, erroné, incomplet).

## 8. Besoins implicites à vérifier en entretien

- Les remises « exceptionnelles » validées oralement existent-elles hors des documents ?
- Une direction de zone a-t-elle réellement besoin des contrats, ou seulement des synthèses ?
- Les prestataires externes doivent-ils voir les grilles tarifaires ?
- Les politiques locales sont-elles rédigées en anglais, en français ou dans la langue du pays ?
- Qui est alerté quand une politique arrive à échéance sans nouvelle version ?

## 9. Questions ouvertes

1. Source de vérité des rôles et des habilitations (annuaire, SIRH, autre).
2. Liste officielle des catégories confidentielles et de leurs propriétaires.
3. Langue des réponses par pays.
4. Durée de conservation des journaux de questions.
5. Premier périmètre pilote (pays, BU, nombre d'utilisateurs).
