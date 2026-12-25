from django.apps import AppConfig


class SilkAppConfig(AppConfig):
    default_auto_field = "django.db.models.AutoField"
    name = "silk"

    def ready(self):
        from django.db.models.signals import post_migrate

        from silk import checks  # noqa: F401
        from silk.packing import forget_texts

        # Also sent after a flush, which empties the tables the remembered ids point into.
        post_migrate.connect(forget_texts, dispatch_uid='silk_forget_texts')
