from django.urls import path

from .views import login, logout, me, refresh, register

app_name = "accounts"

urlpatterns = [
    path("register/", register, name="register"),
    path("login/", login, name="login"),
    path("refresh/", refresh, name="refresh"),
    path("logout/", logout, name="logout"),
    path("me/", me, name="me"),
]