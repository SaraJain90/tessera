-- GitHub as a source: the demo corpus (docs/decisions/0010) now, the GitHub connector in week 9.
-- Safe to run again: `make migrate F=004_github_source.sql`.

ALTER TABLE documents
    DROP CONSTRAINT IF EXISTS documents_source_check,
    ADD CONSTRAINT documents_source_check
        CHECK (source IN ('google', 'notion', 'slack', 'github'));

ALTER TABLE groups
    DROP CONSTRAINT IF EXISTS groups_source_check,
    ADD CONSTRAINT groups_source_check
        CHECK (source IN ('google', 'notion', 'slack', 'github'));
