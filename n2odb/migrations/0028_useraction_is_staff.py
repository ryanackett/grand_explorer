from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('n2odb', '0027_treatment_system'),
    ]

    operations = [
        migrations.AddField(
            model_name='useraction',
            name='is_staff',
            field=models.BooleanField(default=False),
        ),
        # Label only: match the value views.download_zip has always stored.
        migrations.AlterField(
            model_name='useraction',
            name='action_type',
            field=models.CharField(choices=[('EXPLORE', 'Map Exploration'), ('DOWNLOAD_CART', 'Data Download')], max_length=20),
        ),
    ]
