"""
Management command to update long-term parking records and charges
This should be run periodically (e.g., daily via cron job)
"""

from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
from parking.models import ParkingRecord, LongTermParking
from parking.reports import detect_and_update_long_term_parking


class Command(BaseCommand):
    help = 'Update long-term parking records and apply charges'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Show what would be updated without making changes',
        )
        parser.add_argument(
            '--parking-name',
            type=str,
            help='Update only specific parking location',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        parking_name = options.get('parking_name')
        
        self.stdout.write('Starting long-term parking update...')
        
        # Find vehicles parked for more than 1 day
        cutoff_time = timezone.now() - timedelta(days=1)
        
        query = ParkingRecord.objects.filter(
            entry_time__lt=cutoff_time,
            status='parked'
        )
        
        if parking_name:
            query = query.filter(parking_name=parking_name)
        
        old_parked_records = query.select_related('vehicle')
        
        self.stdout.write(f'Found {old_parked_records.count()} vehicles parked for more than 1 day')
        
        updated_count = 0
        new_alerts = 0
        total_charges_applied = 0
        
        for record in old_parked_records:
            days_parked = (timezone.now() - record.entry_time).days
            
            # Get or create long-term parking record
            long_term, created = LongTermParking.objects.get_or_create(
                parking_record=record,
                defaults={
                    'days_parked': days_parked,
                    'additional_charges': 0
                }
            )
            
            old_days = long_term.days_parked
            old_charges = float(long_term.additional_charges)
            
            # Update days and calculate new charges
            long_term.days_parked = days_parked
            new_charges = long_term.calculate_additional_charges()
            charge_difference = new_charges - old_charges
            
            # Generate alert if not already done
            alert_generated = False
            if not long_term.alert_generated:
                long_term.alert_generated = True
                long_term.alert_date = timezone.now()
                alert_generated = True
                new_alerts += 1
            
            if not dry_run:
                # Update long-term record
                long_term.additional_charges = new_charges
                long_term.save()
                
                # Apply additional charges to parking record
                if charge_difference > 0:
                    record.parking_fee += charge_difference
                    record.save()
                    total_charges_applied += charge_difference
            
            updated_count += 1
            
            # Log details
            self.stdout.write(
                f'  {record.vehicle.license_plate} ({record.token_number}): '
                f'{old_days} -> {days_parked} days, '
                f'${old_charges:.2f} -> ${new_charges:.2f} charges'
                f'{" [NEW ALERT]" if alert_generated else ""}'
            )
        
        # Summary
        self.stdout.write(
            self.style.SUCCESS(
                f'\nUpdate completed:\n'
                f'  - Records updated: {updated_count}\n'
                f'  - New alerts generated: {new_alerts}\n'
                f'  - Total additional charges applied: ${total_charges_applied:.2f}\n'
                f'  - Dry run: {"Yes" if dry_run else "No"}'
            )
        )
        
        if dry_run:
            self.stdout.write(
                self.style.WARNING('This was a dry run. No changes were made.')
            )
        
        # Also run the general detection function
        if not dry_run:
            general_updated = detect_and_update_long_term_parking()
            self.stdout.write(f'General detection updated {general_updated} additional records')

