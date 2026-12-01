"""Creates the Redis status record for a project, then queues the migrate stage.

Run from the server folder (venv active):
    python seed_redis.py            # newest project
    python seed_redis.py 2          # a specific project id
    python seed_redis.py --no-queue # only write the Redis record
"""
import sys
import uuid

from sqlmodel import Session, select

from database import engine
from model import Project
from modules.storage.tasks import run as migrate_and_cleanup
from task.task_status import init_task, log_step, update_task


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]

    with Session(engine) as s:
        if args:
            project = s.get(Project, int(args[0]))
        else:
            project = s.exec(select(Project).order_by(Project.id.desc())).first()
        if not project:
            raise SystemExit("no project found (run seed_dummy.py first)")
        project_id, title, user_id, json_path = project.id, project.title, project.user_id, project.json_path

    task_id = uuid.uuid4().hex
    init_task(task_id, task_type="process_pdf", project_name=title, user_id=user_id)
    update_task(task_id, json_path=json_path, project_id=project_id, project_name=title)

    # make the record look like stages 1 and 2 already finished
    log_step(task_id, "processing_pdf", "stage_done", msg="seeded", fraction=1.0)
    log_step(task_id, "creating_video", "finished", msg=json_path, fraction=1.0)
    print(f"redis record created: task:{task_id} (project {project_id})")

    if "--no-queue" in sys.argv:
        return
    migrate_and_cleanup.delay(task_id, project_id)
    print("migrate_and_cleanup queued. Watch the worker log, or poll your status endpoint with this task id.")


if __name__ == "__main__":
    main()