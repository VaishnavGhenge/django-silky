"""A small API on Django REST framework and Ninja, for tests of what Silk says about API projects."""
from django.contrib.auth.models import Group, Permission, User
from django.http import HttpResponse
from django.urls import include, path
from django.views.generic import ListView
from ninja import NinjaAPI, Schema
from rest_framework import renderers, routers, serializers, viewsets


class PermissionSerializer(serializers.ModelSerializer):
    app = serializers.CharField(source='content_type.app_label')

    class Meta:
        model = Permission
        fields = ['id', 'app']


class GroupSerializer(serializers.ModelSerializer):
    perms = PermissionSerializer(
        source='permissions',
        many=True,
    )

    class Meta:
        model = Group
        fields = ['name', 'perms']


class UserSerializer(serializers.ModelSerializer):
    groups = GroupSerializer(many=True)

    class Meta:
        model = User
        fields = ['username', 'groups', 'user_permissions']


class StaffSerializer(UserSerializer):
    pass


class Base(viewsets.ReadOnlyModelViewSet):
    queryset = User.objects.order_by('id')
    renderer_classes = [renderers.JSONRenderer]
    authentication_classes = []
    permission_classes = []


class Users(Base):
    serializer_class = UserSerializer


class Staff(Base):
    serializer_class = StaffSerializer


class Permissions(Base):
    queryset = Permission.objects.order_by('id')[:5]
    serializer_class = PermissionSerializer


class UserPages(ListView):
    model = User
    ordering = ['id']
    paginate_by = 1

    def render_to_response(self, context, **kwargs):
        return HttpResponse()


class PermissionOut(Schema):
    id: int


class GroupOut(Schema):
    name: str
    permissions: list[PermissionOut]


class UserOut(Schema):
    username: str
    groups: list[GroupOut]


api = NinjaAPI(urls_namespace='silk-tests')


@api.get('/users', response=list[UserOut])
def ninja_users(request):
    return User.objects.order_by('id')


router = routers.SimpleRouter()
router.register('users', Users, 'users')
router.register('staff', Staff, 'staff')
router.register('permissions', Permissions, 'permissions')

urlpatterns = [
    path('silk/', include('silk.urls', namespace='silk')),
    path('drf/', include(router.urls)),
    path('ninja/', api.urls),
    path('pages/', UserPages.as_view()),
]
