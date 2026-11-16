
from ai_service import Recipe
from language_validator import validate_recipe_language

recipe = Recipe(
    title="ఫారం కోడి పులావ్",
    category="मुख्य पकवान",
    ingredients=["1 किलो चिकन"],
    steps=["चिकन को अच्छी तरह पकाएं।"],
    tips=["गरम परोसें।"]
)

result = validate_recipe_language(recipe, "Hindi")

print(result)
