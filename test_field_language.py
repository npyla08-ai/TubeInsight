
from language_validator import detect_script

requested_language = "Hindi"

recipe_fields = {
    "title": "ఫారం కోడి పులావ్",
    "category": "मुख्य पकवान",
    "ingredient": "1 किलो चिकन"
}

for field_name, value in recipe_fields.items():
    detected = detect_script(value)

    if detected != requested_language:
        print(f"{field_name}: Language mismatch!")
        print(f"Expected: {requested_language}")
        print(f"Detected: {detected}")
    else:
        print(f"{field_name}: Language correct!")
