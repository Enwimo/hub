-- /cart/shipping looked the rates up by region and weight with a full scan (p95 640 ms).
-- Built concurrently: no lock on the table, no downtime.
CREATE INDEX CONCURRENTLY IF NOT EXISTS shipping_rates_region_weight_idx
    ON shipping_rates (region_id, max_weight_g);

-- down
-- DROP INDEX CONCURRENTLY IF EXISTS shipping_rates_region_weight_idx;
