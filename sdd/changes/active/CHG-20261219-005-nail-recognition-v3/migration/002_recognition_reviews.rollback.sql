-- 回滚：仅删除复核表与索引。
DROP INDEX IF EXISTS recognition_reviews_by_run;
DROP TABLE IF EXISTS recognition_reviews;
