from django.urls import path

from .views import *

app_name = 'transfers'

urlpatterns = [
    # For the sender
    path('list/', file_transfer_list, name='file-transfer-list'),
    path('overview/', file_transfer_overview, name='file-transfer-overview'),
    path('create/', file_transfer_create, name='file-transfer-create'),
    path('bulk/revoke/', file_transfer_bulk_revoke, name='file-transfer-bulk-revoke'),
    path('bulk/delete/', file_transfer_bulk_delete, name='file-transfer-bulk-delete'),
    path('<uuid:transfer_id>/', file_transfer_detail, name='file-transfer-detail'),
    path('<uuid:transfer_id>/files/add/', file_transfer_add_files, name='file-transfer-add-files'),
    path('<uuid:transfer_id>/complete/', file_transfer_complete, name='file-transfer-complete'),
    path('<uuid:transfer_id>/revoke/', file_transfer_revoke, name='file-transfer-revoke'),
    path('<uuid:transfer_id>/delete/', file_transfer_delete, name='file-transfer-delete'),
    path('files/<uuid:file_id>/delete/', file_transfer_remove_file, name='file-transfer-remove-file'),
    path('recipients/<uuid:recipient_id>/revoke/', file_recipient_revoke, name='file-recipient-revoke'),
    path('recipients/<uuid:recipient_id>/delete/', file_recipient_delete, name='file-recipient-delete'),
    path('recipients/<uuid:recipient_id>/statistics/', file_recipient_usage_statistics,
         name='file-recipient-usage-statistics'),

    # For recipients
    path('recipients/<uuid:recipient_id>/', file_transfer_view, name='file-transfer-view'),
    path('recipients/<uuid:recipient_id>/view/', file_transfer_view_with_password,
         name='file-transfer-view-with-password'),
    path('recipients/<uuid:recipient_id>/files/download/', file_download_all, name='file-download-all'),
    path('recipients/<uuid:recipient_id>/files/<uuid:file_id>/download/', file_download,
         name='file-download'),
    path('recipients/<uuid:recipient_id>/request-password/', file_recipient_request_password,
         name='file-recipient-request-password'),
]
