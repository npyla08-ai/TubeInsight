
from google import genai
from google.genai import types
from pydantic import BaseModel
from test_transcript import get_video_transcript
import json
# Step 1: Define the recipe structure
class Recipe(BaseModel):
    title: str
    category: str
    ingredients: list[str]
    steps: list[str]
    tips: list[str]

# Step 2: Extract the transcript
video_id = "t5OYBRtw1JM"

transcript = get_video_transcript(video_id)

print("Transcript characters:", len(transcript))

# Step 3: Connect to Gemini
client = genai.Client()

# Step 4: Create the prompt
prompt = f"""
Convert the following Telugu cooking transcript
into an organized English recipe.

Extract the recipe title, ingredients,
quantities, cooking steps, and useful tips.

Important rules:
- Use only information found in the transcript.
- Do not invent ingredients or cooking instructions.
- If a quantity is missing, say "Not specified".
- Keep the cooking steps in the original order.
- Write everything in English.

Transcript:
{transcript}
"""

# Step 5: Request structured JSON
response = client.models.generate_content(
    model="gemini-3.5-flash-lite",
    contents=prompt,
    config=types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=Recipe
    )
)

# Step 6: Display the result
print(response.text)



# Convert Gemini JSON text to Python data
recipe_data = json.loads(response.text)

# Save recipe data to a JSON file
with open("recipe.json", "w", encoding="utf-8") as file:
    json.dump(recipe_data, file, indent=4, ensure_ascii=False)

print("Recipe saved successfully!")
