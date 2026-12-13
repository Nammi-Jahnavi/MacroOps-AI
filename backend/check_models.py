
"""Utility for verifying that SQLAlchemy models load successfully.

This script does not inspect or call Gemini models.
"""

from app.db.base import Base
import app.models

print("Registered database tables:")

for table in Base.metadata.sorted_tables:
    print(f"- {table.name}")

print("\nAll models loaded successfully!")

