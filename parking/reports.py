"""
Reporting module for parking management system
Handles all report generation functionality
"""

from django.db.models import Count, Sum, Q
from django.utils import timezone
from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string
from datetime import datetime, timedelta
import csv
import json
from io import StringIO

from .models import (
    ParkingRecord, Vehicle, EntryExitDiscrepancy, 
    MonthlyCard, LongTermParking, VehicleReceipt, ReportGeneration
)


class ReportGenerator:
    """Main class for generating various parking reports"""
    
    def __init__(self, user, parking_name):
        self.user = user
        self.parking_name = parking_name
    
    def get_date_range_filter(self, period, start_date=None, end_date=None):
        """Get date range filter based on period"""
        now = timezone.now()
        
        if period == 'daily':
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            end = start + timedelta(days=1)
        elif period == 'weekly':
            start = now - timedelta(days=now.weekday())
            start = start.replace(hour=0, minute=0, second=0, microsecond=0)
            end = start + timedelta(days=7)
        elif period == 'monthly':
            start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            if now.month == 12:
                end = start.replace(year=now.year + 1, month=1)
            else:
                end = start.replace(month=now.month + 1)
        elif period == 'custom' and start_date and end_date:
            start = start_date
            end = end_date
        else:
            # Default to today
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            end = start + timedelta(days=1)
        
        return start, end
    
    def generate_entry_exit_discrepancy_report(self, period='daily', start_date=None, end_date=None):
        """Generate Entry & Exit Discrepancy Report"""
        start, end = self.get_date_range_filter(period, start_date, end_date)
        
        # Find vehicles with entry but no exit
        entry_only_records = ParkingRecord.objects.filter(
            parking_name=self.parking_name,
            entry_time__range=(start, end),
            status='parked'
        ).select_related('vehicle')
        
        # Find existing discrepancies in the period
        existing_discrepancies = EntryExitDiscrepancy.objects.filter(
            parking_name=self.parking_name,
            detected_date__range=(start, end)
        ).select_related('vehicle', 'parking_record')
        
        # Create new discrepancy records for entry-only vehicles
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
                    parking_name=self.parking_name
                )
                new_discrepancies.append(discrepancy)
        
        # Bulk create new discrepancies
        if new_discrepancies:
            EntryExitDiscrepancy.objects.bulk_create(new_discrepancies)
        
        # Prepare report data
        report_data = {
            'period': period,
            'start_date': start,
            'end_date': end,
            'total_discrepancies': existing_discrepancies.count() + len(new_discrepancies),
            'entry_only_count': entry_only_records.count(),
            'discrepancies': list(existing_discrepancies) + new_discrepancies,
            'summary': {
                'resolved': existing_discrepancies.filter(resolved=True).count(),
                'unresolved': existing_discrepancies.filter(resolved=False).count() + len(new_discrepancies)
            }
        }
        
        return report_data
    
    def generate_category_wise_vehicle_report(self, period='daily', start_date=None, end_date=None):
        """Generate Category-wise Vehicle Reports (Number of Vehicles and Amount)"""
        start, end = self.get_date_range_filter(period, start_date, end_date)
        
        # Get records in the specified period (only exited vehicles for accurate revenue)
        records = ParkingRecord.objects.filter(
            parking_name=self.parking_name,
            entry_time__range=(start, end),
            status='exited'  # Only count exited vehicles for revenue calculation
        ).select_related('vehicle')
        
        # Group by vehicle type
        category_data = {}
        vehicle_types = ['car', 'motorcycle', 'others']
        
        for vehicle_type in vehicle_types:
            type_records = records.filter(vehicle__vehicle_type=vehicle_type)
            
            # Calculate statistics
            total_vehicles = type_records.count()
            
            # Only calculate revenue from regular (non-monthly pass) vehicles
            regular_records = type_records.filter(vehicle__is_monthly_pass_holder=False)
            regular_revenue = regular_records.aggregate(total=Sum('parking_fee'))['total'] or 0
            
            # Monthly pass vs regular breakdown
            monthly_pass_count = type_records.filter(
                vehicle__is_monthly_pass_holder=True
            ).count()
            regular_count = regular_records.count()
            
            # Total amount includes only regular revenue (monthly pass is free)
            total_amount = regular_revenue
            
            category_data[vehicle_type] = {
                'total_vehicles': total_vehicles,
                'total_amount': float(total_amount),
                'monthly_pass_count': monthly_pass_count,
                'regular_count': regular_count,
                'regular_revenue': float(regular_revenue),
                'average_fee': float(regular_revenue / regular_count) if regular_count > 0 else 0
            }
        
        # Calculate totals
        totals = {
            'total_vehicles': sum(data['total_vehicles'] for data in category_data.values()),
            'total_amount': sum(data['total_amount'] for data in category_data.values()),
            'total_monthly_pass': sum(data['monthly_pass_count'] for data in category_data.values()),
            'total_regular': sum(data['regular_count'] for data in category_data.values())
        }
        
        report_data = {
            'period': period,
            'start_date': start,
            'end_date': end,
            'categories': category_data,
            'totals': totals
        }
        
        return report_data
    
    def generate_exit_receipts_report(self, period='daily', start_date=None, end_date=None):
        """Generate Exit Vehicles Receipts report (Number of Vehicles and Amount)"""
        start, end = self.get_date_range_filter(period, start_date, end_date)
        
        # Get exited vehicles in the period
        exited_records = ParkingRecord.objects.filter(
            parking_name=self.parking_name,
            exit_time__range=(start, end),
            status='exited'
        ).select_related('vehicle')
        
        # Get or create receipts for exited vehicles
        receipts = []
        for record in exited_records:
            receipt, created = VehicleReceipt.objects.get_or_create(
                parking_record=record,
                defaults={
                    'amount': record.parking_fee,
                    'payment_method': 'monthly_pass' if record.vehicle.is_monthly_pass_holder else 'cash'
                }
            )
            receipts.append(receipt)
        
        # Calculate statistics
        total_receipts = len(receipts)
        total_amount = sum(receipt.amount for receipt in receipts)
        
        # Group by payment method
        payment_methods = {}
        for receipt in receipts:
            method = receipt.payment_method
            if method not in payment_methods:
                payment_methods[method] = {'count': 0, 'amount': 0}
            payment_methods[method]['count'] += 1
            payment_methods[method]['amount'] += float(receipt.amount)
        
        # Group by vehicle type
        vehicle_types = {}
        for receipt in receipts:
            v_type = receipt.parking_record.vehicle.vehicle_type
            if v_type not in vehicle_types:
                vehicle_types[v_type] = {'count': 0, 'amount': 0}
            vehicle_types[v_type]['count'] += 1
            vehicle_types[v_type]['amount'] += float(receipt.amount)
        
        report_data = {
            'period': period,
            'start_date': start,
            'end_date': end,
            'total_receipts': total_receipts,
            'total_amount': float(total_amount),
            'receipts': receipts,
            'payment_methods': payment_methods,
            'vehicle_types': vehicle_types,
            'average_amount': float(total_amount / total_receipts) if total_receipts > 0 else 0
        }
        
        return report_data
    
    def generate_old_parked_receipts_report(self, period='daily', start_date=None, end_date=None):
        """Generate Old Parked Receipts reports (Number of Vehicle and Amount) Daily reports"""
        start, end = self.get_date_range_filter(period, start_date, end_date)
        
        # Find vehicles parked for more than 1 day
        cutoff_time = timezone.now() - timedelta(days=1)
        
        old_parked_records = ParkingRecord.objects.filter(
            parking_name=self.parking_name,
            entry_time__lt=cutoff_time,
            status='parked'
        ).select_related('vehicle')
        
        # Create or update long-term parking records
        long_term_records = []
        for record in old_parked_records:
            # Calculate days parked
            days_parked = (timezone.now() - record.entry_time).days
            
            long_term, created = LongTermParking.objects.get_or_create(
                parking_record=record,
                defaults={
                    'days_parked': days_parked,
                    'additional_charges': 0
                }
            )
            
            # Update days and calculate charges
            long_term.days_parked = days_parked
            long_term.additional_charges = long_term.calculate_additional_charges()
            
            # Generate alert if not already done
            if not long_term.alert_generated:
                long_term.alert_generated = True
                long_term.alert_date = timezone.now()
            
            long_term.save()
            long_term_records.append(long_term)
        
        # Filter records for the report period
        period_records = [
            lt for lt in long_term_records 
            if lt.alert_date and start <= lt.alert_date <= end
        ]
        
        # Calculate statistics
        total_vehicles = len(period_records)
        total_additional_charges = sum(
            float(lt.additional_charges) for lt in period_records
        )
        
        # Group by days parked
        days_breakdown = {}
        for lt in period_records:
            days = lt.days_parked
            if days not in days_breakdown:
                days_breakdown[days] = {'count': 0, 'charges': 0}
            days_breakdown[days]['count'] += 1
            days_breakdown[days]['charges'] += float(lt.additional_charges)
        
        # Group by payment status
        payment_status_breakdown = {}
        for lt in period_records:
            status = lt.payment_status
            if status not in payment_status_breakdown:
                payment_status_breakdown[status] = {'count': 0, 'charges': 0}
            payment_status_breakdown[status]['count'] += 1
            payment_status_breakdown[status]['charges'] += float(lt.additional_charges)
        
        report_data = {
            'period': period,
            'start_date': start,
            'end_date': end,
            'total_vehicles': total_vehicles,
            'total_additional_charges': total_additional_charges,
            'long_term_records': period_records,
            'days_breakdown': days_breakdown,
            'payment_status_breakdown': payment_status_breakdown,
            'average_additional_charge': total_additional_charges / total_vehicles if total_vehicles > 0 else 0
        }
        
        return report_data
    
    def export_report_to_csv(self, report_data, report_type):
        """Export report data to CSV format"""
        output = StringIO()
        writer = csv.writer(output)
        
        if report_type == 'entry_exit_discrepancy':
            writer.writerow(['License Plate', 'Token Number', 'Entry Time', 'Discrepancy Type', 'Status'])
            for discrepancy in report_data['discrepancies']:
                writer.writerow([
                    discrepancy.vehicle.license_plate,
                    discrepancy.parking_record.token_number if discrepancy.parking_record else 'N/A',
                    discrepancy.parking_record.entry_time if discrepancy.parking_record else 'N/A',
                    discrepancy.get_discrepancy_type_display(),
                    'Resolved' if discrepancy.resolved else 'Unresolved'
                ])
        
        elif report_type == 'category_wise_vehicle':
            writer.writerow(['Vehicle Type', 'Total Vehicles', 'Monthly Pass', 'Regular', 'Total Amount', 'Regular Revenue'])
            for vehicle_type, data in report_data['categories'].items():
                writer.writerow([
                    vehicle_type.title(),
                    data['total_vehicles'],
                    data['monthly_pass_count'],
                    data['regular_count'],
                    data['total_amount'],
                    data['regular_revenue']
                ])
        
        elif report_type == 'exit_receipts':
            writer.writerow(['Receipt Number', 'License Plate', 'Exit Time', 'Amount', 'Payment Method'])
            for receipt in report_data['receipts']:
                writer.writerow([
                    receipt.receipt_number,
                    receipt.parking_record.vehicle.license_plate,
                    receipt.parking_record.exit_time,
                    receipt.amount,
                    receipt.get_payment_method_display()
                ])
        
        elif report_type == 'old_parked_receipts':
            writer.writerow(['License Plate', 'Entry Time', 'Days Parked', 'Additional Charges', 'Payment Status'])
            for lt_record in report_data['long_term_records']:
                writer.writerow([
                    lt_record.parking_record.vehicle.license_plate,
                    lt_record.parking_record.entry_time,
                    lt_record.days_parked,
                    lt_record.additional_charges,
                    lt_record.get_payment_status_display()
                ])
        
        elif report_type == 'monthly_cards_financial':
            writer.writerow(['Card Number', 'License Plate', 'Vehicle Type', 'Issue Date', 'Expiry Date', 'Amount Paid', 'Status', 'Renewals'])
            for card in report_data['cards_issued']:
                writer.writerow([
                    card['card_number'],
                    card['license_plate'],
                    card['vehicle_type'],
                    card['issue_date'],
                    card['expiry_date'],
                    card['amount_paid'],
                    card['status'],
                    card['renewal_count']
                ])
        
        return output.getvalue()
    
    def save_report_record(self, report_type, start_date, end_date, file_path=''):
        """Save report generation record"""
        report_record = ReportGeneration.objects.create(
            report_type=report_type,
            generated_by=self.user,
            date_range_start=start_date,
            date_range_end=end_date,
            parking_name=self.parking_name,
            file_path=file_path,
            status='completed'
        )
        return report_record


