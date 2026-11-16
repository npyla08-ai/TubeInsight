
import sqlite3
import json

# Connect to the SQLite database
connection = sqlite3.connect("tubeinsight.db")
connection.execute("PRAGMA foreign_keys = ON")

cursor = connection.cursor()

# Read our AI-generated recipe
with open("recipe.json", "r", encoding="utf-8") as file:
    recipe = json.load(file)

# Get the recipe title
title = recipe["title"]

# Convert the recipe back into a JSON string
content = json.dumps(recipe, ensure_ascii=False)

# Find the My Recipes folder
cursor.execute(
    "SELECT id FROM folders WHERE name = ?",
    ("My Recipes",)
)

folder = cursor.fetchone()

if folder is None:
    print("My Recipes folder not found!")
else:
    folder_id = folder[0]

    # Save recipe inside the folder
    cursor.execute(
        """
        INSERT INTO files (title, content, folder_id)
        VALUES (?, ?, ?)
        """,
        (title, content, folder_id)
    )

    connection.commit()

    print("Recipe saved successfully!")
    print("Recipe title:", title)
    print("Folder ID:", folder_id)

connection.close()
