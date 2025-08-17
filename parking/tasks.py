"""
Background tasks for parking management system
Handles periodic updates and monitoring
"""

from django.utils import timezone
from datetime import timedelta
from .models import ParkingRecord, LongTermParking, EntryExitDiscrepancy
from .reports import detect_and_update_long_term_parking
import logging

logger = logging.getLogger(__name__)


def monitor_long_term_parking():
    """
    Monitor and update long-term parking records
    Should be called periodically (e.g., every hour)
    """
    try:
        updated_count = detect_and_update_long_term_parking()
        logger.info(f'Long-term parking monitoring updated {updated_count} records')
        return updated_count
    except Exception as e:
        logger.error(f'Error in long-term parking monitoring: {str(e)}')
        return 0


def generate_daily_discrepancy_alerts():
    """
    Generate alerts for entry/exit discrepancies
    Should be called daily
    """
    try:
        # Find vehicles with entry but no exit from yesterday
        yesterday = timezone.now() - timedelta(days=1)
        start_of_yesterday = yesterday.replace(hour=0, minute=0, second=0, microsecond=0)
        end_of_yesterday = start_of_yesterday + timedelta(days=1)
        
        entry_only_records = ParkingRecord.objects.filter(
            entry_time__range=(start_of_yesterday, end_of_yesterday),
            status='parked'
        ).select_related('vehicle')
        
        new_discrepancies = []
        for record in entry_only_records:
            # Check if discrepancy already exists
            if not EntryExitDiscrepancy.objects.filter(
                parking_record=record,
                discrepancy_type='entry_only'
            ).exists():
                discrepancy = EntryExitDiscrepancy(
                    vehicle=record.vehicle,
                    parking_record=record,
                    discrepancy_type='entry_only',
                    parking_name=record.parking_name
                )
                new_discrepancies.append(discrepancy)
        
        # Bulk create new discrepancies
        if new_discrepancies:
            EntryExitDiscrepancy.objects.bulk_create(new_discrepancies)
            logger.info(f'Generated {len(new_discrepancies)} new discrepancy alerts')
        
        return len(new_discrepancies)
        
    except Exception as e:
        logger.error(f'Error generating discrepancy alerts: {str(e)}')
        return 0


def cleanup_old_alerts():
    """
    Clean up old resolved discrepancies and alerts
    Should be called weekly
    """
    try:
        # Remove resolved discrepancies older than 30 days
        cutoff_date = timezone.now() - timedelta(days=30)
        
        old_discrepancies = EntryExitDiscrepancy.objects.filter(
            resolved=True,
            detected_date__lt=cutoff_date
        )
        
        count = old_discrepancies.count()
        old_discrepancies.delete()
        
        logger.info(f'Cleaned up {count} old resolved discrepancies')
        return count
        
    except Exception as e:
        logger.error(f'Error cleaning up old alerts: {str(e)}')
        return 0


def calculate_daily_revenue_summary(parking_name=None):
    """
    Calculate daily revenue summary for reporting
    """
    try:
        today = timezone.now().date()
        start_of_day = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
        end_of_day = start_of_day + timedelta(days=1)
        
        query = ParkingRecord.objects.filter(
            exit_time__range=(start_of_day, end_of_day),
            status='exited'
        )
        
        if parking_name:
            query = query.filter(parking_name=parking_name)
        
        records = query.select_related('vehicle')
        
        # Calculate totals
        total_vehicles = records.count()
        total_revenue = sum(float(record.parking_fee) for record in records)
        
        # Group by vehicle type
        vehicle_breakdown = {}
        for record in records:
            v_type = record.vehicle.vehicle_type
            if v_type not in vehicle_breakdown:
                vehicle_breakdown[v_type] = {'count': 0, 'revenue': 0}
            vehicle_breakdown[v_type]['count'] += 1
            vehicle_breakdown[v_type]['revenue'] += float(record.parking_fee)
        
        # Group by payment type
        payment_breakdown = {
            'regular': {'count': 0, 'revenue': 0},
            'monthly_pass': {'count': 0, 'revenue': 0}
        }
        
        for record in records:
            if record.vehicle.is_monthly_pass_holder:
                payment_breakdown['monthly_pass']['count'] += 1
                payment_breakdown['monthly_pass']['revenue'] += float(record.parking_fee)
            else:
                payment_breakdown['regular']['count'] += 1
                payment_breakdown['regular']['revenue'] += float(record.parking_fee)
        
        summary = {
            'date': today,
            'parking_name': parking_name,
            'total_vehicles': total_vehicles,
            'total_revenue': total_revenue,
            'vehicle_breakdown': vehicle_breakdown,
            'payment_breakdown': payment_breakdown
        }
        
        logger.info(f'Daily revenue summary calculated: {total_vehicles} vehicles, ${total_revenue:.2f} revenue')
        return summary
        
    except Exception as e:
        logger.error(f'Error calculating daily revenue summary: {str(e)}')
        return None


def send_long_term_parking_notifications(parking_name=None):
    """
    Send notifications for vehicles parked for extended periods
    """
    try:
        # Get vehicles parked for more than 1 day without alerts sent today
        cutoff_time = timezone.now() - timedelta(days=1)
        today_start = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
        
        query = ParkingRecord.objects.filter(
            entry_time__lt=cutoff_time,
            status='parked'
        )
        
        if parking_name:
            query = query.filter(parking_name=parking_name)
        
        long_term_records = query.select_related('vehicle')
        
        notifications_sent = 0
        for record in long_term_records:
            # Get or create long-term parking record
            long_term, created = LongTermParking.objects.get_or_create(
                parking_record=record,
                defaults={
                    'days_parked': (timezone.now() - record.entry_time).days,
                    'additional_charges': 0
                }
            )
            
            # Check if alert was already sent today
            if (long_term.alert_date and 
                long_term.alert_date.date() == timezone.now().date()):
                continue
            
            # Update alert status
            long_term.alert_generated = True
            long_term.alert_date = timezone.now()
            long_term.days_parked = (timezone.now() - record.entry_time).days
            long_term.additional_charges = long_term.calculate_additional_charges()
            long_term.save()
            
            # Here you would integrate with your notification system
            # For now, we'll just log the notification
            logger.info(
                f'Long-term parking notification: {record.vehicle.license_plate} '
                f'parked for {long_term.days_parked} days, '
                f'additional charges: ${long_term.additional_charges:.2f}'
            )
            
            notifications_sent += 1
        
        logger.info(f'Sent {notifications_sent} long-term parking notifications')
        return notifications_sent
        
    except Exception as e:
        logger.error(f'Error sending long-term parking notifications: {str(e)}')
        return 0


# Scheduler functions that can be called by cron jobs or task queues
def hourly_tasks():
    """Tasks to run every hour"""
    monitor_long_term_parking()


def daily_tasks():
    """Tasks to run daily"""
    generate_daily_discrepancy_alerts()
    send_long_term_parking_notifications()


def weekly_tasks():
    """Tasks to run weekly"""
    cleanup_old_alerts()