def detect_and_update_long_term_parking():
    """Background task to detect and update long-term parking records"""
    cutoff_time = timezone.now() - timedelta(days=1)
    
    # Find all vehicles parked for more than 1 day
    old_parked_records = ParkingRecord.objects.filter(
        entry_time__lt=cutoff_time,
        status='parked'
    )
    
    updated_count = 0
    for record in old_parked_records:
        days_parked = (timezone.now() - record.entry_time).days
        
        long_term, created = LongTermParking.objects.get_or_create(
            parking_record=record,
            defaults={
                'days_parked': days_parked,
                'additional_charges': 0
            }
        )
        
        # Update days and calculate charges
        old_days = long_term.days_parked
        long_term.days_parked = days_parked
        long_term.additional_charges = long_term.calculate_additional_charges()
        
        # Apply charges to parking record
        if days_parked > old_days:
            record.parking_fee += (long_term.additional_charges - (old_days - 1) * 10.00)
            record.save()
        
        # Generate alert if not already done
        if not long_term.alert_generated:
            long_term.alert_generated = True
            long_term.alert_date = timezone.now()
        
        long_term.save()
        updated_count += 1
    
    return updated_count


    def generate_monthly_cards_financial_report(self, period='monthly', start_date=None, end_date=None):
        """Generate Monthly Cards Financial Treatment Report"""
        start, end = self.get_date_range_filter(period, start_date, end_date)
        
        # Get monthly cards issued in the period
        cards_issued = MonthlyCard.objects.filter(
            parking_name=self.parking_name,
            issue_date__range=(start, end)
        ).select_related('vehicle')
        
        # Get all active cards (for utilization analysis)
        active_cards = MonthlyCard.objects.filter(
            parking_name=self.parking_name,
            status='active'
        ).select_related('vehicle')
        
        # Calculate financial statistics
        total_revenue = cards_issued.aggregate(
            total=Sum('amount_paid')
        )['total'] or 0
        
        total_cards_issued = cards_issued.count()
        average_card_value = float(total_revenue / total_cards_issued) if total_cards_issued > 0 else 0
        
        # Group by vehicle type
        vehicle_type_breakdown = {}
        for vehicle_type in ['car', 'motorcycle', 'others']:
            type_cards = cards_issued.filter(vehicle__vehicle_type=vehicle_type)
            type_revenue = type_cards.aggregate(total=Sum('amount_paid'))['total'] or 0
            
            vehicle_type_breakdown[vehicle_type] = {
                'count': type_cards.count(),
                'revenue': float(type_revenue),
                'average_value': float(type_revenue / type_cards.count()) if type_cards.count() > 0 else 0
            }
        
        # Renewal analysis
        renewals = cards_issued.filter(renewal_count__gt=0)
        renewal_revenue = renewals.aggregate(total=Sum('amount_paid'))['total'] or 0
        
        # Status breakdown
        status_breakdown = {}
        for status in ['active', 'expired', 'suspended']:
            status_cards = MonthlyCard.objects.filter(
                parking_name=self.parking_name,
                status=status
            )
            status_breakdown[status] = {
                'count': status_cards.count(),
                'total_value': float(status_cards.aggregate(total=Sum('amount_paid'))['total'] or 0)
            }
        
        # Cards expiring soon (within 30 days)
        expiring_soon = MonthlyCard.objects.filter(
            parking_name=self.parking_name,
            status='active',
            expiry_date__lte=timezone.now() + timedelta(days=30),
            expiry_date__gt=timezone.now()
        ).count()
        
        # Monthly card utilization (parking records with monthly pass)
        utilization_records = ParkingRecord.objects.filter(
            parking_name=self.parking_name,
            entry_time__range=(start, end),
            vehicle__is_monthly_pass_holder=True
        ).select_related('vehicle')
        
        utilization_count = utilization_records.count()
        unique_monthly_vehicles = utilization_records.values('vehicle').distinct().count()
        
        report_data = {
            'period': period,
            'start_date': start,
            'end_date': end,
            'financial_summary': {
                'total_revenue': float(total_revenue),
                'total_cards_issued': total_cards_issued,
                'average_card_value': average_card_value,
                'renewal_revenue': float(renewal_revenue),
                'renewal_count': renewals.count()
            },
            'vehicle_type_breakdown': vehicle_type_breakdown,
            'status_breakdown': status_breakdown,
            'utilization': {
                'total_entries': utilization_count,
                'unique_vehicles': unique_monthly_vehicles,
                'average_entries_per_vehicle': utilization_count / unique_monthly_vehicles if unique_monthly_vehicles > 0 else 0
            },
            'expiring_soon': expiring_soon,
            'cards_issued': [
                {
                    'card_number': card.card_number,
                    'license_plate': card.vehicle.license_plate,
                    'vehicle_type': card.vehicle.get_vehicle_type_display(),
                    'issue_date': card.issue_date.isoformat(),
                    'expiry_date': card.expiry_date.isoformat(),
                    'amount_paid': float(card.amount_paid),
                    'status': card.get_status_display(),
                    'renewal_count': card.renewal_count
                } for card in cards_issued[:50]  # Limit for performance
            ]
        }
        
        return report_data

