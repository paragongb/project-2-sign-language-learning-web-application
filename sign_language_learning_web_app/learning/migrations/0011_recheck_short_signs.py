from django.db import migrations


def recheck_short_signs(apps, schema_editor):
    from learning.recognition import InvalidSequence, MAX_UPLOAD_FRAMES, describe_motion

    videos = apps.get_model("learning", "HandSignVideo").objects.using(schema_editor.connection.alias)
    pending = videos.filter(features__isnull=True)
    for pk, sequence in pending.values_list("pk", "sequence").iterator(chunk_size=100):
        try:
            features = describe_motion(sequence, max_frames=MAX_UPLOAD_FRAMES)
        except InvalidSequence:
            continue
        pending.filter(pk=pk).update(features=features)


class Migration(migrations.Migration):
    dependencies = [("learning", "0010_allow_unrecognized_video_clips")]

    operations = [migrations.RunPython(recheck_short_signs, migrations.RunPython.noop)]
