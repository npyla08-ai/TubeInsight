
import sqlite3

# Connect to SQLite
connection = sqlite3.connect("tubeinsight.db")

cursor = connection.cursor()

# Find recipes belonging to folder 1
cursor.execute(
    "SELECT id, title FROM files WHERE folder_id = ?",
    (2,)
)

recipes = cursor.fetchall()

# Display saved recipes
if len(recipes) == 0:
    print("No recipes found in this folder.")
else:
    for recipe in recipes:
        print("Recipe ID:", recipe[0])
        print("Recipe Title:", recipe[1])
        print("--------------------")

connection.close()
