from django.db import models
from django.contrib.auth.models import User
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone
import random
import string



class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    parking_name = models.CharField(max_length=255, blank=True, null=True)
    phone = models.CharField(max_length=20, blank=True, null=True)
    contact_number = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)

    def __str__(self):
        return self.user.username






class Vehicle(models.Model):
    VEHICLE_TYPE_CHOICES = [
        ('car', 'Car'),
        ('motorcycle', 'Motorcycle'),
        ('others','others'),
    ]
    
    license_plate = models.CharField(max_length=20, unique=True)
    is_monthly_pass_holder = models.BooleanField(default=False)
    vehicle_type = models.CharField(max_length=20, choices=VEHICLE_TYPE_CHOICES, default='car')
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"{self.license_plate} ({self.get_vehicle_type_display()})"


class ParkingRecord(models.Model):
    STATUS_CHOICES = [
        ('parked', 'Currently Parked'),
        ('exited', 'Exited'),
    ]
    
    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE)
    token_number = models.CharField(max_length=20, unique=True)
    entry_time = models.DateTimeField(auto_now_add=True)
    exit_time = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='parked')
    pass_expires = models.DateTimeField(null=True, blank=True)
    parking_name = models.CharField(max_length=100)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    # Revenue tracking fields
    parking_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    payment_status = models.CharField(max_length=20, choices=[
        ('pending', 'Pending'),
        ('paid', 'Paid'),
        ('free', 'Free (Monthly Pass)')
    ], default='pending')
    
    def save(self, *args, **kwargs):
        if not self.token_number:
            self.token_number = self.generate_token()
        if self.vehicle.is_monthly_pass_holder and not self.pass_expires:
            # Set pass expiry to 30 days from now
            self.pass_expires = timezone.now() + timezone.timedelta(days=30)
            self.payment_status = 'free'
        super().save(*args, **kwargs)
    
    def generate_token(self):
        """Generate a unique 8-digit token number"""
        while True:
            token = ''.join(random.choices(string.digits, k=8))
            if not ParkingRecord.objects.filter(token_number=token).exists():
                return token
    
    def get_parking_duration(self):
        """Calculate parking duration in minutes"""
        if self.exit_time:
            duration = self.exit_time - self.entry_time
            return int(duration.total_seconds() / 60)
        else:
            duration = timezone.now() - self.entry_time
            return int(duration.total_seconds() / 60)
    

    def calculate_parking_fee(self):
        """Calculate parking fee dynamically based on staff's PricingConfig"""
        if self.vehicle.is_monthly_pass_holder:
            return 0.00

        from .models import PricingConfig
        from django.contrib.auth.models import User

        # Staff user (jisne entry banayi)
        user = self.created_by or User.objects.filter(is_staff=True).first() or User.objects.first()

        # Us user ka pricing config
        pricing_config = PricingConfig.get_pricing_for_user(user)

        rates = {
            "car": float(pricing_config.car_price),
            "motorcycle": float(pricing_config.motorcycle_price),
            "others": float(pricing_config.others_price),
        }

        return rates.get(self.vehicle.vehicle_type, rates["car"])


    
    def __str__(self):
        return f"{self.vehicle.license_plate} - {self.token_number}"


class ParkingSettings(models.Model):
    """Settings for the parking system"""
    barrier_open = models.BooleanField(default=False)
    last_data_clear = models.DateTimeField(null=True, blank=True)
    
    class Meta:
        verbose_name = "Parking Settings"
        verbose_name_plural = "Parking Settings"


class PricingConfig(models.Model):
    """Pricing configuration for different vehicle types"""
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    car_price = models.DecimalField(max_digits=10, decimal_places=2, default=50.00)
    motorcycle_price = models.DecimalField(max_digits=10, decimal_places=2, default=20.00)
    others_price = models.DecimalField(max_digits=10, decimal_places=2, default=60.00)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "Pricing Configuration"
        verbose_name_plural = "Pricing Configurations"
    
    def __str__(self):
        return f"Pricing for {self.user.username}"
    
    @classmethod
    def get_pricing_for_user(cls, user):
        """Get or create pricing configuration for a user"""
        pricing, created = cls.objects.get_or_create(
            user=user,
            defaults={
                'car_price': 50.00,
                'motorcycle_price': 20.00,
                'others_price': 60.00
            }
        )
        return pricing



class ReceiptNotice(models.Model):
    message = models.TextField()
    active = models.BooleanField(default=True)

    def __str__(self):
        return "Receipt Footer Message"


# New models for enhanced reporting functionality

class EntryExitDiscrepancy(models.Model):
    """Track discrepancies between entry and exit records"""
    DISCREPANCY_TYPE_CHOICES = [
        ('entry_only', 'Entry Only'),
        ('exit_only', 'Exit Only'), 
        ('time_mismatch', 'Time Mismatch')
    ]
    
    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE)
    parking_record = models.ForeignKey(ParkingRecord, on_delete=models.CASCADE, null=True, blank=True)
    discrepancy_type = models.CharField(max_length=20, choices=DISCREPANCY_TYPE_CHOICES)
    detected_date = models.DateTimeField(auto_now_add=True)
    resolved = models.BooleanField(default=False)
    resolution_notes = models.TextField(blank=True)
    parking_name = models.CharField(max_length=100)
    
    class Meta:
        verbose_name = "Entry Exit Discrepancy"
        verbose_name_plural = "Entry Exit Discrepancies"
    
    def __str__(self):
        return f"{self.vehicle.license_plate} - {self.get_discrepancy_type_display()}"


