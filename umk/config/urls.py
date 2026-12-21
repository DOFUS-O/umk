from django.contrib import admin
from django.urls import path, include

# SEC-LIMIT: block=True у django-ratelimit поднимает Ratelimited, который Django
# отдаёт через handler403 как 403. Подменяем на корректный 429 Too Many Requests.
handler403 = 'core.urls.ratelimited_handler'

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('core.urls')),
]
