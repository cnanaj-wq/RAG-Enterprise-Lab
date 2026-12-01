-- RBAC + ABAC sur le chemin SQL.
-- Ajoute aux versions documentaires les exigences de rôle et d'habilitation,
-- une décision d'accès déterministe ACL -> RBAC -> ABAC (deny-by-default),
-- et une recherche qui applique cette décision AVANT tout ranking.
--
-- Les fonctions ACL-only existantes (0002, 0003) deviennent "fail closed" :
-- elles ne renvoient plus aucun document portant une exigence RBAC/ABAC,
-- puisqu'elles ne connaissent ni le rôle ni l'habilitation de l'appelant.
-- Aucune décision ALLOW/DENY n'est déléguée à un LLM.

BEGIN;

ALTER TABLE document_versions
    ADD COLUMN IF NOT EXISTS required_roles TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    ADD COLUMN IF NOT EXISTS minimum_clearance TEXT
        CHECK (minimum_clearance IS NULL
               OR minimum_clearance IN ('STANDARD', 'ELEVATED', 'EXECUTIVE'));

COMMENT ON COLUMN document_versions.required_roles IS
    'RBAC : au moins un de ces rôles est requis. Tableau vide = pas d''exigence de rôle.';
COMMENT ON COLUMN document_versions.minimum_clearance IS
    'ABAC : habilitation minimale (STANDARD < ELEVATED < EXECUTIVE). NULL = pas d''exigence.';

CREATE OR REPLACE FUNCTION clearance_rank(p_clearance TEXT)
RETURNS INTEGER
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT CASE p_clearance
        WHEN 'STANDARD' THEN 0
        WHEN 'ELEVATED' THEN 1
        WHEN 'EXECUTIVE' THEN 2
    END;
$$;

-- Décision unique, même ordre et mêmes motifs que security.authorization.decide.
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
             AND NOT (dv.required_roles && coalesce(p_caller_roles, ARRAY[]::TEXT[]))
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

-- Synthèse des décisions sur un périmètre pays : sert à distinguer « refusé »
-- de « aucune source », et à produire la trace d'audit. Ne renvoie aucun contenu.
CREATE OR REPLACE FUNCTION governed_access_summary(
    p_caller_groups TEXT[],
    p_caller_roles TEXT[],
    p_caller_clearance TEXT,
    p_country_codes TEXT[] DEFAULT NULL
)
RETURNS TABLE (decision TEXT, document_type TEXT, country_code TEXT, documents BIGINT)
LANGUAGE SQL
STABLE
AS $$
    SELECT
        document_access_decision(dv.id, p_caller_groups, p_caller_roles, p_caller_clearance),
        dv.document_type,
        dv.country_code,
        count(*)
    FROM document_versions dv
    WHERE p_country_codes IS NULL
       OR dv.country_code = ANY(p_country_codes)
    GROUP BY 1, 2, 3;
$$;

