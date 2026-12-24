# services/urls.py
from django.urls import path
from . import views
from . import destination_sync_views
from . import magicdata_sync_views
from . import ticket_analysis_views
from . import ticket_analysis_bulk_import_views
from . import ticket_analysis_new_views
from . import ticket_analysis_new_management
from . import data_cleansing_management
from . import dw_studio_views
from . import ticket_analysis_new_view_builder
from . import ticket_analysis_sdm_import_views
from . import executive_dashboard_views
from . import activity_dashboard_views
from . import dashboard_export_views
from . import user_logs_views
from . import todo_views
from . import datacenter_mode_views
from .session_security import ajax_session_refresh

urlpatterns = [
    # صفحه اصلی فرم سرویس‌ها
    path('', views.service_form_view, name='service_form'),
    path('service-tree/', views.service_tree_view, name='service_tree'),
    path('confirm/', views.confirm_service_data, name='confirm_service'),
    path('save/', views.save_final_service, name='save_service'),
    path('ajax/get-tree-description/', views.get_tree_description_ajax, name='get_tree_description'),
    path('ajax/save-tree-description/', views.save_tree_description_ajax, name='save_tree_description'),
    path('ajax/get-service-tree-graph/', views.get_service_tree_graph_ajax, name='get_service_tree_graph'),
    # توابع additional_fields حذف شده - ادغام در edit_catalog
    path('manage-users/', views.manage_users_view, name='manage_users'),
    path('ajax/add-user/', views.add_user_ajax, name='add_user'),
    path('ajax/get-user/<int:user_id>/', views.get_user_ajax, name='get_user_ajax'),
    path('ajax/edit-user/', views.edit_user_ajax, name='edit_user_ajax'),
    path('ajax/delete-user/', views.delete_user_ajax, name='delete_user_ajax'),
    path('ajax/assign-user-managers/', views.assign_user_managers_ajax, name='assign_user_managers'),
    # Service Catalog Management - view های جدید
    path('catalog/', views.service_catalog_view, name='service_catalog'),
    path('catalog/save/', views.save_service_catalog, name='save_service_catalog'),
    path('catalog/success/', views.catalog_success_view, name='catalog_success'),
    # AJAX endpoints for Service Management - view های موجود
    path('ajax/get-subservices/', views.get_subservices_ajax, name='get_subservices'),
    path('ajax/get-microservices/', views.get_microservices_ajax, name='get_microservices'),
    path('ajax/preview-next-final-code/', views.preview_next_final_code_ajax, name='preview_next_final_code'),
    path('ajax/preview-move-code-proj/', views.preview_move_code_proj_ajax, name='preview_move_code_proj'),
    path('ajax/add-service/', views.add_service_ajax, name='add_service'),
    path('ajax/add-subservice/', views.add_subservice_ajax, name='add_subservice'),
    path('ajax/add-microservice/', views.add_microservice_ajax, name='add_microservice'),
    path('ajax/tree-level-preview/', views.tree_level_preview_ajax, name='tree_level_preview'),
    path('ajax/tree-level-edit/', views.tree_level_edit_ajax, name='tree_level_edit'),
    path('ajax/tree-level-delete/', views.tree_level_delete_ajax, name='tree_level_delete'),
    
    # AJAX endpoints for Service Catalog - view های جدید
    path('ajax/add-service-mode/', views.add_service_mode_ajax, name='add_service_mode'),
    path('ajax/add-service-type/', views.add_service_type_ajax, name='add_service_type'),
    path('ajax/add-service-priority/', views.add_service_priority_ajax, name='add_service_priority'),
    path('ajax/add-service-availability/', views.add_service_availability_ajax, name='add_service_availability'),
    path('ajax/add-service-zone/', views.add_service_zone_ajax, name='add_service_zone'),
    path('ajax/add-service-status/', views.add_service_status_ajax, name='add_service_status'),
    path('ajax/add-service-infra-model/', views.add_service_infra_model_ajax, name='add_service_infra_model'),
    path('ajax/add-service-support-level/', views.add_service_support_level_ajax, name='add_service_support_level'),
    path('ajax/add-mgn-service-level/', views.add_mgn_service_level_ajax, name='add_mgn_service_level'),
    path('ajax/add-service-target-external/', views.add_service_target_external_ajax, name='add_service_target_external'),
    # Owner pages حذف شده - ادغام در edit_catalog
    # path('owner/', views.service_owner_view, name='service_owner'),
    # path('owner/save/', views.save_service_owner, name='save_service_owner'),
    # path('owner/success/', views.owner_success_view, name='owner_success'),
    
    # AJAX URLs for Service Owner
    path('ajax/add-owner-type/', views.add_owner_type_ajax, name='add_owner_type'),
    path('ajax/add-department/', views.add_department_ajax, name='add_department'),

    # مدیریت دپارتمان‌های سلسله‌مراتبی
    path('manage-departments/', views.manage_departments_view, name='manage_departments'),
    path('ajax/department-tree/', views.ajax_department_tree, name='ajax_department_tree'),
    path('ajax/department-people/', views.ajax_department_people_for_owner, name='ajax_department_people_for_owner'),
    path('ajax/department-node/add/', views.ajax_department_node_add, name='ajax_department_node_add'),
    path('ajax/department-node/edit/', views.ajax_department_node_edit, name='ajax_department_node_edit'),
    path('ajax/department-node/delete/', views.ajax_department_node_delete, name='ajax_department_node_delete'),

    # Project Management URLs
    path('my-projects/', views.my_projects_view, name='my_projects'),
    path('my-projects/export/', views.my_projects_export_excel, name='my_projects_export_excel'),
    path('service/<str:final_code>/', views.service_detail_view, name='service_detail'),
    path('edit/<str:final_code>/', views.edit_project_view, name='edit_project'),
    path('edit/<str:final_code>/basic/', views.edit_basic_info_view, name='edit_basic_info'),
    # URL edit_additional_fields حذف شده - ادغام در edit_catalog
    path('edit/<str:final_code>/catalog/', views.edit_catalog_view, name='edit_catalog'),
    # path('edit/<str:final_code>/owner/', views.edit_owner_view, name='edit_owner'),  # ادغام در edit_catalog
    path('delete/<str:final_code>/', views.delete_project_view, name='delete_project'),

    # Owner edit pages حذف شده - مالکان از طریق edit_catalog مدیریت می‌شوند
    # path('owner/edit/<int:owner_id>/', views.edit_service_owner, name='edit_service_owner'),
    # path('owner/delete/<int:owner_id>/', views.delete_service_owner, name='delete_service_owner'),
    # path('owner/finish/', views.finish_owner_management, name='finish_owner_management'),
    # path('owner/back/', views.back_to_project_management, name='back_to_project_management'),
    
    path('ajax/edit-service/', views.edit_service_ajax, name='edit_service_ajax'),
    path('ajax/edit-subservice/', views.edit_subservice_ajax, name='edit_subservice_ajax'),  
    path('ajax/edit-microservice/', views.edit_microservice_ajax, name='edit_microservice_ajax'),
    path('ajax/delete-service/', views.delete_service_ajax, name='delete_service_ajax'),
    path('ajax/delete-subservice/', views.delete_subservice_ajax, name='delete_subservice_ajax'),
    path('ajax/delete-microservice/', views.delete_microservice_ajax, name='delete_microservice_ajax'),
    
    # AJAX endpoints for Owner Management
    path('ajax/add-owner/', views.add_owner_ajax, name='add_owner_ajax'),
    path('ajax/delete-owner/', views.delete_owner_ajax, name='delete_owner_ajax'),
    path('ajax/edit-owner/', views.edit_owner_ajax, name='edit_owner_ajax'),
    path('ajax/get-owners-list/', views.get_owners_list_ajax, name='get_owners_list_ajax'),
    path('ajax/add-vendor/', views.add_vendor_ajax, name='add_vendor_ajax'),
    path('ajax/delete-vendor/', views.delete_vendor_ajax, name='delete_vendor_ajax'),
    path('ajax/edit-vendor/', views.edit_vendor_ajax, name='edit_vendor_ajax'),
    path('ajax/get-vendors-list/', views.get_vendors_list_ajax, name='get_vendors_list_ajax'),
    path('ajax/add-service-ticket/', views.add_service_ticket_ajax, name='add_service_ticket_ajax'),
    path('ajax/edit-service-ticket/', views.edit_service_ticket_ajax, name='edit_service_ticket_ajax'),
    path('ajax/delete-service-ticket/', views.delete_service_ticket_ajax, name='delete_service_ticket_ajax'),
    path('ajax/get-service-tickets-list/', views.get_service_tickets_list_ajax, name='get_service_tickets_list_ajax'),
    path('ajax/get-service-design/', views.get_service_design_ajax, name='get_service_design_ajax'),
    path('ajax/refresh-service-design-ocr/', views.refresh_service_design_ocr_ajax, name='refresh_service_design_ocr_ajax'),
    path('ajax/save-service-design-layout/', views.save_service_design_layout_ajax, name='save_service_design_layout_ajax'),
    path('ajax/service-map/design-sources/', views.list_service_map_design_sources_ajax, name='list_service_map_design_sources_ajax'),
    path('ajax/service-map/design-graphs/', views.list_service_map_design_graphs_ajax, name='list_service_map_design_graphs_ajax'),
    path('ajax/service-map/import-design/', views.import_service_map_design_ajax, name='import_service_map_design_ajax'),
    path('ajax/get-service-detail-section/', views.get_service_detail_section_ajax, name='get_service_detail_section_ajax'),
    path('ajax/verify-service-resource/', views.verify_service_resource_ajax, name='verify_service_resource_ajax'),
    # Service DataCenter & Mode Info
    path('ajax/service-dc-modes/', datacenter_mode_views.get_service_dc_modes_list_ajax, name='get_service_dc_modes_list_ajax'),
    path('ajax/service-dc-modes/add/', datacenter_mode_views.add_service_dc_mode_ajax, name='add_service_dc_mode_ajax'),
    path('ajax/service-dc-modes/edit/', datacenter_mode_views.edit_service_dc_mode_ajax, name='edit_service_dc_mode_ajax'),
    path('ajax/service-dc-modes/delete/', datacenter_mode_views.delete_service_dc_mode_ajax, name='delete_service_dc_mode_ajax'),
    path('ajax/datacenter-lookup/save/', datacenter_mode_views.save_datacenter_lookup_ajax, name='save_datacenter_lookup_ajax'),
    path('ajax/dc-service-mode-lookup/save/', datacenter_mode_views.save_dc_service_mode_lookup_ajax, name='save_dc_service_mode_lookup_ajax'),
    path('ajax/dc-availability-lookup/save/', datacenter_mode_views.save_availability_lookup_ajax, name='save_availability_lookup_ajax'),
    # Dashboard
    path('dashboard/', views.dashboard, name='dashboard'),
    path('dashboard/export/', dashboard_export_views.export_services_dashboard_excel, name='export_services_dashboard_excel'),
    path('dashboard/<str:service_code>/export/', dashboard_export_views.export_services_dashboard_excel, name='export_services_dashboard_detail_excel'),
    path('dashboard/<str:service_code>/', views.dashboard, name='dashboard_detail'),
    path('ajax/get-service-details/', views.get_service_details_ajax, name='get_service_details_ajax'),
    path('ajax/get-service-hierarchy/', views.get_service_hierarchy_ajax, name='get_service_hierarchy_ajax'),
    path('ajax/get-microservice-details/', views.get_microservice_details_ajax, name='get_microservice_details_ajax'),
    
    # AJAX endpoints for soft delete
    path('ajax/soft-delete-catalog/', views.soft_delete_catalog_ajax, name='soft_delete_catalog'),
    path('ajax/soft-delete-owner/', views.soft_delete_owner_ajax, name='soft_delete_owner'),
    
    # Success page
    path('success/', views.success_page, name='success_page'),
    
    # Search page
    path('search/', views.search_view, name='search'),
    
    # Infrastructure Settings
    path('infrastructure-settings/', views.infrastructure_settings_view, name='infrastructure_settings'),
    path('infrastructure-settings/verify-password/', views.verify_infrastructure_password, name='verify_infrastructure_password'),
    path('infrastructure-settings/clear-all-data/', views.clear_all_data_view, name='clear_all_data'),
    # MagicData Tables
    path('magicdata-tables/', views.magicdata_tables_view, name='magicdata_tables'),
    path(
        'management/ticket-analysis-new-sftp/',
        ticket_analysis_new_management.tan_sftp_management,
        name='tan_sftp_management',
    ),
    path(
        'ajax/management/ticket-analysis-new-sftp/test/',
        ticket_analysis_new_management.ajax_tan_sftp_test,
        name='ajax_tan_sftp_test',
    ),
    path(
        'ajax/management/ticket-analysis-new-sftp/test-dest-db/',
        ticket_analysis_new_management.ajax_tan_dest_db_test,
        name='ajax_tan_dest_db_test',
    ),
    path(
        'ajax/management/ticket-analysis-new-sftp/sync/',
        ticket_analysis_new_management.ajax_tan_sftp_sync,
        name='ajax_tan_sftp_sync',
    ),
    path(
        'ajax/management/ticket-analysis-new-sftp/status/',
        ticket_analysis_new_management.ajax_tan_sftp_status,
        name='ajax_tan_sftp_status',
    ),
    path(
        'ajax/management/ticket-analysis-new-sftp/clear-runs/',
        ticket_analysis_new_management.ajax_tan_sftp_clear_runs,
        name='ajax_tan_sftp_clear_runs',
    ),
    path(
        'ajax/management/ticket-analysis-new-sftp/tables/',
        ticket_analysis_new_management.ajax_tan_sftp_tables,
        name='ajax_tan_sftp_tables',
    ),
    path(
        'ajax/management/ticket-analysis-new-sftp/table-preview/',
        ticket_analysis_new_management.ajax_tan_sftp_table_preview,
        name='ajax_tan_sftp_table_preview',
    ),
    path(
        'ajax/management/ticket-analysis-new-sftp/pipeline/',
        ticket_analysis_new_management.ajax_tan_sftp_pipeline,
        name='ajax_tan_sftp_pipeline',
    ),
    path(
        'ajax/management/ticket-analysis-new-sftp/wf-log-diagnostics/',
        ticket_analysis_new_management.ajax_wf_log_diagnostics,
        name='ajax_wf_log_diagnostics',
    ),
    path(
        'ajax/management/ticket-analysis-new-sftp/wf-log-maintenance/',
        ticket_analysis_new_management.ajax_wf_log_maintenance,
        name='ajax_wf_log_maintenance',
    ),
    path(
        'ajax/management/ticket-analysis-new-sftp/pipeline-tick/',
        ticket_analysis_new_management.ajax_tan_sftp_pipeline_tick,
        name='ajax_tan_sftp_pipeline_tick',
    ),
    path(
        'ajax/management/ticket-analysis-new-sftp/publish-cleansing/',
        ticket_analysis_new_management.ajax_tan_sftp_publish_cleansing,
        name='ajax_tan_sftp_publish_cleansing',
    ),
    path(
        'management/dw-studio/',
        dw_studio_views.dw_studio_home,
        name='dw_studio_home',
    ),
    path(
        'ajax/management/dw-studio/profiles/',
        dw_studio_views.ajax_dw_profiles,
        name='ajax_dw_profiles',
    ),
    path(
        'ajax/management/dw-studio/profile/save/',
        dw_studio_views.ajax_dw_profile_save,
        name='ajax_dw_profile_save',
    ),
    path(
        'ajax/management/dw-studio/profile/test/',
        dw_studio_views.ajax_dw_profile_test,
        name='ajax_dw_profile_test',
    ),
    path(
        'ajax/management/dw-studio/profile/delete/',
        dw_studio_views.ajax_dw_profile_delete,
        name='ajax_dw_profile_delete',
    ),
    path(
        'ajax/management/dw-studio/prefill-sftp-dest/',
        dw_studio_views.ajax_dw_prefill_sftp_dest,
        name='ajax_dw_prefill_sftp_dest',
    ),
    path(
        'ajax/management/dw-studio/source-tables/',
        dw_studio_views.ajax_dw_source_tables,
        name='ajax_dw_source_tables',
    ),
    path(
        'ajax/management/dw-studio/source-columns/',
        dw_studio_views.ajax_dw_source_columns,
        name='ajax_dw_source_columns',
    ),
    path(
        'ajax/management/dw-studio/dest-schemas/',
        dw_studio_views.ajax_dw_dest_schemas,
        name='ajax_dw_dest_schemas',
    ),
    path(
        'ajax/management/dw-studio/dest-tables/',
        dw_studio_views.ajax_dw_dest_tables,
        name='ajax_dw_dest_tables',
    ),
    path(
        'ajax/management/dw-studio/dest-columns/',
        dw_studio_views.ajax_dw_dest_columns,
        name='ajax_dw_dest_columns',
    ),
    path(
        'ajax/management/dw-studio/packages/',
        dw_studio_views.ajax_dw_packages,
        name='ajax_dw_packages',
    ),
    path(
        'ajax/management/dw-studio/package/',
        dw_studio_views.ajax_dw_package_get,
        name='ajax_dw_package_get',
    ),
    path(
        'ajax/management/dw-studio/package/save/',
        dw_studio_views.ajax_dw_package_save,
        name='ajax_dw_package_save',
    ),
    path(
        'ajax/management/dw-studio/preview/',
        dw_studio_views.ajax_dw_preview_transform,
        name='ajax_dw_preview_transform',
    ),
    path(
        'ajax/management/dw-studio/create-tables/',
        dw_studio_views.ajax_dw_create_tables,
        name='ajax_dw_create_tables',
    ),
    path(
        'ajax/management/dw-studio/run/',
        dw_studio_views.ajax_dw_run_package,
        name='ajax_dw_run_package',
    ),
    path(
        'ajax/management/dw-studio/run-status/',
        dw_studio_views.ajax_dw_run_status,
        name='ajax_dw_run_status',
    ),
    path(
        'ajax/management/dw-studio/runs/',
        dw_studio_views.ajax_dw_runs,
        name='ajax_dw_runs',
    ),
    path(
        'ajax/management/dw-studio/schema-profile/',
        dw_studio_views.ajax_dw_schema_profile,
        name='ajax_dw_schema_profile',
    ),
    path(
        'ajax/management/dw-studio/schema-drop-nulls/',
        dw_studio_views.ajax_dw_schema_drop_nulls,
        name='ajax_dw_schema_drop_nulls',
    ),
    path(
        'ajax/management/dw-studio/datasource-option-labels/',
        dw_studio_views.ajax_dw_datasource_option_labels,
        name='ajax_dw_datasource_option_labels',
    ),
    path(
        'management/data-cleansing/',
        data_cleansing_management.data_cleansing_management,
        name='data_cleansing_management',
    ),
    path(
        'ajax/management/data-cleansing/files/',
        data_cleansing_management.ajax_data_cleansing_files,
        name='ajax_data_cleansing_files',
    ),
    path(
        'ajax/management/data-cleansing/upload/',
        data_cleansing_management.ajax_data_cleansing_upload,
        name='ajax_data_cleansing_upload',
    ),
    path(
        'ajax/management/data-cleansing/overview/',
        data_cleansing_management.ajax_data_cleansing_overview,
        name='ajax_data_cleansing_overview',
    ),
    path(
        'ajax/management/data-cleansing/preview/',
        data_cleansing_management.ajax_data_cleansing_preview,
        name='ajax_data_cleansing_preview',
    ),
    path(
        'ajax/management/data-cleansing/null-stats/',
        data_cleansing_management.ajax_data_cleansing_null_stats,
        name='ajax_data_cleansing_null_stats',
    ),
    path(
        'ajax/management/data-cleansing/pattern/',
        data_cleansing_management.ajax_data_cleansing_pattern,
        name='ajax_data_cleansing_pattern',
    ),
    path(
        'ajax/management/data-cleansing/export/',
        data_cleansing_management.ajax_data_cleansing_export,
        name='ajax_data_cleansing_export',
    ),
    path(
        'ajax/management/data-cleansing/query/',
        data_cleansing_management.ajax_data_cleansing_query,
        name='ajax_data_cleansing_query',
    ),
    path(
        'ajax/management/data-cleansing/sql-views/',
        data_cleansing_management.ajax_tan_sql_views_list,
        name='ajax_tan_sql_views_list',
    ),
    path(
        'ajax/management/data-cleansing/sql-view/save/',
        data_cleansing_management.ajax_tan_sql_view_save,
        name='ajax_tan_sql_view_save',
    ),
    path(
        'ajax/management/data-cleansing/sql-view/preview/',
        data_cleansing_management.ajax_tan_sql_view_preview,
        name='ajax_tan_sql_view_preview',
    ),
    path(
        'ajax/management/data-cleansing/sql-view/deploy/',
        data_cleansing_management.ajax_tan_sql_view_deploy,
        name='ajax_tan_sql_view_deploy',
    ),
    path(
        'ajax/management/data-cleansing/relational-status/',
        data_cleansing_management.ajax_data_cleansing_relational_status,
        name='ajax_data_cleansing_relational_status',
    ),
    path(
        'ajax/management/data-cleansing/relational-load/',
        data_cleansing_management.ajax_data_cleansing_relational_load,
        name='ajax_data_cleansing_relational_load',
    ),
    path(
        'ajax/management/data-cleansing/publish-tan-pages/',
        data_cleansing_management.ajax_data_cleansing_publish_tan_pages,
        name='ajax_data_cleansing_publish_tan_pages',
    ),
    path(
        'management/ticket-analysis-new-data-views/',
        ticket_analysis_new_view_builder.tan_view_builder_home,
        name='tan_view_builder_home',
    ),
    path(
        'management/ticket-analysis-new-data-views/<int:view_id>/delete/',
        ticket_analysis_new_view_builder.tan_view_builder_delete,
        name='tan_view_builder_delete',
    ),
    path(
        'ajax/management/ticket-analysis-new-data-views/schema/',
        ticket_analysis_new_view_builder.ajax_tan_view_builder_schema,
        name='ajax_tan_view_builder_schema',
    ),
    path(
        'ajax/management/ticket-analysis-new-data-views/<int:view_id>/',
        ticket_analysis_new_view_builder.ajax_tan_view_builder_detail,
        name='ajax_tan_view_builder_detail',
    ),
    path(
        'ajax/management/ticket-analysis-new-data-views/save/',
        ticket_analysis_new_view_builder.ajax_tan_view_builder_save,
        name='ajax_tan_view_builder_save',
    ),
    path(
        'ajax/management/ticket-analysis-new-data-views/suggest/',
        ticket_analysis_new_view_builder.ajax_tan_view_builder_suggest,
        name='ajax_tan_view_builder_suggest',
    ),
    path(
        'ajax/management/ticket-analysis-new-data-views/filter-options/',
        ticket_analysis_new_view_builder.ajax_tan_view_builder_filter_options,
        name='ajax_tan_view_builder_filter_options',
    ),
    path(
        'ajax/management/ticket-analysis-new-data-views/join-columns/',
        ticket_analysis_new_view_builder.ajax_tan_view_builder_join_columns,
        name='ajax_tan_view_builder_join_columns',
    ),
    path(
        'ajax/management/ticket-analysis-new-data-views/preview/',
        ticket_analysis_new_view_builder.ajax_tan_view_builder_preview,
        name='ajax_tan_view_builder_preview',
    ),
    path(
        'ajax/management/ticket-analysis-new-data-views/export-excel/',
        ticket_analysis_new_view_builder.ajax_tan_view_builder_export_excel,
        name='ajax_tan_view_builder_export_excel',
    ),
    path(
        'ajax/management/ticket-analysis-new-data-views/<int:view_id>/unpublish/',
        ticket_analysis_new_view_builder.ajax_tan_view_builder_unpublish,
        name='ajax_tan_view_builder_unpublish',
    ),
    path('magicdata-tables/<int:table_id>/fields/', views.magicdata_table_fields_view, name='magicdata_table_fields'),
    path('magicdata-tables/<int:table_id>/delete/', views.magicdata_table_delete_view, name='magicdata_table_delete'),
    path('ajax/magicdata-database-aliases/', views.ajax_get_magicdata_database_aliases, name='ajax_get_magicdata_database_aliases'),
    path('ajax/magicdata-tables-list/', views.ajax_get_magicdata_tables_list, name='ajax_get_magicdata_tables_list'),
    path('ajax/magicdata-add-database/', views.ajax_add_magicdata_database_source, name='ajax_add_magicdata_database_source'),
    path('ajax/magicdata-add-table/', views.ajax_add_magicdata_table, name='ajax_add_magicdata_table'),
    path('ajax/magicdata-delete-table/', views.ajax_delete_magicdata_table, name='ajax_delete_magicdata_table'),
    path('ajax/magicdata-delete-database-source/', views.ajax_delete_magicdata_database_source, name='ajax_delete_magicdata_database_source'),
    path('ajax/magicdata-sync-save/', magicdata_sync_views.ajax_save_magicdata_sync_settings, name='ajax_save_magicdata_sync_settings'),
    path('ajax/magicdata-sync-run/', magicdata_sync_views.ajax_run_magicdata_sync, name='ajax_run_magicdata_sync'),
    path('ajax/magicdata-sync-table/', magicdata_sync_views.ajax_run_magicdata_table_sync, name='ajax_run_magicdata_table_sync'),
    # Destination DB sync (CodeProject / delivery fields)
    path('destination-db-sync/', destination_sync_views.destination_db_sync_view, name='destination_db_sync'),
    path('ajax/destination-sync-save/', destination_sync_views.ajax_save_destination_sync_config, name='ajax_save_destination_sync_config'),
    path('ajax/destination-sync-run/', destination_sync_views.ajax_run_destination_sync, name='ajax_run_destination_sync'),
    path('ajax/destination-sync-delete/', destination_sync_views.ajax_delete_destination_sync_config, name='ajax_delete_destination_sync_config'),
    path('ajax/destination-sync-config/<int:config_id>/', destination_sync_views.ajax_get_destination_sync_config, name='ajax_get_destination_sync_config'),
    path('trigger-management/verify-password/', views.verify_trigger_password, name='verify_trigger_password'),
    path('trigger-management/', views.trigger_management_view, name='trigger_management'),
    path('trigger-management/ensure-columns/', views.ensure_columns_view, name='ensure_columns'),
    path('trigger-management/add-config/', views.add_trigger_config_view, name='add_trigger_config'),
    path('trigger-management/create/', views.create_trigger_view, name='create_trigger'),
    path('trigger-management/drop/', views.drop_trigger_view, name='drop_trigger'),
    path('trigger-management/delete-config/', views.delete_trigger_config_view, name='delete_trigger_config'),
    path('trigger-management/test/', views.test_trigger_view, name='test_trigger'),
    path('trigger-management/disable-all/', views.disable_all_triggers_view, name='disable_all_triggers'),
    path('trigger-logs/', views.view_trigger_logs, name='trigger_logs'),
    
    # Bulk Import
    path('bulk-import/verify-password/', views.verify_bulk_import_password, name='verify_bulk_import_password'),
    path('bulk-import/', views.bulk_import_view, name='bulk_import'),
    path('bulk-import/process/', views.process_bulk_import, name='process_bulk_import'),
    
    # Approval Management
    path('ajax/update-approve-status/', views.update_approve_status_ajax, name='update_approve_status'),
    
    # Service Delivery
    path('api/debug-search/', views.debug_search_ajax, name='debug_search_ajax'),
    path('api/debug-hierarchy/', views.debug_hierarchy_ajax, name='debug_hierarchy_ajax'),
    path('service-delivery/', views.service_delivery_view, name='service_delivery'),
    path('ajax/delivery-magicdata-tables-list/', views.ajax_delivery_magicdata_tables_list, name='ajax_delivery_magicdata_tables_list'),
    path('ajax/delivery-magicdata-table-data/', views.ajax_delivery_magicdata_table_data, name='ajax_delivery_magicdata_table_data'),
    path('ajax/get-service-tree/', views.get_service_tree_ajax, name='get_service_tree_ajax'),
    path('ajax/get-service-details-delivery/', views.get_service_details_delivery_ajax, name='get_service_details_delivery_ajax'),
    path('ajax/save-table-relations/', views.save_table_relations_ajax, name='save_table_relations_ajax'),
    path('ajax/delivery-users-list/', views.ajax_delivery_users_list, name='ajax_delivery_users_list'),
    path('ajax/delivery-history/<str:final_code>/', views.get_delivery_history_ajax, name='get_delivery_history_ajax'),
    path('ajax/save-vendor/', views.save_vendor_ajax, name='save_vendor_ajax'),
    
    # Work Group Management
    path('manage-work-groups/', views.manage_work_groups_view, name='manage_work_groups'),
    path('ajax/add-work-group/', views.add_work_group_ajax, name='add_work_group_ajax'),
    path('ajax/edit-work-group/', views.edit_work_group_ajax, name='edit_work_group_ajax'),
    path('ajax/delete-work-group/', views.delete_work_group_ajax, name='delete_work_group_ajax'),
    path('manage-work-groups/<int:group_id>/users/', views.manage_work_group_users_view, name='manage_work_group_users'),
    path('ajax/add-user-to-work-group/', views.add_user_to_work_group_ajax, name='add_user_to_work_group_ajax'),
    path('ajax/remove-user-from-work-group/', views.remove_user_from_work_group_ajax, name='remove_user_from_work_group_ajax'),
    path('manage-work-groups/<int:group_id>/permissions/', views.manage_work_group_permissions_view, name='manage_work_group_permissions'),
    path('ajax/update-page-permission/', views.update_page_permission_ajax, name='update_page_permission_ajax'),
    path('ajax/update-field-permission/', views.update_field_permission_ajax, name='update_field_permission_ajax'),
    path('ajax/get-service-list-config/', views.get_service_list_config_ajax, name='get_service_list_config_ajax'),
    path('ajax/save-service-list-config/', views.save_service_list_config_ajax, name='save_service_list_config_ajax'),
    path('ajax/save-service-access-override/', views.save_service_access_override_ajax, name='save_service_access_override_ajax'),
    path('ajax/delete-service-access-override/', views.delete_service_access_override_ajax, name='delete_service_access_override_ajax'),
    path('ajax/get-all-services-for-list/', views.get_all_services_for_list_ajax, name='get_all_services_for_list_ajax'),

    # User Logs
    path('user-logs/', user_logs_views.user_logs_view, name='user_logs'),
    path('user-logs/export/', user_logs_views.user_logs_export_excel, name='user_logs_export'),
    # Todo List (work-group scoped + projects + timer approval)
    path('todos/', todo_views.todo_list_view, name='todo_list'),
    path('todos/daily-log/', todo_views.todo_daily_log_view, name='todo_daily_log'),
    path('todos/dashboard/', todo_views.todo_dashboard_view, name='todo_dashboard'),
    path('todos/dashboard/export/', todo_views.todo_dashboard_export_excel, name='todo_dashboard_export'),
    path('todos/org/', todo_views.todo_org_manage_view, name='todo_org_manage'),
    path('ajax/todo-org/offices/save/', todo_views.todo_org_office_save_ajax, name='todo_org_office_save'),
    path('ajax/todo-org/offices/<int:office_id>/delete/', todo_views.todo_org_office_delete_ajax, name='todo_org_office_delete'),
    path('ajax/todo-org/sections/save/', todo_views.todo_org_section_save_ajax, name='todo_org_section_save'),
    path('ajax/todo-org/sections/<int:section_id>/delete/', todo_views.todo_org_section_delete_ajax, name='todo_org_section_delete'),
    path('ajax/todo-org/members/save/', todo_views.todo_org_member_save_ajax, name='todo_org_member_save'),
    path('ajax/todo-org/members/<int:member_id>/delete/', todo_views.todo_org_member_delete_ajax, name='todo_org_member_delete'),
    path('ajax/todos/board/', todo_views.todo_board_ajax, name='todo_board_ajax'),
    path('ajax/todos/create/', todo_views.todo_create_ajax, name='todo_create_ajax'),
    path('ajax/todos/<int:todo_id>/update/', todo_views.todo_update_ajax, name='todo_update_ajax'),
    path('ajax/todos/<int:todo_id>/move/', todo_views.todo_move_ajax, name='todo_move_ajax'),
    path('ajax/todos/<int:todo_id>/approve-move/', todo_views.todo_approve_move_ajax, name='todo_approve_move_ajax'),
    path('ajax/todos/<int:todo_id>/reject-move/', todo_views.todo_reject_move_ajax, name='todo_reject_move_ajax'),
    path('ajax/todos/<int:todo_id>/detail/', todo_views.todo_detail_ajax, name='todo_detail_ajax'),
    path('ajax/todos/<int:todo_id>/comments/', todo_views.todo_comments_list_ajax, name='todo_comments_list_ajax'),
    path('ajax/todos/<int:todo_id>/comment/', todo_views.todo_comment_ajax, name='todo_comment_ajax'),
    path('ajax/todos/<int:todo_id>/delete/', todo_views.todo_delete_ajax, name='todo_delete_ajax'),
    path('ajax/todos/<int:todo_id>/work-log/', todo_views.todo_work_log_ajax, name='todo_work_log_ajax'),
    path('ajax/todos/<int:todo_id>/extend/', todo_views.todo_extend_ajax, name='todo_extend_ajax'),
    path('ajax/todo-daily-logs/create/', todo_views.todo_daily_log_create_ajax, name='todo_daily_log_create_ajax'),
    path('ajax/todo-daily-logs/<int:log_id>/delete/', todo_views.todo_daily_log_delete_ajax, name='todo_daily_log_delete_ajax'),
    path('ajax/todo-projects/create/', todo_views.todo_project_create_ajax, name='todo_project_create_ajax'),
    path('ajax/todo-projects/<int:project_id>/update/', todo_views.todo_project_update_ajax, name='todo_project_update_ajax'),
    path('ajax/todo-projects/<int:project_id>/delete/', todo_views.todo_project_delete_ajax, name='todo_project_delete_ajax'),
    path('ajax/todo-types/create/', todo_views.todo_type_create_ajax, name='todo_type_create_ajax'),
   
    # Lookup value management
    path('ajax/add-lookup-value/', views.add_lookup_value_ajax, name='add_lookup_value_ajax'),
    path('ajax/get-lookup-values/', views.get_lookup_values_ajax, name='get_lookup_values_ajax'),
    
    # دانلود / حذف مستندات
    path('download/<str:final_code>/<str:document_title>/', views.download_document, name='download_document'),
    path(
        'download-security/<str:final_code>/<str:document_title>/',
        views.download_security_attachment,
        name='download_security_attachment',
    ),
    path('ajax/delete-catalog-document/', views.delete_catalog_document_ajax, name='delete_catalog_document'),
    
    # Approval Management
    path('ajax/update-approve-status/', views.update_approve_status_ajax, name='update_approve_status'),

    # Ticket Analysis
    path(
        'sdm/open/',
        ticket_analysis_views.sdm_open_ticket_view,
        name='sdm_open_ticket',
    ),
    path(
        'ajax/sdm/open-url/',
        ticket_analysis_views.sdm_open_ticket_url_ajax,
        name='ajax_sdm_open_url',
    ),
    path('ticket-analysis/', ticket_analysis_views.ticket_analysis_view, name='ticket_analysis'),
    path(
        'ticket-analysis-new/',
        ticket_analysis_new_views.ticket_analysis_new_view,
        name='ticket_analysis_new',
    ),
    path(
        'ajax/ticket-analysis-new/tickets/',
        ticket_analysis_new_views.ajax_ticket_analysis_new_tickets,
        name='ajax_ticket_analysis_new_tickets',
    ),
    path(
        'ajax/ticket-analysis-new/tickets',
        ticket_analysis_new_views.ajax_ticket_analysis_new_tickets,
    ),
    path(
        'ajax/ticket-analysis-new/assigned-ids/',
        ticket_analysis_new_views.ajax_tan_all_tickets_assigned_ids,
        name='ajax_tan_all_tickets_assigned_ids',
    ),
    path(
        'ajax/ticket-analysis-new/assigned-ids',
        ticket_analysis_new_views.ajax_tan_all_tickets_assigned_ids,
    ),
    path(
        'ajax/ticket-analysis-new/sftp-full/',
        ticket_analysis_new_views.ajax_tan_sftp_full,
        name='ajax_tan_sftp_full',
    ),
    path(
        'ajax/ticket-analysis-new/ism-users/',
        ticket_analysis_new_views.ajax_tan_ism_users,
        name='ajax_tan_ism_users',
    ),
    path(
        'ajax/ticket-analysis-new/my-pickups/',
        ticket_analysis_new_views.ajax_tan_my_pickups,
        name='ajax_tan_my_pickups',
    ),
    path(
        'ajax/ticket-analysis-new/assigned-tickets/',
        ticket_analysis_new_views.ajax_tan_assigned_tickets,
        name='ajax_tan_assigned_tickets',
    ),
    path(
        'ajax/ticket-analysis-new/sync/',
        ticket_analysis_new_views.ajax_tan_sync_refresh,
        name='ajax_tan_sync_refresh',
    ),
    path(
        'ajax/ticket-analysis-new/sync-status/',
        ticket_analysis_new_views.ajax_tan_sync_status,
        name='ajax_tan_sync_status',
    ),
    path(
        'ajax/ticket-analysis-new/assign-pickup/',
        ticket_analysis_new_views.ajax_tan_assign_pickup,
        name='ajax_tan_assign_pickup',
    ),
    path(
        'ajax/ticket-analysis-new/family-search/',
        ticket_analysis_new_views.ajax_tan_family_search,
        name='ajax_tan_family_search',
    ),
    path(
        'ajax/ticket-analysis-new/workflow/',
        ticket_analysis_new_views.ajax_tan_workflow_detail,
        name='ajax_tan_workflow_detail',
    ),
    path(
        'ajax/ticket-analysis-new/log-interaction/',
        ticket_analysis_new_views.ajax_tan_log_interaction,
        name='ajax_tan_log_interaction',
    ),
    path(
        'ajax/ticket-analysis-new/engagement-attachment/<int:log_id>/',
        ticket_analysis_new_views.ajax_tan_engagement_attachment,
        name='ajax_tan_engagement_attachment',
    ),
    path(
        'ajax/ticket-analysis-new/tag-options/',
        ticket_analysis_new_views.ajax_tan_tag_options,
        name='ajax_tan_tag_options',
    ),
    path(
        'ajax/ticket-analysis-new/tag-submit/',
        ticket_analysis_new_views.ajax_tan_tag_submit,
        name='ajax_tan_tag_submit',
    ),
    path(
        'ajax/ticket-analysis-new/tag-list/',
        ticket_analysis_new_views.ajax_tan_tag_list,
        name='ajax_tan_tag_list',
    ),
    path(
        'ajax/ticket-analysis-new/tag-create/',
        ticket_analysis_new_views.ajax_tan_tag_create,
        name='ajax_tan_tag_create',
    ),
    path(
        'ajax/ticket-analysis-new/tag-update/',
        ticket_analysis_new_views.ajax_tan_tag_update,
        name='ajax_tan_tag_update',
    ),
    path(
        'ajax/ticket-analysis-new/tag-major/save/',
        ticket_analysis_new_views.ajax_tan_tag_major_save,
        name='ajax_tan_tag_major_save',
    ),
    path(
        'ajax/ticket-analysis-new/tag-major/delete/',
        ticket_analysis_new_views.ajax_tan_tag_major_delete,
        name='ajax_tan_tag_major_delete',
    ),
    path(
        'ajax/ticket-analysis-new/tag-minor/save/',
        ticket_analysis_new_views.ajax_tan_tag_minor_save,
        name='ajax_tan_tag_minor_save',
    ),
    path(
        'ajax/ticket-analysis-new/tag-minor/delete/',
        ticket_analysis_new_views.ajax_tan_tag_minor_delete,
        name='ajax_tan_tag_minor_delete',
    ),
    path(
        'ajax/ticket-analysis-new/qa/tagged/',
        ticket_analysis_new_views.ajax_tan_qa_tagged_dashboard,
        name='ajax_tan_qa_tagged_dashboard',
    ),
    path(
        'ajax/ticket-analysis-new/qa/steps/',
        ticket_analysis_new_views.ajax_tan_qa_steps,
        name='ajax_tan_qa_steps',
    ),
    path(
        'ticket-analysis-new/qa/tagged/export/',
        ticket_analysis_new_views.export_tan_qa_tagged_excel,
        name='export_tan_qa_tagged_excel',
    ),
    path(
        'ajax/ticket-analysis-new/ism-action-submit/',
        ticket_analysis_new_views.ajax_tan_ism_action_submit,
        name='ajax_tan_ism_action_submit',
    ),
    path(
        'ajax/ticket-analysis-new/operation-history/',
        ticket_analysis_new_views.ajax_tan_operation_history,
        name='ajax_tan_operation_history',
    ),
    path(
        'ajax/ticket-analysis-new/unassign-pickup/',
        ticket_analysis_new_views.ajax_tan_unassign_pickup,
        name='ajax_tan_unassign_pickup',
    ),
    path(
        'ajax/ticket-analysis-new/complete-to-workflow/',
        ticket_analysis_new_views.ajax_tan_complete_to_workflow,
        name='ajax_tan_complete_to_workflow',
    ),
    path(
        'ajax/ticket-analysis-new/admin/work-audit/',
        ticket_analysis_new_views.ajax_tan_admin_work_audit,
        name='ajax_tan_admin_work_audit',
    ),
    path(
        'ajax/ticket-analysis-new/admin/unassign-queue/',
        ticket_analysis_new_views.ajax_tan_admin_unassign_queue,
        name='ajax_tan_admin_unassign_queue',
    ),
    path(
        'ajax/ticket-analysis-new/admin/unassign-approve/',
        ticket_analysis_new_views.ajax_tan_admin_unassign_approve,
        name='ajax_tan_admin_unassign_approve',
    ),
    path(
        'ajax/ticket-analysis-new/admin/unassign-reject/',
        ticket_analysis_new_views.ajax_tan_admin_unassign_reject,
        name='ajax_tan_admin_unassign_reject',
    ),
    path(
        'ajax/ticket-analysis-new/ticket-insights/',
        ticket_analysis_new_views.ajax_tan_ticket_insights,
        name='ajax_tan_ticket_insights',
    ),
    path(
        'ajax/ticket-analysis-new/rca-submit/',
        ticket_analysis_new_views.ajax_tan_rca_submit,
        name='ajax_tan_rca_submit',
    ),
    path(
        'ajax/ticket-analysis-new/repository/',
        ticket_analysis_new_views.ajax_save_ta_new_repository,
        name='ajax_save_ta_new_repository',
    ),
    path('ajax/ticket-analysis/load/', ticket_analysis_views.ajax_ticket_analysis_load, name='ajax_ticket_analysis_load'),
    path('ajax/ticket-analysis/save/', ticket_analysis_views.ajax_ticket_analysis_save, name='ajax_ticket_analysis_save'),
    path('ajax/ticket-analysis/add-option/', ticket_analysis_views.ajax_ticket_analysis_add_option, name='ajax_ticket_analysis_add_option'),
    path('ajax/ticket-analysis/tag-options/', ticket_analysis_views.ajax_ticket_analysis_tag_options, name='ajax_ticket_analysis_tag_options'),
    path('ajax/ticket-analysis/tag-list/', ticket_analysis_views.ajax_ticket_analysis_tag_list, name='ajax_ticket_analysis_tag_list'),
    path('ajax/ticket-analysis/tag-submit/', ticket_analysis_views.ajax_ticket_analysis_tag_submit, name='ajax_ticket_analysis_tag_submit'),
    path('ajax/ticket-analysis/tag-major/save/', ticket_analysis_views.ajax_ticket_analysis_tag_major_save, name='ajax_ticket_analysis_tag_major_save'),
    path('ajax/ticket-analysis/tag-major/delete/', ticket_analysis_views.ajax_ticket_analysis_tag_major_delete, name='ajax_ticket_analysis_tag_major_delete'),
    path('ajax/ticket-analysis/tag-minor/save/', ticket_analysis_views.ajax_ticket_analysis_tag_minor_save, name='ajax_ticket_analysis_tag_minor_save'),
    path('ajax/ticket-analysis/tag-minor/delete/', ticket_analysis_views.ajax_ticket_analysis_tag_minor_delete, name='ajax_ticket_analysis_tag_minor_delete'),
    path('ajax/ticket-analysis/tag-update/', ticket_analysis_views.ajax_ticket_analysis_tag_update, name='ajax_ticket_analysis_tag_update'),
    path(
        'ajax/ticket-analysis/page-bootstrap/',
        ticket_analysis_views.ajax_ticket_analysis_page_bootstrap,
        name='ajax_ticket_analysis_page_bootstrap',
    ),
    path(
        'ajax/ticket-analysis/dashboard-data/',
        ticket_analysis_views.ajax_ticket_analysis_dashboard_data,
        name='ajax_ticket_analysis_dashboard_data',
    ),
    path(
        'ajax/ticket-analysis/dashboard-drilldown/',
        ticket_analysis_views.ajax_ticket_analysis_dashboard_drilldown,
        name='ajax_ticket_analysis_dashboard_drilldown',
    ),
    path(
        'ajax/ticket-analysis/dashboard/export/',
        dashboard_export_views.export_ticket_analysis_dashboard_excel,
        name='export_ticket_analysis_dashboard_excel',
    ),
    path(
        'ajax/ticket-analysis/activity-list/',
        ticket_analysis_views.ajax_ticket_analysis_activity_list,
        name='ajax_ticket_analysis_activity_list',
    ),
    path(
        'ajax/ticket-analysis/activity-interaction/',
        ticket_analysis_views.ajax_ticket_analysis_activity_interaction,
        name='ajax_ticket_analysis_activity_interaction',
    ),
    path(
        'ajax/ticket-analysis/admin-save-history/',
        ticket_analysis_views.ajax_ticket_analysis_admin_save_history,
        name='ajax_ticket_analysis_admin_save_history',
    ),
    path(
        'ajax/ticket-analysis/admin-engagement-logs/',
        ticket_analysis_views.ajax_ticket_analysis_admin_engagement_logs,
        name='ajax_ticket_analysis_admin_engagement_logs',
    ),
    path(
        'ajax/ticket-analysis/engagement-log-attachment/<int:log_id>/',
        ticket_analysis_views.ajax_ticket_analysis_engagement_log_attachment,
        name='ajax_ticket_analysis_engagement_log_attachment',
    ),
    path(
        'ajax/ticket-analysis/check-ticket-id/',
        ticket_analysis_views.ajax_ticket_analysis_check_ticket_id,
        name='ajax_ticket_analysis_check_ticket_id',
    ),
    path(
        'ajax/ticket-analysis/search-ticket-ids/',
        ticket_analysis_views.ajax_ticket_analysis_search_ticket_ids,
        name='ajax_ticket_analysis_search_ticket_ids',
    ),
    path(
        'ticket-analysis/bulk-import/',
        ticket_analysis_bulk_import_views.ticket_analysis_bulk_import_view,
        name='ticket_analysis_bulk_import',
    ),
    path(
        'ticket-analysis/bulk-import/template/',
        ticket_analysis_bulk_import_views.ticket_analysis_bulk_import_template,
        name='ticket_analysis_bulk_import_template',
    ),
    path(
        'ticket-analysis/bulk-import/process-paths/',
        ticket_analysis_bulk_import_views.ticket_analysis_process_paths_template,
        name='ticket_analysis_process_paths_template',
    ),
    path(
        'ticket-analysis/bulk-import/process/',
        ticket_analysis_bulk_import_views.ticket_analysis_bulk_import_process,
        name='ticket_analysis_bulk_import_process',
    ),
    path(
        'ticket-analysis/sdm-import/',
        ticket_analysis_sdm_import_views.ticket_analysis_sdm_import_view,
        name='ticket_analysis_sdm_import',
    ),
    path(
        'ticket-analysis/sdm-import/preview/',
        ticket_analysis_sdm_import_views.ticket_analysis_sdm_import_preview_ajax,
        name='ticket_analysis_sdm_import_preview_ajax',
    ),
    path(
        'ticket-analysis/sdm-import/save-selection/',
        ticket_analysis_sdm_import_views.ticket_analysis_sdm_import_save_selection,
        name='ticket_analysis_sdm_import_save_selection',
    ),
    path(
        'ticket-analysis/sdm-import/change-selection/',
        ticket_analysis_sdm_import_views.ticket_analysis_sdm_import_change_selection,
        name='ticket_analysis_sdm_import_change_selection',
    ),
    path(
        'ticket-analysis/sdm-import/approve-preview/',
        ticket_analysis_sdm_import_views.ticket_analysis_sdm_import_approve_preview,
        name='ticket_analysis_sdm_import_approve_preview',
    ),
    path(
        'ticket-analysis/sdm-import/approve-import/',
        ticket_analysis_sdm_import_views.ticket_analysis_sdm_import_approve_import,
        name='ticket_analysis_sdm_import_approve_import',
    ),
    path(
        'ticket-analysis/sdm-import/save-settings/',
        ticket_analysis_sdm_import_views.ticket_analysis_sdm_import_save_settings,
        name='ticket_analysis_sdm_import_save_settings',
    ),
    path(
        'ticket-analysis/sdm-import/approve/',
        ticket_analysis_sdm_import_views.ticket_analysis_sdm_import_approve,
        name='ticket_analysis_sdm_import_approve',
    ),
    path(
        'ticket-analysis/sdm-import/revoke/',
        ticket_analysis_sdm_import_views.ticket_analysis_sdm_import_revoke,
        name='ticket_analysis_sdm_import_revoke',
    ),
    path(
        'ticket-analysis/sdm-import/run/',
        ticket_analysis_sdm_import_views.ticket_analysis_sdm_import_run,
        name='ticket_analysis_sdm_import_run',
    ),
    path(
        'ticket-analysis/sdm-import/excel/',
        ticket_analysis_sdm_import_views.ticket_analysis_sdm_import_excel,
        name='ticket_analysis_sdm_import_excel',
    ),
    path(
        'ticket-analysis/sdm-import/refresh-view/',
        ticket_analysis_sdm_import_views.ticket_analysis_sdm_import_refresh_view,
        name='ticket_analysis_sdm_import_refresh_view',
    ),

    # Executive Dashboard (CTIO / ISM)
    path(
        'executive-dashboard/',
        executive_dashboard_views.executive_dashboard_hub,
        name='executive_dashboard_hub',
    ),
    path(
        'executive-dashboard/ctio/',
        executive_dashboard_views.ctio_dashboard_view,
        name='ctio_dashboard',
    ),
    path(
        'executive-dashboard/ism/',
        executive_dashboard_views.ism_dashboard_view,
        name='ism_dashboard',
    ),
    path(
        'ajax/executive-dashboard/ctio/data/',
        executive_dashboard_views.ajax_ctio_dashboard_data,
        name='ajax_ctio_dashboard_data',
    ),
    path(
        'ajax/executive-dashboard/ism/data/',
        executive_dashboard_views.ajax_ism_dashboard_data,
        name='ajax_ism_dashboard_data',  # ISM grid AJAX
    ),
    path(
        'executive-dashboard/service-info/',
        executive_dashboard_views.service_info_dashboard_view,
        name='service_info_dashboard',
    ),
    path(
        'executive-dashboard/service-info/download/',
        executive_dashboard_views.service_info_workbook_download,
        name='service_info_workbook_download',
    ),
    path(
        'executive-dashboard/managerial/',
        activity_dashboard_views.managerial_dashboards_hub,
        name='managerial_dashboards_hub',
    ),
    path(
        'executive-dashboard/activity/ticket-analysis/',
        activity_dashboard_views.ticket_analysis_activity_view,
        name='ticket_analysis_activity',
    ),
    path(
        'ajax/executive-dashboard/activity/ticket-analysis/trend/',
        activity_dashboard_views.ajax_ticket_analysis_activity_trend,
        name='ajax_ticket_analysis_activity_trend',
    ),
    path(
        'executive-dashboard/activity/service-delivery/',
        activity_dashboard_views.service_delivery_activity_view,
        name='service_delivery_activity',
    ),
    path(
        'ajax/executive-dashboard/activity/service-delivery/data/',
        activity_dashboard_views.ajax_service_delivery_activity_data,
        name='ajax_service_delivery_activity_data',
    ),
    path(
        'executive-dashboard/activity/log-work/',
        activity_dashboard_views.log_work_activity_view,
        name='log_work_activity',
    ),
    path(
        'user-activity-dashboard/',
        activity_dashboard_views.ticket_analysis_activity_view,
        name='user_activity_dashboard',
    ),
    path(
        'ajax/user-activity-dashboard/trend/',
        activity_dashboard_views.ajax_ticket_analysis_activity_trend,
        name='ajax_user_activity_trend',
    ),
    path(
        'executive-dashboard/activity/ticket-analysis/export/',
        dashboard_export_views.export_ticket_analysis_activity_excel,
        name='export_ticket_analysis_activity_excel',
    ),
    path(
        'executive-dashboard/activity/service-delivery/export/',
        dashboard_export_views.export_service_delivery_activity_excel,
        name='export_service_delivery_activity_excel',
    ),
    path(
        'executive-dashboard/activity/log-work/export/',
        dashboard_export_views.export_log_work_activity_excel,
        name='export_log_work_activity_excel',
    ),
    path(
        'executive-dashboard/ctio/export/',
        dashboard_export_views.export_ctio_dashboard_excel,
        name='export_ctio_dashboard_excel',
    ),
    path(
        'executive-dashboard/ism/export/',
        dashboard_export_views.export_ism_dashboard_excel,
        name='export_ism_dashboard_excel',
    ),
    # Register both slash forms so IIS/ARR trailing-slash rewrites cannot
    # bounce 301↔308 with Django APPEND_SLASH (ERR_TOO_MANY_REDIRECTS).
    path('ajax/session-refresh/', ajax_session_refresh, name='ajax_session_refresh'),
    path('ajax/session-refresh', ajax_session_refresh),
]
