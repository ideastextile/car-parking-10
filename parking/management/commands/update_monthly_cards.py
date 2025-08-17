"""
Management command to update monthly card statuses and send renewal notifications
This should be run daily via cron job
"""

from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
from parking.models import MonthlyCard
import logging

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Update monthly card statuses and send renewal notifications'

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
        parser.add_argument(
            '--notification-days',
            type=int,
            default=7,
            help='Days before expiry to send notifications (default: 7)',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        parking_name = options.get('parking_name')
        notification_days = options['notification_days']
        
        self.stdout.write('Starting monthly cards update...')
        
        # Base query
        query = MonthlyCard.objects.select_related('vehicle')
        if parking_name:
            query = query.filter(parking_name=parking_name)
        
        # Find expired cards that are still marked as active
        now = timezone.now()
        expired_cards = query.filter(
            status='active',
            expiry_date__lt=now
        )
        
        self.stdout.write(f'Found {expired_cards.count()} expired cards to update')
        
        expired_count = 0
        for card in expired_cards:
            self.stdout.write(
                f'  Expiring card {card.card_number} for vehicle {card.vehicle.license_plate} '
                f'(expired {(now - card.expiry_date).days} days ago)'
            )
            
            if not dry_run:
                # Update card status
                card.status = 'expired'
                card.save()
                
                # Update vehicle status
                card.vehicle.is_monthly_pass_holder = False
                card.vehicle.save()
            
            expired_count += 1
        
        # Find cards expiring soon for notifications
        notification_cutoff = now + timedelta(days=notification_days)
        expiring_soon = query.filter(
            status='active',
            expiry_date__lte=notification_cutoff,
            expiry_date__gt=now
        )
        
        self.stdout.write(f'Found {expiring_soon.count()} cards expiring within {notification_days} days')
        
        notification_count = 0
        for card in expiring_soon:
            days_until_expiry = (card.expiry_date - now).days
            self.stdout.write(
                f'  Card {card.card_number} for vehicle {card.vehicle.license_plate} '
                f'expires in {days_until_expiry} days'
            )
            
            # Here you would integrate with your notification system
            # For now, we'll just log the notification
            if not dry_run:
                logger.info(
                    f'Renewal notification: Card {card.card_number} for vehicle '
                    f'{card.vehicle.license_plate} expires in {days_until_expiry} days'
                )
            
            notification_count += 1
        
        # Calculate revenue statistics
        current_month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        monthly_cards = query.filter(issue_date__gte=current_month_start)
        monthly_revenue = sum(float(card.amount_paid) for card in monthly_cards)
        
        # Summary
        self.stdout.write(
            self.style.SUCCESS(
                f'\nUpdate completed:\n'
                f'  - Cards expired: {expired_count}\n'
                f'  - Renewal notifications: {notification_count}\n'
                f'  - Current month revenue: ${monthly_revenue:.2f}\n'
                f'  - Current month cards issued: {monthly_cards.count()}\n'
                f'  - Dry run: {"Yes" if dry_run else "No"}'
            )
        )
        
        if dry_run:
            self.stdout.write(
                self.style.WARNING('This was a dry run. No changes were made.')
            )
        
        # Additional statistics
        active_cards = query.filter(status='active').count()
        total_cards = query.count()
        
        self.stdout.write(
            f'\nCurrent statistics:\n'
            f'  - Active cards: {active_cards}\n'
            f'  - Total cards: {total_cards}\n'
            f'  - Expired cards: {query.filter(status="expired").count()}\n'
            f'  - Suspended cards: {query.filter(status="suspended").count()}'
        )

