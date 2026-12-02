-- RBAC à périmètre : un rôle n'est valable que sur son pays, sa zone ou le groupe.
--
-- Les rôles de l'appelant sont transmis sous la forme 'ROLE@PERIMETRE' :
--   'KEY_ACCOUNT_MANAGER@FR', 'ZONE_DIRECTOR@EMEA', 'AUDITOR@GROUP'.
-- Un rôle sans périmètre (ancien format 'ROLE') n'est plus reconnu : fail closed.
--
-- Cas couvert : une personne Key Account Manager en France et simple conseiller
-- Wholesale en Suisse ne lit pas les contrats suisses, même si ses groupes lui
-- ouvrent la BU Wholesale suisse.
--
-- document_access_decision garde la même signature : search_governed_chunks,
-- governed_access_summary et les fonctions ACL seules en héritent sans changement.

BEGIN;

CREATE OR REPLACE FUNCTION role_scope_covers(
    p_scope TEXT,
    p_country_code TEXT,
    p_zone TEXT
)
RETURNS BOOLEAN
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT p_scope = 'GROUP'
        OR (p_country_code IS NOT NULL
            AND (p_scope = p_country_code OR (p_zone IS NOT NULL AND p_scope = p_zone)));
$$;

COMMENT ON FUNCTION role_scope_covers(TEXT, TEXT, TEXT) IS
    'Un périmètre de rôle couvre-t-il un document ? GROUP couvre tout ; un document sans pays n''est couvert que par GROUP.';

CREATE OR REPLACE FUNCTION document_access_decision(
    p_document_version_id BIGINT,
    p_caller_groups TEXT[],
    p_caller_roles TEXT[],
    p_caller_clearance TEXT
)
RETURNS TEXT
LANGUAGE SQL
STABLE
AS $$
    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1 FROM document_acl acl
            WHERE acl.document_version_id = dv.id
              AND acl.group_name = ANY(coalesce(p_caller_groups, ARRAY[]::TEXT[]))
        ) THEN 'ACL_NO_MATCH'
        WHEN cardinality(dv.required_roles) > 0
             AND NOT EXISTS (
                 SELECT 1
                 FROM unnest(coalesce(p_caller_roles, ARRAY[]::TEXT[])) AS token
                 WHERE position('@' IN token) > 1
                   AND split_part(token, '@', 1) = ANY(dv.required_roles)
                   AND role_scope_covers(split_part(token, '@', 2),
                                         dv.country_code,
                                         dv.metadata ->> 'zone')
             )
            THEN 'RBAC_ROLE_MISSING'
        WHEN dv.minimum_clearance IS NOT NULL
             AND coalesce(clearance_rank(p_caller_clearance), -1)
                 < clearance_rank(dv.minimum_clearance)
            THEN 'ABAC_CLEARANCE_INSUFFICIENT'
        ELSE 'ALLOW'
    END
    FROM document_versions dv
    WHERE dv.id = p_document_version_id;
$$;

COMMENT ON FUNCTION document_access_decision(BIGINT, TEXT[], TEXT[], TEXT) IS
    'ACL -> RBAC à périmètre (ROLE@PAYS|ZONE|GROUP) -> ABAC. Deny-by-default, même ordre que security.authorization.decide.';

COMMIT;