CREATE OR REPLACE FUNCTION search_governed_chunks(
    p_query_text TEXT,
    p_caller_groups TEXT[],
    p_caller_roles TEXT[],
    p_caller_clearance TEXT,
    p_country_codes TEXT[] DEFAULT NULL,
    p_query_embedding VECTOR(1536) DEFAULT NULL,
    p_limit INTEGER DEFAULT 20
)
RETURNS TABLE (
    chunk_id BIGINT,
    document_id TEXT,
    title TEXT,
    version_label TEXT,
    status TEXT,
    country_code TEXT,
    business_unit TEXT,
    section_heading TEXT,
    content TEXT,
    lexical_rank BIGINT,
    semantic_rank BIGINT,
    hybrid_score DOUBLE PRECISION
)
LANGUAGE SQL
STABLE
AS $$
WITH authorized_versions AS MATERIALIZED (
    -- 1. Autorisation ACL -> RBAC -> ABAC, avant toute recherche.
    SELECT dv.*
    FROM document_versions dv
    WHERE document_access_decision(dv.id, p_caller_groups, p_caller_roles, p_caller_clearance)
          = 'ALLOW'
),
in_scope AS MATERIALIZED (
    -- 2. Filtrage des candidats par périmètre pays.
    SELECT
        c.id AS chunk_id,
        av.document_id,
        av.title,
        av.version_label,
        av.status,
        av.country_code,
        av.business_unit,
        c.section_path[1] AS section_heading,
        c.content,
        c.content_tsv,
        c.embedding
    FROM authorized_versions av
    JOIN chunks c ON c.document_version_id = av.id
    WHERE p_country_codes IS NULL
       OR av.country_code IS NULL
       OR av.country_code = ANY(p_country_codes)
),
lexical AS (
    -- 3. Ranking, uniquement sur l'ensemble autorisé.
    SELECT
        s.chunk_id,
        row_number() OVER (
            ORDER BY ts_rank_cd(s.content_tsv, websearch_to_tsquery('simple', p_query_text)) DESC,
                     s.chunk_id
        ) AS lexical_rank
    FROM in_scope s
    WHERE btrim(coalesce(p_query_text, '')) <> ''
      AND s.content_tsv @@ websearch_to_tsquery('simple', p_query_text)
    ORDER BY ts_rank_cd(s.content_tsv, websearch_to_tsquery('simple', p_query_text)) DESC,
             s.chunk_id
    LIMIT greatest(p_limit, 1) * 4
),
semantic AS (
    SELECT
        s.chunk_id,
        row_number() OVER (ORDER BY s.embedding <=> p_query_embedding, s.chunk_id)
            AS semantic_rank
    FROM in_scope s
    WHERE p_query_embedding IS NOT NULL
      AND s.embedding IS NOT NULL
      AND (1 - (s.embedding <=> p_query_embedding)) >= 0.50
    ORDER BY s.embedding <=> p_query_embedding, s.chunk_id
    LIMIT greatest(p_limit, 1) * 4
),
fused AS (
    SELECT
        coalesce(l.chunk_id, m.chunk_id) AS chunk_id,
        l.lexical_rank,
        m.semantic_rank,
        (
            CASE WHEN l.lexical_rank IS NULL THEN 0.0 ELSE 1.0 / (60.0 + l.lexical_rank) END
            +
            CASE WHEN m.semantic_rank IS NULL THEN 0.0 ELSE 1.0 / (60.0 + m.semantic_rank) END
        )::DOUBLE PRECISION AS hybrid_score
    FROM lexical l
    FULL OUTER JOIN semantic m USING (chunk_id)
)
SELECT
    s.chunk_id,
    s.document_id,
    s.title,
    s.version_label,
    s.status,
    s.country_code,
    s.business_unit,
    s.section_heading,
    s.content,
    f.lexical_rank,
    f.semantic_rank,
    f.hybrid_score
FROM fused f
JOIN in_scope s USING (chunk_id)
ORDER BY f.hybrid_score DESC, s.chunk_id
LIMIT greatest(p_limit, 1);
$$;

COMMENT ON FUNCTION search_governed_chunks(TEXT, TEXT[], TEXT[], TEXT, TEXT[], VECTOR, INTEGER) IS
    'ACL -> RBAC -> ABAC, puis périmètre pays, puis FTS + pgvector + RRF (guardrail >= 0.50).';

-- --- Fonctions ACL-only existantes : fail closed sur les documents RBAC/ABAC ---

