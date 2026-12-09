from django.db import models
from django.conf import settings


class HandSignSample(models.Model):
    label = models.CharField(max_length=100)
    image = models.BinaryField()
    content_type = models.CharField(max_length=20)
    landmarks = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class HandSignVideo(models.Model):
    sample = models.OneToOneField(HandSignSample, on_delete=models.CASCADE, related_name="motion_video")
    video = models.BinaryField()
    content_type = models.CharField(max_length=20)
    sequence = models.JSONField()
    features = models.JSONField(null=True, blank=True)


class LessonLevel(models.Model):
    title = models.CharField(max_length=100)
    description = models.CharField(max_length=240, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]


class LessonActivity(models.Model):
    class Kind(models.TextChoices):
        IMITATE = "imitate", "Watch and imitate"
        SIGN = "sign", "Show the sign"
        MATCH = "match", "Connect the dots"
        SENTENCE = "sentence", "Build a sentence"
        VARIATION = "variation", "Same sign, different signer"

    level = models.ForeignKey(LessonLevel, related_name="activities", on_delete=models.CASCADE)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    prompt = models.CharField(max_length=240, blank=True)
    position = models.PositiveIntegerField()

    class Meta:
        ordering = ["position"]


class ActivityPicture(models.Model):
    activity = models.ForeignKey(LessonActivity, related_name="pictures", on_delete=models.CASCADE)
    sample = models.ForeignKey(HandSignSample, on_delete=models.PROTECT, null=True, blank=True)
    position = models.PositiveIntegerField()

    class Meta:
        ordering = ["position"]


class LearnerLevelProgress(models.Model):
    learner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="lesson_progress")
    level = models.ForeignKey(LessonLevel, on_delete=models.CASCADE)
    position = models.PositiveIntegerField(default=0)
    completed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["learner", "level"], name="unique_learner_level_progress")]


class LearnerReviewItem(models.Model):
    learner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="lesson_reviews")
    activity = models.ForeignKey(LessonActivity, on_delete=models.CASCADE)
    due_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["learner", "activity"], name="unique_learner_review_activity")]
        indexes = [models.Index(fields=["learner", "due_at"])]


class LearnerFeedback(models.Model):
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    message = models.CharField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class DictionaryCategory(models.Model):
    name = models.CharField(max_length=60, unique=True)

    class Meta:
        ordering = ["name"]


class DictionaryWord(models.Model):
    category = models.ForeignKey(DictionaryCategory, related_name="words", on_delete=models.CASCADE)
    term = models.CharField(max_length=100)

    class Meta:
        ordering = ["term"]
        constraints = [models.UniqueConstraint(fields=["category", "term"], name="unique_dictionary_category_term")]


class DictionarySearch(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    term = models.CharField(max_length=100)
    normalized_term = models.CharField(max_length=300)
    last_searched_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-last_searched_at", "-pk"]
        constraints = [models.UniqueConstraint(fields=["user", "normalized_term"], name="unique_dictionary_user_term")]
