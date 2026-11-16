import sqlite3

connection = sqlite3.connect("tubeinsight.db")
connection.execute("PRAGMA foreign_keys = ON")
cursor = connection.cursor()

# Find all folders
cursor.execute("SELECT id, name FROM folders ORDER BY id")
folders = cursor.fetchall()

print("Current folders:", folders)

# Keep the first folder with each name
seen = {}

for folder_id, folder_name in folders:
    if folder_name not in seen:
        seen[folder_name] = folder_id
    else:
        original_id = seen[folder_name]

        # Move saved files to the original folder
        cursor.execute(
            "UPDATE files SET folder_id = ? WHERE folder_id = ?",
            (original_id, folder_id)
        )

        # Remove the duplicate folder
        cursor.execute(
            "DELETE FROM folders WHERE id = ?",
            (folder_id,)
        )

cursor.execute(
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_folders_name ON folders(name)"
)
connection.commit()

cursor.execute("SELECT id, name FROM folders ORDER BY id")
print("Cleaned folders:", cursor.fetchall())

connection.close()