CREATE OR REPLACE FUNCTION search_authorized_chunks(
    p_query_text TEXT,
    p_caller_groups TEXT[],
    p_query_embedding VECTOR(1536) DEFAULT NULL,
    p_limit INTEGER DEFAULT 20
)
RETURNS TABLE (
    chunk_id BIGINT,
    document_id TEXT,
    title TEXT,
    version_label TEXT,
    content TEXT,
    lexical_rank BIGINT,
    semantic_rank BIGINT,
    hybrid_score DOUBLE PRECISION
)
LANGUAGE SQL
STABLE
AS $$
WITH authorized AS MATERIALIZED (
    SELECT
        c.id AS chunk_id,
        dv.document_id,
        dv.title,
        dv.version_label,
        c.content,
        c.content_tsv,
        c.embedding
    FROM chunks c
    JOIN document_versions dv
      ON dv.id = c.document_version_id
    WHERE cardinality(coalesce(p_caller_groups, ARRAY[]::TEXT[])) > 0
      AND EXISTS (
          SELECT 1
          FROM document_acl acl
          WHERE acl.document_version_id = dv.id
            AND acl.group_name = ANY(p_caller_groups)
      )
      -- Fail closed : rôle et habilitation inconnus ici.
      AND cardinality(dv.required_roles) = 0
      AND dv.minimum_clearance IS NULL
),
lexical AS (
    SELECT
        a.chunk_id,
        row_number() OVER (
            ORDER BY ts_rank_cd(a.content_tsv, websearch_to_tsquery('simple', p_query_text)) DESC,
                     a.chunk_id
        ) AS lexical_rank
    FROM authorized a
    WHERE btrim(coalesce(p_query_text, '')) <> ''
      AND a.content_tsv @@ websearch_to_tsquery('simple', p_query_text)
    ORDER BY ts_rank_cd(a.content_tsv, websearch_to_tsquery('simple', p_query_text)) DESC,
             a.chunk_id
    LIMIT greatest(p_limit, 1) * 4
),
semantic AS (
    SELECT
        a.chunk_id,
        row_number() OVER (ORDER BY a.embedding <=> p_query_embedding, a.chunk_id)
            AS semantic_rank
    FROM authorized a
    WHERE p_query_embedding IS NOT NULL
      AND a.embedding IS NOT NULL
      AND (1 - (a.embedding <=> p_query_embedding)) >= 0.50
    ORDER BY a.embedding <=> p_query_embedding, a.chunk_id
    LIMIT greatest(p_limit, 1) * 4
),
fused AS (
    SELECT
        coalesce(l.chunk_id, s.chunk_id) AS chunk_id,
        l.lexical_rank,
        s.semantic_rank,
        (
            CASE WHEN l.lexical_rank IS NULL THEN 0.0 ELSE 1.0 / (60.0 + l.lexical_rank) END
            +
            CASE WHEN s.semantic_rank IS NULL THEN 0.0 ELSE 1.0 / (60.0 + s.semantic_rank) END
        )::DOUBLE PRECISION AS hybrid_score
    FROM lexical l
    FULL OUTER JOIN semantic s USING (chunk_id)
)
SELECT
    a.chunk_id,
    a.document_id,
    a.title,
    a.version_label,
    a.content,
    f.lexical_rank,
    f.semantic_rank,
    f.hybrid_score
FROM fused f
JOIN authorized a USING (chunk_id)
ORDER BY f.hybrid_score DESC, a.chunk_id
LIMIT greatest(p_limit, 1);
$$;

CREATE OR REPLACE FUNCTION search_authorized_chunks_in_scope(
    p_query_text TEXT,
    p_caller_groups TEXT[],
    p_country_codes TEXT[] DEFAULT NULL,
    p_query_embedding VECTOR(1536) DEFAULT NULL,
    p_limit INTEGER DEFAULT 20
)
RETURNS TABLE (
    chunk_id BIGINT,
    document_id TEXT,
    title TEXT,
    version_label TEXT,
    status TEXT,
    country_code TEXT,
    business_unit TEXT,
    content TEXT,
    lexical_rank BIGINT,
    semantic_rank BIGINT,
    hybrid_score DOUBLE PRECISION
)
LANGUAGE SQL
STABLE
AS $$
    -- ACL seule + fail closed : délègue à la recherche gouvernée avec un rôle
    -- vide et sans habilitation, ce qui exclut tout document RBAC/ABAC.
    SELECT g.chunk_id, g.document_id, g.title, g.version_label, g.status,
           g.country_code, g.business_unit, g.content,
           g.lexical_rank, g.semantic_rank, g.hybrid_score
    FROM search_governed_chunks(p_query_text, p_caller_groups, ARRAY[]::TEXT[], NULL,
                                p_country_codes, p_query_embedding, p_limit) g;
$$;

COMMENT ON FUNCTION search_authorized_chunks_in_scope(TEXT, TEXT[], TEXT[], VECTOR, INTEGER) IS
    'ACL seule, fail closed : exclut les documents portant une exigence RBAC/ABAC. Utiliser search_governed_chunks.';

COMMIT;
