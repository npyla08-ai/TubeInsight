from ai_service import generate_recipe

sample_transcript = """
Today we are preparing tomato rice.
Take two cups of cooked rice.
Heat one spoon of oil.
Add one chopped onion and two tomatoes.
Cook until tomatoes become soft.
Add salt and turmeric powder.
Mix the cooked rice and serve.
"""

recipe = generate_recipe(sample_transcript)

print("Title:", recipe.title)
print("Category:", recipe.category)
print("Ingredients:", recipe.ingredients)
print("Steps:", recipe.steps)
print("Tips:", recipe.tips)
