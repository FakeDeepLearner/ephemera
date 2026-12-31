from django.urls import path

from .views import *

# Signup, login and password reset aren't here: those are allauth's, under _allauth/.
app_name = 'users'

urlpatterns = [
    path('recipient-addresses/', user_recipient_addresses, name='user-recipient-addresses'),
]
