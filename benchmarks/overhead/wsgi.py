import tools

tools.start()

from django.core.wsgi import get_wsgi_application  # noqa: E402

application = get_wsgi_application()
