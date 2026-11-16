"""Unicode script checks for multilingual output validation."""

# Language → expected script mapping
LANGUAGE_SCRIPT = {
    # Devanagari script languages
    'Hindi': 'Devanagari', 'Marathi': 'Devanagari', 'Sanskrit': 'Devanagari',
    'Nepali': 'Devanagari', 'Konkani': 'Devanagari', 'Dogri': 'Devanagari',
    'Bodo': 'Devanagari', 'Maithili': 'Devanagari',
    # Bengali-Assamese script
    'Bengali': 'Bengali', 'Assamese': 'Bengali', 'Manipuri': 'Bengali',
    # Other Indic scripts
    'Gujarati': 'Gujarati', 'Punjabi': 'Gurmukhi', 'Odia': 'Odia',
    'Tamil': 'Tamil', 'Telugu': 'Telugu', 'Kannada': 'Kannada',
    'Malayalam': 'Malayalam',
    # Arabic script languages
    'Urdu': 'Arabic', 'Sindhi': 'Arabic', 'Kashmiri': 'Arabic',
    # Ol Chiki script
    'Santali': 'OlChiki',
    # Latin script languages
    'English': 'Latin', 'French': 'Latin', 'Spanish': 'Latin',
    'German': 'Latin', 'Portuguese': 'Latin', 'Italian': 'Latin',
    'Dutch': 'Latin', 'Indonesian': 'Latin', 'Vietnamese': 'Latin',
    'Turkish': 'Latin',
    # Other world scripts
    'Arabic': 'Arabic', 'Russian': 'Cyrillic', 'Thai': 'Thai',
    'Chinese': 'CJK', 'Japanese': 'CJK', 'Korean': 'Hangul',
}

# Script → Unicode code-point ranges
SCRIPT_RANGES = {
    'Devanagari': [(0x0900, 0x097F), (0xA8E0, 0xA8FF)],
    'Bengali':    [(0x0980, 0x09FF)],
    'Gurmukhi':   [(0x0A00, 0x0A7F)],
    'Gujarati':   [(0x0A80, 0x0AFF)],
    'Odia':       [(0x0B00, 0x0B7F)],
    'Tamil':      [(0x0B80, 0x0BFF)],
    'Telugu':     [(0x0C00, 0x0C7F)],
    'Kannada':    [(0x0C80, 0x0CFF)],
    'Malayalam':  [(0x0D00, 0x0D7F)],
    'Arabic':     [(0x0600, 0x06FF), (0x0750, 0x077F), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF)],
    'OlChiki':    [(0x1C50, 0x1C7F)],
    'Latin':      [(0x0041, 0x005A), (0x0061, 0x007A), (0x00C0, 0x024F)],
    'Cyrillic':   [(0x0400, 0x04FF), (0x0500, 0x052F)],
    'CJK':        [(0x4E00, 0x9FFF), (0x3400, 0x4DBF), (0x3040, 0x30FF)],
    'Hangul':     [(0xAC00, 0xD7AF), (0x1100, 0x11FF), (0x3130, 0x318F)],
    'Thai':       [(0x0E00, 0x0E7F)],
}


def detect_script(value: str) -> str:
    """Return the dominant Unicode script name in *value*."""
    counts: dict[str, int] = {}
    for char in value:
        cp = ord(char)
        for script, ranges in SCRIPT_RANGES.items():
            if any(start <= cp <= end for start, end in ranges):
                counts[script] = counts.get(script, 0) + 1
                break
    return max(counts, key=counts.get) if counts else 'Unknown'


def validate_recipe_language(recipe, expected_language):
    """Validate recipe fields against expected language script."""
    expected_script = LANGUAGE_SCRIPT.get(expected_language)
    if not expected_script:
        return {'valid': True}
    fields = {
        'title': [recipe.title], 'category': [recipe.category],
        'ingredients': recipe.ingredients, 'steps': recipe.steps,
        'tips': recipe.tips,
    }
    for field_name, values in fields.items():
        for value in values:
            detected = detect_script(value)
            if detected in ('Unknown', expected_script):
                continue
            return {'valid': False, 'field': field_name,
                    'expected': expected_language, 'detected': detected}
    return {'valid': True}


def validate_generated_language(content, expected_language):
    """Catch obviously wrong writing system in generated output.

    This heuristic is not a guarantee of correct language or translation.
    """
    expected_script = LANGUAGE_SCRIPT.get(expected_language)
    if not expected_script:
        return {'valid': True}
    fields = [('title', content.title), ('summary', content.summary)]
    fields += [('section', v) for v in content.sections]
    fields += [('step', v) for v in content.steps]
    for field, value in fields:
        detected = detect_script(value)
        if detected in ('Unknown', expected_script):
            continue
        # Tolerate short Latin phrases (brand names, abbreviations) in non-Latin output.
        if expected_script != 'Latin' and detected == 'Latin' and len(value) < 40:
            continue
        return {'valid': False, 'field': field, 'detected': detected,
                'expected': expected_language}
    return {'valid': True}
