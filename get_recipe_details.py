import sqlite3
import json

connection = sqlite3.connect("tubeinsight.db")

cursor = connection.cursor()

# Search for recipe ID 1
cursor.execute(
    "SELECT title, content FROM files WHERE id = ?",
    (999,)
)

recipe = cursor.fetchone()

if recipe is None:
    print("Recipe not found!")
else:
    title = recipe[0]
    content = json.loads(recipe[1])

    print("Recipe:", title)

    print("\nIngredients:")
    for ingredient in content["ingredients"]:
        print("-", ingredient)

    print("\nCooking Steps:")
    for step in content["steps"]:
        print("-", step)

connection.close()
