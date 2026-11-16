from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base

DATABASE_URL = "sqlite:///./localai.db"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False}
)

def enable_foreign_keys(conn, connection_record):
    cursor = conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()

event.listens_for(engine, "connect")(enable_foreign_keys)

Base = declarative_base()