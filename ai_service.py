"""Structured, multilingual Gemini content generation."""
import json
import os
import time
from pathlib import Path
from typing import Literal
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / '.env'
if ENV_PATH.exists():
    load_dotenv(dotenv_path=ENV_PATH, override=True)

ContentType = Literal['auto', 'recipe', 'study_notes', 'tutorial', 'summary']
OutputLanguage = Literal[
    'English', 'Hindi', 'Telugu', 'Tamil', 'Kannada', 'Malayalam',
    'Bengali', 'Marathi', 'Gujarati', 'Punjabi', 'Odia', 'Assamese',
    'Urdu', 'Nepali', 'Sanskrit', 'Konkani', 'Dogri', 'Maithili',
    'Santali', 'Bodo', 'Manipuri', 'Kashmiri', 'Sindhi',
    'Arabic', 'Chinese', 'Dutch', 'French', 'German', 'Indonesian',
    'Italian', 'Japanese', 'Korean', 'Portuguese', 'Russian',
    'Spanish', 'Thai', 'Turkish', 'Vietnamese',
]


class Recipe(BaseModel):
    title: str
    category: str
    ingredients: list[str]
    steps: list[str]
    tips: list[str]


class QuizQuestion(BaseModel):
    question: str
    options: list[str] = Field(default_factory=list)
    correct_answer: str
    explanation: str


class Quiz(BaseModel):
    title: str
    topic: str
    questions: list[QuizQuestion] = Field(default_factory=list)


class GeneratedContent(BaseModel):
    title: str
    category: str
    content_type: Literal['recipe', 'study_notes', 'tutorial', 'summary']
    summary: str
    key_points: list[str] = Field(default_factory=list)
    sections: list[str] = Field(default_factory=list)
    detailed_notes: list[str] = Field(default_factory=list)
    more_reference: str = Field(default="")
    ingredients: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    tips: list[str] = Field(default_factory=list)
    code_snippets: list[str] = Field(default_factory=list)


def _get_candidate_models() -> list[str]:
    if ENV_PATH.exists():
        load_dotenv(dotenv_path=ENV_PATH, override=True)
    custom = os.environ.get('GEMINI_MODEL')
    # Resilient fallback chain for temporary high-demand / 503 spikes or deprecated models
    defaults = [
        'gemini-3.5-flash',
        'gemini-3.5-flash-lite',
        'gemini-3.8-flash',
        'gemini-2.5-flash',
        'gemini-2.0-flash',
    ]
    models = []
    if custom:
        models.append(custom)
    for m in defaults:
        if m not in models:
            models.append(m)
    return models


def _generate_with_retry_and_fallback(client: genai.Client, contents: str, instruction: str) -> str:
    candidate_models = _get_candidate_models()
    last_error = None

    for model_name in candidate_models:
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=instruction,
                        response_mime_type='application/json',
                        response_schema=GeneratedContent,
                        temperature=0.2,
                    ),
                )
                if response.text and response.text.strip():
                    return response.text
                raise ValueError('AI response was empty')
            except Exception as e:
                last_error = e
                err_str = str(e)
                # Check if model is deprecated, not found (404), or unavailable
                is_model_unavailable = any(
                    code in err_str for code in (
                        '404', 'NOT_FOUND', 'no longer available', 'deprecated', 'is not found', 'not supported'
                    )
                )
                if is_model_unavailable:
                    break  # Move immediately to next candidate model

                # Check for transient capacity / 503 / 429 error
                is_transient = any(
                    code in err_str for code in (
                        '503', 'UNAVAILABLE', '429', 'RESOURCE_EXHAUSTED', 'high demand', 'overloaded'
                    )
                )
                if is_transient:
                    if attempt == 0:
                        time.sleep(1.2)
                        continue
                    else:
                        break  # Move to next candidate model in fallback list
                else:
                    # For other errors, try the next model rather than immediately failing
                    break

    raise last_error or RuntimeError('All candidate Gemini AI models were unavailable')


