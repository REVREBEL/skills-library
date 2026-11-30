# PostgreSQL Query Optimization

## Steps

1. Run EXPLAIN ANALYZE on the slow query
2. Identify sequential scans and high-cost operations
3. Add indexes: `CREATE INDEX idx ON table(column);`
4. Vacuum: `VACUUM ANALYZE table;`
5. Retest with EXPLAIN ANALYZE

## Configuration

- work_mem: increase for complex sorts
- shared_buffers: 25% of RAM
- effective_cache_size: 75% of RAM