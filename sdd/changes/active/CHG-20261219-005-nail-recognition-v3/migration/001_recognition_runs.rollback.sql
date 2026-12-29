-- 回滚：仅删除 V3 新增表与索引，不触碰既有业务表。
DROP INDEX IF EXISTS recognition_runs_by_image;
DROP TABLE IF EXISTS recognition_runs;