class MonthlyCard(models.Model):
    """Monthly parking card management"""
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('expired', 'Expired'),
        ('suspended', 'Suspended')
    ]
    
    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE)
    card_number = models.CharField(max_length=20, unique=True)
    issue_date = models.DateTimeField(auto_now_add=True)
    expiry_date = models.DateTimeField()
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    parking_name = models.CharField(max_length=100)
    renewal_count = models.IntegerField(default=0)
    
    class Meta:
        verbose_name = "Monthly Card"
        verbose_name_plural = "Monthly Cards"
    
    def __str__(self):
        return f"{self.card_number} - {self.vehicle.license_plate}"
    
    def is_expired(self):
        return timezone.now() > self.expiry_date
    
    def days_until_expiry(self):
        if self.is_expired():
            return 0
        delta = self.expiry_date - timezone.now()
        return delta.days


class LongTermParking(models.Model):
    """Track vehicles parked for extended periods"""
    PAYMENT_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('paid', 'Paid'),
        ('overdue', 'Overdue')
    ]
    
    parking_record = models.OneToOneField(ParkingRecord, on_delete=models.CASCADE)
    alert_generated = models.BooleanField(default=False)
    alert_date = models.DateTimeField(null=True, blank=True)
    days_parked = models.IntegerField(default=0)
    additional_charges = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    charge_applied_date = models.DateTimeField(null=True, blank=True)
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS_CHOICES, default='pending')
    
    class Meta:
        verbose_name = "Long Term Parking"
        verbose_name_plural = "Long Term Parking Records"
    
    def __str__(self):
        return f"{self.parking_record.vehicle.license_plate} - {self.days_parked} days"
    
    def calculate_additional_charges(self):
        """Calculate additional charges for long-term parking"""
        if self.days_parked <= 1:
            return 0
        
        # Progressive charging: $10 per day after first day
        base_charge = 10.00
        additional_days = self.days_parked - 1
        return base_charge * additional_days


class ReportGeneration(models.Model):
    """Track generated reports"""
    REPORT_TYPE_CHOICES = [
        ('entry_exit_discrepancy', 'Entry Exit Discrepancy'),
        ('category_wise_vehicle', 'Category Wise Vehicle'),
        ('monthly_cards_financial', 'Monthly Cards Financial'),
        ('exit_receipts', 'Exit Receipts'),
        ('old_parked_receipts', 'Old Parked Receipts')
    ]
    
    STATUS_CHOICES = [
        ('generating', 'Generating'),
        ('completed', 'Completed'),
        ('failed', 'Failed')
    ]
    
    report_type = models.CharField(max_length=50, choices=REPORT_TYPE_CHOICES)
    generated_by = models.ForeignKey(User, on_delete=models.CASCADE)
    generated_date = models.DateTimeField(auto_now_add=True)
    date_range_start = models.DateTimeField()
    date_range_end = models.DateTimeField()
    parking_name = models.CharField(max_length=100)
    file_path = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='generating')
    
    class Meta:
        verbose_name = "Report Generation"
        verbose_name_plural = "Report Generations"
        ordering = ['-generated_date']
    
    def __str__(self):
        return f"{self.get_report_type_display()} - {self.generated_date.strftime('%Y-%m-%d')}"


class VehicleReceipt(models.Model):
    """Track vehicle exit receipts"""
    parking_record = models.OneToOneField(ParkingRecord, on_delete=models.CASCADE)
    receipt_number = models.CharField(max_length=20, unique=True)
    generated_date = models.DateTimeField(auto_now_add=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    payment_method = models.CharField(max_length=20, choices=[
        ('cash', 'Cash'),
        ('card', 'Card'),
        ('digital', 'Digital'),
        ('monthly_pass', 'Monthly Pass')
    ], default='cash')
    
    class Meta:
        verbose_name = "Vehicle Receipt"
        verbose_name_plural = "Vehicle Receipts"
    
    def __str__(self):
        return f"Receipt {self.receipt_number} - {self.parking_record.vehicle.license_plate}"
    
    def save(self, *args, **kwargs):
        if not self.receipt_number:
            self.receipt_number = self.generate_receipt_number()
        super().save(*args, **kwargs)
    
    def generate_receipt_number(self):
        """Generate unique receipt number"""
        while True:
            receipt_num = f"RCP{timezone.now().strftime('%Y%m%d')}{random.randint(1000, 9999)}"
            if not VehicleReceipt.objects.filter(receipt_number=receipt_num).exists():
                return receipt_num


class ResetCode(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    code = models.CharField(max_length=10, default="1010")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.username}'s reset code"