from django.conf import settings
from django.urls import include, path
from shop import views

urlpatterns = [
    path('ping/', views.ping),
    path('orders/', views.orders),
    path('varied/<int:n>/', views.varied),
    path('slow/', views.slow),
    path('body/', views.body),
]
if settings.SILK:
    urlpatterns.append(path('silk/', include('silk.urls', namespace='silk')))
if 'debug_toolbar' in settings.INSTALLED_APPS:
    urlpatterns.append(path('__debug__/', include('debug_toolbar.urls')))


def always(request):
    return True
