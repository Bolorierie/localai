from pathlib import Path

from dotenv import load_dotenv

# Settings such as LOCALAI_MODEL live in a .env file in the project root.
# Real environment variables take precedence over the file.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")
