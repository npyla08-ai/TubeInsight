import sqlite3

# Connect to the database
connection = sqlite3.connect("tubeinsight.db")
connection.execute("PRAGMA foreign_keys = ON")
# Create a cursor
cursor = connection.cursor()

# Create a folders table
cursor.execute("""
CREATE TABLE IF NOT EXISTS folders (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
)
""")
cursor.execute("""
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    folder_id INTEGER NOT NULL,
    FOREIGN KEY (folder_id) REFERENCES folders(id)
)
""")


cursor.execute(
    "INSERT INTO folders (name) VALUES (?)",
    ("My Recipes",)
)

cursor.execute(
    "INSERT INTO folders (name) VALUES (?)",
    ("Study Notes",)
)
# Save changes
connection.commit()

cursor.execute(
    "SELECT * FROM folders WHERE name = ?",
    ("My Recipes",)
)

folder = cursor.fetchone()

print(folder)
# cursor.execute("SELECT * FROM folders")
# 
# folders = cursor.fetchall()
# 
# for folder in folders:
#     print(folder)

# Close connection

cursor.execute(
    "SELECT name FROM sqlite_master WHERE type = 'table'"
)

tables = cursor.fetchall()

print("Database tables:", tables)

connection.close()

print("Database and folders table created!")
