"""Seeds one dummy project with 6 chunks that point at the real Beyond Web Dev files."""
import sys

from sqlmodel import Session, select

from database import engine
from model import Chunk, Project, User

SERVER = "/home/tegabytes/Documents/projects/scrolz-app/server"
NAME = "Beyond_Web_Dev_26_Computing_Roadmaps_20261126_151351"
JSON_PATH = f"{SERVER}/json/{NAME}.json"
COVER = f"{SERVER}/images/{NAME}_cover.png"
VIDEO_DIR = f"{SERVER}/videos/{NAME}"
USER_ID = 1

TOPICS = [
    "Why go beyond web development",
    "Operating systems and how computers run programs",
    "Networks and how the internet works",
    "Databases and how data is stored",
    "AI and machine learning basics",
    "Security and the cloud",
]


def quiz_for(topic):
    options = ["Option A", "Option B", "Option C", "Option D"]
    return [
        {"question": f"What is the main idea of '{topic}'?", "options": options, "answer": "A"},
        {"question": f"Which of these is related to '{topic}'?", "options": options, "answer": "B"},
    ]


def main():
    with Session(engine) as s:
        if not s.get(User, USER_ID):
            raise SystemExit(f"user {USER_ID} does not exist yet (the project needs it). Create or sign in as that user first.")

        old = s.exec(select(Project).where(Project.json_path == JSON_PATH)).first()
        if old:
            if "--reset" not in sys.argv:
                raise SystemExit(f"already seeded (project {old.id}). Run with --reset to replace it.")
            for c in s.exec(select(Chunk).where(Chunk.project_id == old.id)).all():
                s.delete(c)
            s.commit()  # chunks first, they point at the project
            s.delete(old)
            s.commit()

        project = Project(
            title="Beyond Web Dev 26: Computing Roadmaps",
            json_path=JSON_PATH,
            user_id=USER_ID,
            cover=COVER,
            video_path=VIDEO_DIR,
        )
        s.add(project)
        s.commit()
        s.refresh(project)

        for i, topic in enumerate(TOPICS, start=1):
            s.add(
                Chunk(
                    project_id=project.id,
                    index=i,
                    key=f"chunk_{i}",
                    text=f"{topic}. This is dummy text for chunk {i}. " * 20,
                    summarized_text=f"A short dummy summary of: {topic}.",
                    audio=f"{SERVER}/audio/{NAME}/chunk_{i}.wav",
                    quiz=quiz_for(topic),
                    project_name=NAME,
                    video_url=f"{VIDEO_DIR}/chunk_{i}.mp4",
                )
            )
        s.commit()
        print(f"seeded project {project.id} with {len(TOPICS)} chunks")


if __name__ == "__main__":
    main()