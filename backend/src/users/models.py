import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models

# Create your models here.

class CustomUserManager(BaseUserManager):

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError('The Email field must be set')

        email = self.normalize_email(email)
        user = self.model(email = email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)

        if not extra_fields.get('is_staff'):
            raise ValueError('Superuser must have is_staff=True.')
        if not extra_fields.get('is_superuser'):
            raise ValueError('Superuser must have is_superuser=True.')
        if not extra_fields.get('is_active'):
            raise ValueError('Superuser must have is_active=True.')

        return self.create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):

    user_id = models.UUIDField(default = uuid.uuid4, editable = False, primary_key = True)
    email = models.EmailField(unique = True, blank = False, null = False)
    created_at = models.DateTimeField(auto_now_add = True)
    is_staff = models.BooleanField(default = False)
    # A real field, so that create_superuser(is_active=True) works and an account can be
    # switched off without deleting it.
    is_active = models.BooleanField(default = True)

    objects = CustomUserManager()
    USERNAME_FIELD = 'email'
    class Meta:
        db_table = 'users'


