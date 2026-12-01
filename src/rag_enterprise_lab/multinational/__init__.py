"""Lab multi-pays : périmètres géographiques et business units.

Scénario 100 % synthétique : une maison fictive (« Maison Nova ») opère dans
14 pays et 4 business units. Chaque document porte une ACL par pays et/ou par
BU. Le filtrage des droits est appliqué AVANT le classement des résultats et
avant tout appel à un LLM (invariant de sécurité du lab).
"""
