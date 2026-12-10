from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("accounts", "0003_case_insensitive_username")]

    operations = [
        AddIndexConcurrently(
            model_name="refreshsession",
            index=models.Index(fields=["expires_at", "id"], name="refresh_session_expiry_idx"),
        ),
    ]
