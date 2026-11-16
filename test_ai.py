"""Standalone script for testing Gemini recipe generation on a YouTube video."""
import os
from dotenv import load_dotenv
from google import genai
from google.genai.errors import APIError
from test_transcript import get_video_transcript

if __name__ == '__main__':
    load_dotenv('.env')
    video_id = "t5OYBRtw1JM"
    transcript = get_video_transcript(video_id)
    print("Transcript characters:", len(transcript))

    client = genai.Client(api_key=os.environ.get('GEMINI_API_KEY'))
    prompt = f"""You are an assistant that converts cooking video transcripts into clear English recipes.
The transcript may be in Telugu.
Read the transcript and generate:
1. Recipe title
2. Ingredients with quantities
3. Step-by-step cooking instructions
4. Important cooking tips

Rules:
- Only use information mentioned in the transcript.
- Do not invent ingredients or quantities.
- If a quantity is missing, write "Not specified".
- Write the final recipe in English.

Transcript:
{transcript}
"""
    try:
        response = client.models.generate_content(
            model="gemini-3.5-flash",
            contents=prompt
        )
        print("\nAI Generated Recipe:\n")
        print(response.text)
    except APIError as error:
        print("AI request failed")
        print("Status code:", error.code)
        print("Error:", error.message)
