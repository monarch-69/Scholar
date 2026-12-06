"""Loads backend/.env. Import this before reading any setting: several
modules read their limits from the environment when they are imported."""
from dotenv import load_dotenv

load_dotenv()
