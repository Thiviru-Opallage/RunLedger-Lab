-- Discard writes from interrupted starter jobs. Retries will recompute them.
DELETE FROM reports AS report
USING jobs AS job
WHERE report.job_id = job.id AND job.state <> 'completed';

-- Preserve the newest stored report for each completed starter job.
DELETE FROM reports AS report
USING (
    SELECT job_id, max(id) AS keep_id
    FROM reports
    GROUP BY job_id
    HAVING count(*) > 1
) AS duplicate
WHERE report.job_id = duplicate.job_id AND report.id <> duplicate.keep_id;

ALTER TABLE reports ADD CONSTRAINT reports_one_per_job UNIQUE (job_id);
