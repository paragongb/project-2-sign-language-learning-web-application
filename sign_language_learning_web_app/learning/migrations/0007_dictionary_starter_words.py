from django.db import migrations


STARTER_WORDS = {
    "Greetings": ("hello", "goodbye", "good morning", "good night", "please", "thank you"),
    "Family": ("family", "mother", "father", "sister", "brother", "child"),
    "Food and drink": ("food", "water", "bread", "rice", "apple", "milk"),
    "Feelings": ("happy", "sad", "angry", "tired", "scared", "excited"),
    "Places": ("home", "school", "hospital", "library", "restaurant", "park"),
    "Numbers": ("one", "two", "three", "four", "five", "ten"),
}


def add_starter_words(apps, schema_editor):
    categories = apps.get_model("learning", "DictionaryCategory").objects.using(schema_editor.connection.alias)
    words = apps.get_model("learning", "DictionaryWord").objects.using(schema_editor.connection.alias)
    for name, terms in STARTER_WORDS.items():
        category, _ = categories.get_or_create(name=name)
        for term in terms:
            words.get_or_create(category=category, term=term)


class Migration(migrations.Migration):
    dependencies = [("learning", "0006_dictionary_categories_and_history")]
    operations = [migrations.RunPython(add_starter_words, migrations.RunPython.noop)]
