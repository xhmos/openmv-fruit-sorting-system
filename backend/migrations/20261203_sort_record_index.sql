-- ============================================================
-- M4 · 分拣记录表的索引与设备序号列
--
-- 应用启动时 utils/tenant_migrate._ensure_record_schema 会自动执行同样的 DDL，
-- 这个文件是给 DBA / 答辩材料留的"看得懂的手工版本"，两边等价、可核对。
--
-- MySQL 8 的 CREATE INDEX 默认就是 online DDL，ALGORITHM=INPLACE, LOCK=NONE
-- 只是把它写明：加索引期间不锁表，线上可以直接跑。
-- ============================================================

-- 0. 先确认现状（避免重复执行报 1061 duplicate key name / 1060 duplicate column）
-- SHOW INDEX FROM sort_record;
-- SHOW COLUMNS FROM sort_record LIKE 'device_seq';

-- 1. 设备侧自增序号：板端超时重发时靠它去重
ALTER TABLE sort_record ADD COLUMN device_seq BIGINT NULL;

-- 2. 列表页查询：WHERE stream_id = ? ORDER BY create_time DESC, id DESC
--    二级索引的存储顺序天然含主键，所以这一条能把 filesort 完全消掉
CREATE INDEX idx_stream_time ON sort_record (stream_id, create_time) ALGORITHM=INPLACE, LOCK=NONE;

-- 3. 统计页查询：WHERE create_time BETWEEN ... AND result = ?
CREATE INDEX idx_time_result ON sort_record (create_time, result) ALGORITHM=INPLACE, LOCK=NONE;

-- 4. 幂等约束：同一数据流内 device_seq 唯一。
--    MySQL 的唯一索引允许多行 NULL，所以不上报 seq 的老固件不受影响。
CREATE UNIQUE INDEX uq_record_stream_seq ON sort_record (stream_id, device_seq) ALGORITHM=INPLACE, LOCK=NONE;

-- ============================================================
-- 回滚（按相反顺序执行）
-- ============================================================
-- DROP INDEX uq_record_stream_seq ON sort_record;
-- DROP INDEX idx_time_result ON sort_record;
-- DROP INDEX idx_stream_time ON sort_record;
-- ALTER TABLE sort_record DROP COLUMN device_seq;

-- ============================================================
-- 验收：EXPLAIN 里 key 应该是 idx_stream_time，Extra 不含 Using filesort
-- EXPLAIN SELECT * FROM sort_record
--   WHERE stream_id = 1
--   ORDER BY create_time DESC, id DESC
--   LIMIT 10;
-- ============================================================
