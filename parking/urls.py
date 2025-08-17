from django.urls import path
from . import views

app_name = 'parking'

urlpatterns = [
    path('', views.home, name='home'),
    path('entry/', views.entry_page, name='entry'),
    path('exit/', views.exit_page, name='exit'),
    path('dashboard/', views.dashboard, name='dashboard'),
  

    path('api/vehicle-entry/', views.vehicle_entry, name='vehicle_entry'),
    path('api/vehicle-exit/', views.vehicle_exit, name='vehicle_exit'),
    path('api/scan-qr-exit/', views.scan_qr_exit, name='scan_qr_exit'),
    path('api/clear-data/', views.clear_data, name='clear_data'),
    path('api/live-table-data/', views.live_table_data, name='live_table_data'),
    path('pricing/', views.pricing_settings, name='pricing_settings'),
    path('api/update-pricing/', views.update_pricing_api, name='update_pricing'),
    path('analytics/', views.analytics_dashboard, name='analytics'),
    path('api/revenue-analytics/', views.revenue_analytics, name='revenue_analytics'),
    path('api/current-pricing/', views.current_pricing_api, name='current_pricing_api'),
    path('profile/', views.profile_view, name='profile_view'),
    path('profile/edit/', views.edit_profile, name='edit_profile'),
    
    # New reporting URLs
    path('reports/', views.reports_dashboard, name='reports_dashboard'),
    path('reports/entry-exit-discrepancy/', views.entry_exit_discrepancy_report, name='entry_exit_discrepancy_report'),
    path('reports/category-wise-vehicle/', views.category_wise_vehicle_report, name='category_wise_vehicle_report'),
    path('reports/exit-receipts/', views.exit_receipts_report, name='exit_receipts_report'),
    path('reports/old-parked-receipts/', views.old_parked_receipts_report, name='old_parked_receipts_report'),
    path('api/long-term-alerts/', views.long_term_parking_alerts, name='long_term_parking_alerts'),
    path('api/update-long-term-charges/', views.update_long_term_charges, name='update_long_term_charges'),
    
    # Vehicle tracking and monitoring URLs
    path('tracking/', views.vehicle_tracking_dashboard, name='vehicle_tracking_dashboard'),
    path('api/long-term-popup/', views.long_term_parking_popup, name='long_term_parking_popup'),
    path('api/apply-long-term-charges/', views.apply_long_term_charges, name='apply_long_term_charges'),
    path('api/resolve-discrepancy/', views.resolve_discrepancy, name='resolve_discrepancy'),
    path('api/parking-statistics/', views.get_parking_statistics, name='get_parking_statistics'),
    
    # Monthly Cards Management URLs
    path('monthly-cards/', views.monthly_cards_dashboard, name='monthly_cards_dashboard'),
    path('api/issue-monthly-card/', views.issue_monthly_card, name='issue_monthly_card'),
    path('api/renew-monthly-card/', views.renew_monthly_card, name='renew_monthly_card'),
    path('api/suspend-monthly-card/', views.suspend_monthly_card, name='suspend_monthly_card'),
    path('api/monthly-cards-list/', views.monthly_cards_list, name='monthly_cards_list'),
    path('reports/monthly-cards-financial/', views.monthly_cards_financial_report, name='monthly_cards_financial_report'),
    path('api/expiring-cards-notification/', views.expiring_cards_notification, name='expiring_cards_notification'),
    path("download-backup/", views.download_backup, name="download_backup"),
    path("upload-backup/", views.upload_backup, name="upload_backup"),
    

]