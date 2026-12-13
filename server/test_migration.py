"""
Queue the migrate_and_cleanup task from the command line.

Run from server/ with the venv active:
    python test_migration.py 12 0502069c2539457296c716f8e701d1aa

Needs a Celery worker running to actually process it:
    celery -A celery_app worker --loglevel=info
"""
import argparse

from task import task


def run_test(project_id: int, job_id: str):
    return task.migrate_and_cleanup.delay(project_id, job_id)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("project_id", type=int)
    parser.add_argument("job_id", type=str)
    args = parser.parse_args()

    res = run_test(args.project_id, args.job_id)
    print(f"queued, celery task id: {res.id}")