def generate_content(transcript: str, output_language: OutputLanguage = 'English',
                     content_type: ContentType = 'auto') -> GeneratedContent:
    if not transcript.strip():
        raise ValueError('Transcript cannot be empty')
    instruction = f'''You are TubeInsight, a faithful multilingual YouTube knowledge organizer.
Required output language: {output_language}. Translate ALL generated text into {output_language}, including title.
The JSON property names stay in English. Use only evidence supported by the transcript and visual video input.
Do not invent facts, product specifications, ingredient quantities, or timestamps.
Requested format: {content_type}.

CORE STRUCTURE GUIDELINES:
1. Summary at the Top ('summary'): Provide a clear, comprehensive summary of the video topic at the top.
2. Rich Key Points ('key_points'): Provide at least 5 to 8 detailed, high-value key takeaways and insights.
3. Detailed Elaborated Notes ('detailed_notes'):
   - You MUST provide thorough, detailed notes that elaborate on the video content first.
   - Do NOT give brief or superficial bullets. Explain the underlying concepts, mechanics, reasoning, rules, and examples shown in the video in depth.
4. For More Reference Field ('more_reference'):
   - Add an extensive reference field starting explicitly with "For more reference, go through this:".
   - Include elaborated reference data, deeper theoretical foundations, best practices, real-world use cases, and extended study guidance.

If format is study_notes or video is educational/lesson:
- Set content_type to "study_notes".
- Comprehensive summary in 'summary'.
- In-depth, fully elaborated video content explanations in 'detailed_notes'.
- Detailed topic-by-topic breakdowns in 'sections'.
- Extended deep-dive study material in 'more_reference'.

If format is tutorial or video is a how-to guide:
- Set content_type to "tutorial".
- Clear summary in 'summary'.
- Complete, sequential chronological actions in 'steps'.
- Elaboration on how and why each step works in 'detailed_notes'.
- Troubleshooting, alternatives, and advanced guidance in 'more_reference'.

If format is recipe or video is about cooking:
- Set content_type to "recipe".
- You MUST extract every ingredient mentioned with its quantity/measurement into the 'ingredients' array.
- You MUST extract complete, sequential cooking instructions into the 'steps' array.
- Extract any chef tips, resting times, or heat guidance into 'tips'.
- Provide a concise summary in 'summary'.
- Do NOT output empty ingredients or steps for cooking content.

Programming, Coding, CLI & Technical Content:
- If the video or transcript demonstrates, explains, or discusses programming, coding, scripting, software engineering, terminal commands, or syntax:
  - You MUST extract the exact runnable code snippet(s), command(s), or syntax example(s) into the 'code_snippets' array (e.g. print("Hello, World!"), multi-line functions, classes, shell commands, or queries).
  - If code is demonstrated or described in words, faithfully reconstruct the exact runnable code snippet into 'code_snippets'.
  - Never omit code from programming tutorials, lessons, or technical guides!
  - Code snippets inside 'code_snippets' must preserve valid programming syntax, correct quotation marks, indentation, and standard keywords (e.g. print, def, class, import).

ALL generated text values (title, summary, ingredients, steps, tips, key_points, sections, detailed_notes, more_reference) MUST be written in {output_language} using its proper script.
The title must be natural and descriptive in {output_language}.
A missing fact should be omitted, not guessed.'''
    if ENV_PATH.exists():
        load_dotenv(dotenv_path=ENV_PATH, override=True)
    api_key = os.environ.get('GEMINI_API_KEY')
    client = genai.Client(api_key=api_key or None)
    text = _generate_with_retry_and_fallback(client, f'Transcript:\n{transcript}', instruction)
    result = GeneratedContent.model_validate_json(text)
    if content_type != 'auto' and result.content_type != content_type:
        result.content_type = content_type
    return result


def generate_recipe(transcript: str, output_language: str = 'English') -> Recipe:
    """Keep earlier lesson scripts compatible."""
    result = generate_content(transcript, output_language, 'recipe')
    return Recipe(title=result.title, category=result.category,
                  ingredients=result.ingredients, steps=result.steps, tips=result.tips)


