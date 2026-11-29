from django.apps import AppConfig


class DocumentsConfig(AppConfig):
    """HR document repository: validated uploads, private storage, authorized downloads."""

    name = "apps.documents"
    label = "documents"
    verbose_name = "HR documents"
