-- Lab multi-pays — périmètre géographique et business unit.
-- Ajoute un périmètre explicite aux versions documentaires et une fonction de
-- recherche qui applique, dans cet ordre :
--   1. ACL (groupes de l'appelant)          -> autorisation
--   2. périmètre pays demandé               -> filtrage des candidats
--   3. FTS + pgvector + RRF                 -> ranking
-- Les documents hors ACL ne participent JAMAIS au ranking. Aucune décision
-- ALLOW/DENY n'est déléguée à un LLM.

BEGIN;

ALTER TABLE document_versions
    ADD COLUMN IF NOT EXISTS country_code TEXT
        CHECK (country_code IS NULL OR country_code ~ '^[A-Z]{2}$'),
    ADD COLUMN IF NOT EXISTS business_unit TEXT;

COMMENT ON COLUMN document_versions.country_code IS
    'Pays de rattachement (ISO 3166-1 alpha-2). NULL = document groupe. Descriptif : le contrôle d''accès reste porté par document_acl.';
COMMENT ON COLUMN document_versions.business_unit IS
    'Business unit de rattachement. NULL = document pays ou groupe. Descriptif : le contrôle d''accès reste porté par document_acl.';

CREATE INDEX IF NOT EXISTS idx_document_versions_scope
    ON document_versions(country_code, business_unit);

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
WITH authorized AS MATERIALIZED (
    SELECT
        c.id AS chunk_id,
        dv.document_id,
        dv.title,
        dv.version_label,
        dv.status,
        dv.country_code,
        dv.business_unit,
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
),
in_scope AS MATERIALIZED (
    SELECT a.*
    FROM authorized a
    WHERE p_country_codes IS NULL
       OR a.country_code IS NULL
       OR a.country_code = ANY(p_country_codes)
),
lexical AS (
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
    s.content,
    f.lexical_rank,
    f.semantic_rank,
    f.hybrid_score
FROM fused f
JOIN in_scope s USING (chunk_id)
ORDER BY f.hybrid_score DESC, s.chunk_id
LIMIT greatest(p_limit, 1);
$$;

COMMENT ON FUNCTION search_authorized_chunks_in_scope(TEXT, TEXT[], TEXT[], VECTOR, INTEGER) IS
    'ACL-first, then country scope, then hybrid FTS + pgvector + RRF (guardrail >= 0.50).';

COMMIT;