def translate_content(content: dict, target_language: OutputLanguage,
                      content_type: ContentType = 'auto') -> GeneratedContent:
    """Translate existing structured content into another language using Gemini."""
    if not os.environ.get('GEMINI_API_KEY'):
        raise ValueError('GEMINI_API_KEY not configured')

    target_type = content.get('content_type', 'summary') if content_type == 'auto' else content_type

    instruction = f'''You are TubeInsight, a faithful multilingual YouTube knowledge organizer.
Required output language: {target_language}. Translate ALL text values faithfully into {target_language}.
Translate title, category, summary, ingredients, steps, tips, key_points, and sections naturally into {target_language}.
The JSON property names must remain in English.
Do not lose or change any facts, product specifications, ingredient quantities, steps, or tips.
The content_type must be "{target_type}".
If the source has ingredients, you MUST translate and keep every single ingredient in 'ingredients'.
If the source has steps, you MUST translate and keep every single step in 'steps'.
If the source has tips, you MUST translate and keep every single tip in 'tips'.
If the source has key_points, you MUST translate and keep every key point in 'key_points'.
If the source has sections, you MUST translate and keep every section in 'sections'.
If the source has detailed_notes, you MUST translate and keep every note in 'detailed_notes'.
If the source has more_reference, you MUST translate and keep it in 'more_reference'.
If the source has code_snippets, you MUST keep them in 'code_snippets' with their valid programming syntax intact (do NOT translate programming keywords like print, def, class, import, return; keep the code runnable).
Never drop or truncate ingredients or steps during translation!
The title and all text must be written naturally in the proper script of {target_language}.'''

    if ENV_PATH.exists():
        load_dotenv(dotenv_path=ENV_PATH, override=True)
    api_key = os.environ.get('GEMINI_API_KEY')
    client = genai.Client(api_key=api_key or None)
    text = _generate_with_retry_and_fallback(
        client,
        f'Structured content to translate:\n{json.dumps(content, ensure_ascii=False, indent=2)}',
        instruction
    )
    result = GeneratedContent.model_validate_json(text)
    if target_type in ('recipe', 'study_notes', 'tutorial', 'summary'):
        result.content_type = target_type
    return result


def generate_quiz(content: dict, language: OutputLanguage = 'English') -> Quiz:
    """Generate high-quality practice questions and quiz based on study notes or tutorial."""
    if ENV_PATH.exists():
        load_dotenv(dotenv_path=ENV_PATH, override=True)
    api_key = os.environ.get('GEMINI_API_KEY')
    if not api_key:
        raise ValueError('GEMINI_API_KEY not configured')

    client = genai.Client(api_key=api_key)
    instruction = f'''You are TubeInsight Quiz Master, an expert educator.
Create a high-quality practice quiz of 4 to 5 questions based on the provided study notes, tutorial, code, or summary.
Target language: {language}. All questions, options, correct answers, and explanations MUST be written in {language}.
Each question should be a clear, practical question testing understanding of the core concepts, syntax, or facts taught in the content.
Provide 4 distinct multiple-choice options (e.g. A, B, C, D) for each question.
Clearly indicate the correct option text in 'correct_answer', and provide a helpful, concise explanation in 'explanation'.'''

    content_summary = (
        f"Title: {content.get('title', '')}\n"
        f"Summary: {content.get('summary', '')}\n"
        f"Key Points: {content.get('key_points', [])}\n"
        f"Detailed Notes: {content.get('detailed_notes', [])}\n"
        f"Code: {content.get('code_snippets', [])}\n"
        f"Steps: {content.get('steps', [])}\n"
        f"Reference: {content.get('more_reference', '')}"
    )

    candidate_models = _get_candidate_models()
    last_error = None

    for model_name in candidate_models:
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=content_summary,
                    config=types.GenerateContentConfig(
                        system_instruction=instruction,
                        response_mime_type='application/json',
                        response_schema=Quiz,
                        temperature=0.3,
                    ),
                )
                if response.text and response.text.strip():
                    return Quiz.model_validate_json(response.text)
                raise ValueError('AI response was empty')
            except Exception as e:
                last_error = e
                err_str = str(e)
                if any(code in err_str for code in ('404', 'NOT_FOUND', 'deprecated', 'is not found')):
                    break
                if any(code in err_str for code in ('503', 'UNAVAILABLE', '429', 'RESOURCE_EXHAUSTED', 'high demand', 'overloaded')):
                    if attempt == 0:
                        time.sleep(1.2)
                        continue
                    break
                break

    raise last_error or RuntimeError('Failed to generate practice quiz')

