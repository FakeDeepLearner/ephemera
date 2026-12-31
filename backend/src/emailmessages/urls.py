from django.urls import path

from .views import *

app_name = 'emailmessages'

urlpatterns = [
    # For the sender
    path('list/', email_message_list, name='email-message-list'),
    path('overview/', email_message_overview, name='email-message-overview'),
    path('create/', email_message_create, name='email-message-create'),
    path('bulk/revoke/', email_message_bulk_revoke, name='email-message-bulk-revoke'),
    path('bulk/delete/', email_message_bulk_delete, name='email-message-bulk-delete'),
    path('messages/<uuid:message_id>/', email_message_detail, name='email-message-detail'),
    path('recipients/<uuid:recipient_id>/revoke/', email_recipient_revoke, name='email-recipient-revoke'),
    path('messages/<uuid:message_id>/revoke/', email_message_revoke, name='email-message-revoke'),
    path('messages/<uuid:message_id>/delete/', email_message_delete, name='email-message-delete'),
    path('recipients/<uuid:recipient_id>/delete/', email_message_recipient_delete,
         name='email-recipient-delete'),
    path('recipients/<uuid:recipient_id>/statistics/', email_recipient_usage_statistics,
         name='email-recipient-usage-statistics'),

    # For recipients
    path('recipients/<uuid:recipient_id>/', email_message_view, name='email-recipient-view'),
    path('recipients/<uuid:recipient_id>/request-password/', email_message_request_password,
         name='email-recipient-request-password'),
    path('recipients/<uuid:recipient_id>/view/', email_message_view_with_password, name='email-message-view'),
]
