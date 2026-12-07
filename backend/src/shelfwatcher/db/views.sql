-- Read-only reporting views for visible shelf monitoring.
-- Portable between PostgreSQL and SQLite: each view is dropped and recreated.

DROP VIEW IF EXISTS v_shelf_status;
CREATE VIEW v_shelf_status AS
SELECT
    s.shelf_id,
    s.name AS shelf_name,
    s.aisle,
    s.level,
    ss.snapshot_id,
    ss.total_detected,
    ss.total_classified,
    ss.unknown_count,
    ss.counts_json,
    ss.captured_at
FROM shelves s
LEFT JOIN shelf_snapshots ss
    ON ss.snapshot_id = (
        SELECT MAX(s2.snapshot_id) FROM shelf_snapshots s2 WHERE s2.shelf_id = s.shelf_id
    );

DROP VIEW IF EXISTS v_sku;
CREATE VIEW v_sku AS
SELECT sku_id, class_name, name_en, brand, variant, pack_size, is_active
FROM skus;

DROP VIEW IF EXISTS v_snapshots;
CREATE VIEW v_snapshots AS
SELECT
    snapshot_id,
    frame_id,
    shelf_id,
    captured_at,
    total_detected,
    total_classified,
    unknown_count,
    counts_json,
    detector_version,
    classifier_version,
    data_origin,
    source_type
FROM shelf_snapshots;

DROP VIEW IF EXISTS v_events;
CREATE VIEW v_events AS
SELECT
    event_id,
    shelf_id,
    zone_id,
    sku_id,
    sku_class,
    event_type,
    before_count,
    after_count,
    occurred_at
FROM shelf_events;
