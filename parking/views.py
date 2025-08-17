from django.contrib.auth.decorators import login_required
from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone
from django.db.models import Count, Avg, Sum
from django.db import models
from django.template.loader import render_to_string
from parking.models import ParkingRecord, Profile, PricingConfig, ReceiptNotice, ResetCode
from .forms import ProfileForm, CustomUserCreationForm
from .models import Profile, EntryExitDiscrepancy
import os
from django.http import JsonResponse, HttpResponse
from django.core import serializers
# from parking.utils import get_navbar_context
from .models import ParkingRecord, Vehicle, ResetCode
from django.contrib import messages
from django.contrib.auth import login
from django.urls import reverse
from .models import MonthlyCard  # Adjust this to your model
import json
import qrcode
import io
import base64
import uuid
import csv
import pytz
from .models import ParkingRecord
from .models import Vehicle, ParkingRecord, ParkingSettings, LongTermParking
from io import BytesIO
import datetime
from django.core.serializers import serialize
from .models import PricingConfig
from django.core.paginator import Paginator
import json



def get_navbar_context(user):
    """Get context data for navbar"""
    if user.is_authenticated:
        try:
            profile = user.profile
            return {
                'currently_parked': ParkingRecord.objects.filter(status='parked', parking_name=profile.parking_name).count()
            }
        except Profile.DoesNotExist:
            pass
    return {
        'currently_parked': 0
    }

# @login_required
# def home(request):
#     """Home page with dashboard overview"""
#     # Get user profile
#     try:
#         profile = request.user.profile
#     except Profile.DoesNotExist:
#         profile = Profile.objects.create(user=request.user)
    
#     # Get current statistics filtered by user's parking_name
#     currently_parked = ParkingRecord.objects.filter(status='parked', parking_name=profile.parking_name).count()
#     today = timezone.now().date()
#     total_today = ParkingRecord.objects.filter(entry_time__date=today, parking_name=profile.parking_name).count()
    
#     # Calculate average parking time for exited vehicles today
#     exited_today = ParkingRecord.objects.filter(
#         entry_time__date=today, 
#         status='exited',
#         parking_name=profile.parking_name
#     )
#     avg_minutes = 0
#     if exited_today.exists():
#         total_minutes = sum([record.get_parking_duration() for record in exited_today])
#         avg_minutes = total_minutes // exited_today.count()
    
#     context = {
#         'currently_parked': currently_parked,
#         'total_today': total_today,
#         'avg_minutes': avg_minutes,
#     }
#     context.update(get_navbar_context(request.user))
#     return render(request, 'parking/home.html', context)
@login_required
def home(request):
    """Home page with dashboard overview"""
    # Get user profile
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    # Get current statistics filtered by user's parking_name
    currently_parked = ParkingRecord.objects.filter(
        status='parked',
        parking_name=profile.parking_name
    ).count()
    
    today = timezone.now().date()
    total_today = ParkingRecord.objects.filter(
        entry_time__date=today,
        parking_name=profile.parking_name
    ).count()
    
    # Calculate average parking time for exited vehicles today
    exited_today = ParkingRecord.objects.filter(
        entry_time__date=today, 
        status='exited',
        parking_name=profile.parking_name
    )
    avg_minutes = 0
    if exited_today.exists():
        total_minutes = sum([record.get_parking_duration() for record in exited_today])
        avg_minutes = total_minutes // exited_today.count()
    
    # 🔹 Last 5 exited vehicles (for recent exits table)
    last_exited = ParkingRecord.objects.filter(
        status="exited",
        parking_name=profile.parking_name
    ).order_by("-exit_time")[:5]

    context = {
        'currently_parked': currently_parked,
        'total_today': total_today,
        'avg_minutes': avg_minutes,
        'last_exited': last_exited,   # ⬅️ Add this for template loop
    }
    context.update(get_navbar_context(request.user))
    return render(request, 'parking/home.html', context)


@login_required
def entry_page(request):
    """Vehicle entry page"""
    # Get user profile
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    context = get_navbar_context(request.user)
    
    # Get current user's parking name
    parking_name = profile.parking_name

    # Get vehicles filtered by type and pass type
    def get_vehicle_data(vehicle_type, is_monthly):
        return ParkingRecord.objects.filter(
            vehicle__vehicle_type=vehicle_type,
            vehicle__is_monthly_pass_holder=is_monthly,
            parking_name=parking_name
        ).order_by('-entry_time')

    context.update({
        'monthly_car': get_vehicle_data('car', True),
        'regular_car': get_vehicle_data('car', False),
        'monthly_motorcycle': get_vehicle_data('motorcycle', True),
        'regular_motorcycle': get_vehicle_data('motorcycle', False),
        'monthly_others': get_vehicle_data('others', True),
        'regular_others': get_vehicle_data('others', False),
    })

    return render(request, 'parking/entry.html', context)


def generate_token():
    return str(uuid.uuid4())[:8].upper()



@csrf_exempt
@login_required
def vehicle_entry(request):
    if request.method == 'POST':
        try:
            license_plate = request.POST.get('license_plate', '').upper().strip()
            is_monthly_pass = request.POST.get('is_monthly_pass') == 'on'
            vehicle_type = request.POST.get('vehicle_type', 'car')
            notice = ReceiptNotice.objects.filter(active=True).first()

            if not license_plate:
                return JsonResponse({'error': 'License plate is required'}, status=400)

            if vehicle_type not in ["car", "motorcycle", "others"]:
                vehicle_type = "car"

            existing = ParkingRecord.objects.filter(
                vehicle__license_plate=license_plate,
                status='parked'
            ).first()
            if existing:
                return JsonResponse({'error': 'Vehicle is already parked'}, status=400)

            vehicle, created = Vehicle.objects.get_or_create(
                license_plate=license_plate,
                defaults={'is_monthly_pass_holder': is_monthly_pass, 'vehicle_type': vehicle_type}
            )

            if not created:
                vehicle.is_monthly_pass_holder = is_monthly_pass
                vehicle.vehicle_type = vehicle_type
                vehicle.save()

            profile = request.user.profile
            pricing = PricingConfig.get_pricing_for_user(request.user)

            # ✅ Pakistan ka current time
            entry_time = timezone.localtime(timezone.now())

            parking_record = ParkingRecord.objects.create(
                vehicle=vehicle,
                token_number=generate_token(),
                entry_time=entry_time,   # direct local time save
                status='parked',
                parking_name=profile.parking_name,
                created_by=request.user   # 👈 staff user save hoga
            )

            # ✅ QR code ke liye bhi local time
            qr_data = {
                'license_plate': license_plate,
                'token_number': parking_record.token_number,
                'entry_time': entry_time.strftime("%Y-%m-%d %H:%M:%S"),
                'vehicle_type': vehicle_type
            }
            qr = qrcode.make(json.dumps(qr_data))
            buffer = BytesIO()
            qr.save(buffer, format="PNG")
            qr_image = base64.b64encode(buffer.getvalue()).decode()

            return render(request, 'parking/entry_receipt.html', {
                'entry': parking_record,   # 👈 yeh add karo
                'car_number': license_plate,
                'vehicle_type': vehicle_type,
                'token_id': parking_record.token_number,
                'entry_time': entry_time,   # template me same bhejna
                'is_monthly_pass': is_monthly_pass,
                'pass_expires': parking_record.pass_expires,
                'qr_image': qr_image,
                'pricing': pricing,
                'receipt_notice': notice
            })

        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)

    return JsonResponse({'error': 'Invalid request method'}, status=405)

import qrcode
import base64
from io import BytesIO


def generate_qr_base64(data: dict) -> str:
    qr = qrcode.QRCode(box_size=10, border=4)
    qr.add_data(json.dumps(data))
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")

    buffer = BytesIO()
    img.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()




@login_required
def exit_page(request):
    """Vehicle exit page"""
    # Get barrier status
    settings, created = ParkingSettings.objects.get_or_create(id=1)
    context = {
        'barrier_status': 'Open' if settings.barrier_open else 'Closed'
    }
    context.update(get_navbar_context(request.user))
    return render(request, 'parking/exit.html', context)

@login_required
@csrf_exempt
def vehicle_exit(request):
    """Process vehicle exit"""
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            license_plate = data.get('license_plate', '').upper().strip()
            token_number = data.get('token_number', '').strip()
            
            if not license_plate or not token_number:
                return JsonResponse({'error': 'License plate and token number are required'}, status=400)
            
            # Find the parking record
            parking_record = ParkingRecord.objects.filter(
                vehicle__license_plate=license_plate,
                token_number=token_number,
                status='parked',
                parking_name=request.user.profile.parking_name
            ).first()
            
            if not parking_record:
                return JsonResponse({'error': 'Invalid license plate or token number'}, status=400)
            
            # Process exit
            parking_record.exit_time = timezone.now()
            parking_record.status = 'exited'
            
            # Calculate parking fee
            if not parking_record.vehicle.is_monthly_pass_holder:
                parking_record.parking_fee = parking_record.calculate_parking_fee()
                parking_record.payment_status = 'paid'
            
            parking_record.save()
            
            # Open barrier
            settings, created = ParkingSettings.objects.get_or_create(id=1)
            settings.barrier_open = True
            settings.save()
            
            return JsonResponse({
                'success': True,
                'message': 'Vehicle exit processed successfully',
                'duration_minutes': parking_record.get_parking_duration(),
                'parking_fee': float(parking_record.parking_fee),
                'payment_status': parking_record.payment_status
            })
            
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
    
    return JsonResponse({'error': 'Invalid request method'}, status=405)


@login_required
@csrf_exempt
def scan_qr_exit(request):
    """Process QR code scan for exit"""
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            license_plate = data.get("license_plate", "").upper().strip()
            token_number = data.get("token_number", "").strip()
            
            if not license_plate or not token_number:
                return JsonResponse({'error': 'Invalid QR code data'}, status=400)
            
            # Find the parking record
            parking_record = ParkingRecord.objects.filter(
                vehicle__license_plate=license_plate,
                token_number=token_number,
                status='parked',
                parking_name=request.user.profile.parking_name
            ).first()
            
            if not parking_record:
                return JsonResponse({'error': 'Invalid QR code or vehicle already exited'}, status=400)
            
            # Process exit
            parking_record.exit_time = timezone.now()
            parking_record.status = 'exited'
            
            # Calculate parking fee
            if not parking_record.vehicle.is_monthly_pass_holder:
                parking_record.parking_fee = parking_record.calculate_parking_fee()
                parking_record.payment_status = 'paid'
            
            parking_record.save()
            
            # Open barrier
            settings, created = ParkingSettings.objects.get_or_create(id=1)
            settings.barrier_open = True
            settings.save()
            
            return JsonResponse({
                'success': True,
                'message': 'Vehicle exit processed successfully via QR scan',
                'license_plate': license_plate,
                'duration_minutes': parking_record.get_parking_duration(),
                'parking_fee': float(parking_record.parking_fee),
                'payment_status': parking_record.payment_status
            })
            
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
    
    return JsonResponse({'error': 'Invalid request method'}, status=405)
# @login_required
# def dashboard(request):
#     """Dashboard with statistics and vehicle list"""

#     user = request.user

#     # Ensure the profile exists
#     try:
#         profile = user.profile
#     except Profile.DoesNotExist:
#         profile = Profile.objects.create(user=user)

#     today = timezone.now().date()

#     currently_parked = ParkingRecord.objects.filter(
#         status='parked',
#         parking_name=profile.parking_name
#     ).count()

#     exited_today = ParkingRecord.objects.filter(
#         entry_time__date=today,
#         status='exited',
#         parking_name=profile.parking_name
#     ).count()

#     exited_records = ParkingRecord.objects.filter(
#         entry_time__date=today,
#         status='exited',
#         parking_name=profile.parking_name
#     )

#     avg_minutes = 0
#     if exited_records.exists():
#         total_minutes = sum([record.get_parking_duration() for record in exited_records])
#         avg_minutes = total_minutes // exited_records.count()

#     regular_vehicles = ParkingRecord.objects.filter(
#         vehicle__is_monthly_pass_holder=False,
#         parking_name=profile.parking_name
#     ).select_related('vehicle').order_by('-entry_time')

#     monthly_pass_vehicles = ParkingRecord.objects.filter(
#         vehicle__is_monthly_pass_holder=True,
#         parking_name=profile.parking_name
#     ).select_related('vehicle').order_by('-entry_time')

#     all_vehicle_records = ParkingRecord.objects.filter(
#     parking_name=profile.parking_name
#     ).select_related('vehicle').order_by('-entry_time')
#     total_parking = all_vehicle_records.count()



#     context = {
#         'currently_parked': currently_parked,
#         'exited_today': exited_today,
#         'avg_minutes': avg_minutes,
#         'regular_vehicles': regular_vehicles,
#         'monthly_pass_vehicles': monthly_pass_vehicles,
#         'user': user,
#         'profile': profile,
#         'parking_name': profile.parking_name,
#         'all_vehicle_records': all_vehicle_records,
#         'total_parking': total_parking,
#     }

#     context.update(get_navbar_context(request.user))
#     return render(request, 'parking/dashboard.html', context)



@login_required
def dashboard(request):
    user = request.user

    try:
        profile = user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=user)

    today = timezone.now().date()

    # Stats
    currently_parked = ParkingRecord.objects.filter(
        status='parked',
        parking_name=profile.parking_name
    ).count()

    exited_today = ParkingRecord.objects.filter(
        entry_time__date=today,
        status='exited',
        parking_name=profile.parking_name
    ).count()

    exited_records = ParkingRecord.objects.filter(
        entry_time__date=today,
        status='exited',
        parking_name=profile.parking_name
    )

    avg_minutes = 0
    if exited_records.exists():
        total_minutes = sum([record.get_parking_duration() for record in exited_records])
        avg_minutes = total_minutes // exited_records.count()

    # --- Search Query ---
    search_query = request.GET.get("q", "").strip()

    # Regular Vehicles
    regular_list = ParkingRecord.objects.filter(
        vehicle__is_monthly_pass_holder=False,
        parking_name=profile.parking_name
    ).select_related('vehicle').order_by('-entry_time')

    # Monthly Vehicles
    monthly_list = ParkingRecord.objects.filter(
        vehicle__is_monthly_pass_holder=True,
        parking_name=profile.parking_name
    ).select_related('vehicle').order_by('-entry_time')

    # ✅ Agar search query hai to dono filter ho jayein
    if search_query:
        regular_list = regular_list.filter(vehicle__license_plate__icontains=search_query)
        monthly_list = monthly_list.filter(vehicle__license_plate__icontains=search_query)

    # Pagination
    from django.core.paginator import Paginator

    regular_paginator = Paginator(regular_list, 20)
    regular_page_number = request.GET.get("regular_page")
    regular_vehicles = regular_paginator.get_page(regular_page_number)

    monthly_paginator = Paginator(monthly_list, 20)
    monthly_page_number = request.GET.get("monthly_page")
    monthly_pass_vehicles = monthly_paginator.get_page(monthly_page_number)

    all_vehicle_records = ParkingRecord.objects.filter(
        parking_name=profile.parking_name
    ).select_related('vehicle').order_by('-entry_time')

    total_parking = all_vehicle_records.count()

    try:
        reset_code = ResetCode.objects.get(user=user).code
    except ResetCode.DoesNotExist:
        reset_code = "0000"

    context = {
        "currently_parked": currently_parked,
        "exited_today": exited_today,
        "avg_minutes": avg_minutes,
        "regular_vehicles": regular_vehicles,
        "monthly_pass_vehicles": monthly_pass_vehicles,
        "user": user,
        "profile": profile,
        "parking_name": profile.parking_name,
        "all_vehicle_records": all_vehicle_records,
        "total_parking": total_parking,
        "reset_code": reset_code,
        "search_query": search_query,  # ✅ template ko bhejna
    }

    context.update(get_navbar_context(user))
    return render(request, "parking/dashboard.html", context)



@login_required
@csrf_exempt
def clear_data(request):
    """Clear monthly data"""
    if request.method == 'POST':
        try:
            user = request.user
            profile = user.profile
            # Clear parking records for the current user's parking_name
            ParkingRecord.objects.filter(parking_name=profile.parking_name).delete()
            
            # Update settings (this might need to be per-user if settings are per-user)
            settings, created = ParkingSettings.objects.get_or_create(id=1)
            settings.last_data_clear = timezone.now()
            settings.save()
            
            return JsonResponse({'success': True, 'message': 'Data cleared successfully for your parking area.'})
            
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
    
    return JsonResponse({'error': 'Invalid request method'}, status=405)


def generate_qr_code(data):
    """Generate QR code image"""
    qr = qrcode.QRCode(version=1, box_size=10, border=5)
    qr.add_data(data)
    qr.make(fit=True)
    
    img = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    img.save(buffer, format='PNG')
    buffer.seek(0)
    
    # Convert to base64 for embedding in HTML
    img_str = base64.b64encode(buffer.getvalue()).decode()
    return f"data:image/png;base64,{img_str}"




@login_required
def live_table_data(request):
    user = request.user
    profile = user.profile
    # Get latest data filtered by user's parking_name
    regular_vehicles = ParkingRecord.objects.filter(vehicle__is_monthly_pass=False, parking_name=profile.parking_name).order_by("-entry_time")[:50]
    monthly_vehicles = ParkingRecord.objects.filter(vehicle__is_monthly_pass=True, parking_name=profile.parking_name).order_by("-entry_time")[:50]

    def serialize_records(records):
        return [
            {
                "license_plate": rec.vehicle.license_plate,
                "token_number": rec.token_number,
                "entry_time": rec.entry_time.strftime("%b %d, %Y %I:%M %p"),
                "exit_time": rec.exit_time.strftime("%b %d, %Y %I:%M %p") if rec.exit_time else "",
                "status": rec.status,
            } for rec in records
        ]

    return JsonResponse({
        "regular_vehicles": serialize_records(regular_vehicles),
        "monthly_vehicles": serialize_records(monthly_vehicles),
    })


# Backup and Restore System for User Data
# Assuming Django project with UserProfile model and file-based backup



# ✅ View to download backup as CSV
@login_required
def download_backup(request):
    user = request.user
    parking_name = user.profile.parking_name
    
    # Filter records of this user's parking only
    records = ParkingRecord.objects.filter(parking_name=parking_name)
    
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="parking_backup.csv"'
    
    writer = csv.writer(response)
    writer.writerow(['License Plate', 'Token', 'Entry Time', 'Exit Time', 'Status', 'Vehicle Type'])

    for record in records:
        writer.writerow([
            record.vehicle.license_plate,
            record.token_number,
            record.entry_time,
            record.exit_time,
            record.status,
            record.vehicle.get_vehicle_type_display()
        ])
    
    return response



@login_required
def upload_backup(request):
    if request.method == 'POST' and request.FILES.get('backup_file'):
        file = request.FILES['backup_file']
        user = request.user
        parking_name = user.profile.parking_name

        try:
            decoded_file = file.read().decode('utf-8').splitlines()
            reader = csv.reader(decoded_file)
            next(reader)  # Skip header row

            count = 0
            for row in reader:
                license_plate, token, entry_time, exit_time, status, vehicle_type = row

                # Parse datetime (CSV may store like "2025-08-15 14:30:00")
                def parse_datetime(value):
                    if not value:
                        return None
                    try:
                        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
                    except:
                        return None

                entry_time = parse_datetime(entry_time)
                exit_time = parse_datetime(exit_time)

                # Get or create vehicle
                vehicle, _ = Vehicle.objects.get_or_create(
                    license_plate=license_plate.strip().upper(),
                    defaults={'vehicle_type': vehicle_type}
                )

                # Create parking record
                ParkingRecord.objects.create(
                    vehicle=vehicle,
                    token_number=token,
                    entry_time=entry_time,
                    exit_time=exit_time,
                    status=status,
                    parking_name=parking_name
                )
                count += 1

            messages.success(request, f'✅ Backup restored successfully. {count} records imported.')
        except Exception as e:
            messages.error(request, f'❌ Error while restoring backup: {str(e)}')

        return redirect('/dashboard/')

    messages.error(request, '❌ Invalid upload request.')
    return redirect('/dashboard/')




















# ✅ Make sure `edit_profile` is defined in `parking/views.py`
# from django.contrib.auth.decorators import login_required
# from django.shortcuts import render, redirect
# from .models import UserProfile
# from .forms import UserProfileForm

# @login_required
# def edit_profile(request):
#     user = request.user
#     profile, created = UserProfile.objects.get_or_create(user=user)

#     if request.method == 'POST':
#         form = UserProfileForm(request.POST, instance=profile)
#         if form.is_valid():
#             form.save()
#         return redirect('parking:dashboard')  # Change 'dashboard' if needed
#     else:
#         form = UserProfileForm(instance=profile)

#     return render(request, 'users/edit_profile.html', {'form': form})



@login_required
def revenue_analytics(request):
    """Revenue analytics view with daily, weekly, monthly data"""
    user = request.user
    profile = user.profile
    today = timezone.now().date()
    
    # Daily revenue - only from exited vehicles with parking fees
    daily_revenue = ParkingRecord.objects.filter(
        parking_name=profile.parking_name,
        exit_time__date=today,
        status='exited',
        vehicle__is_monthly_pass_holder=False  # Only regular vehicles generate revenue
    ).aggregate(total=models.Sum('parking_fee'))['total'] or 0
    
    # Weekly revenue (last 7 days)
    week_start = today - timezone.timedelta(days=7)
    weekly_revenue = ParkingRecord.objects.filter(
        parking_name=profile.parking_name,
        exit_time__date__gte=week_start,
        status='exited',
        vehicle__is_monthly_pass_holder=False
    ).aggregate(total=models.Sum('parking_fee'))['total'] or 0
    
    # Monthly revenue (current month)
    month_start = today.replace(day=1)
    monthly_revenue = ParkingRecord.objects.filter(
        parking_name=profile.parking_name,
        exit_time__date__gte=month_start,
        status='exited',
        vehicle__is_monthly_pass_holder=False
    ).aggregate(total=models.Sum('parking_fee'))['total'] or 0
    
    # Revenue by vehicle type (only regular vehicles)
    revenue_by_type = ParkingRecord.objects.filter(
        parking_name=profile.parking_name,
        status='exited',
        exit_time__date__gte=month_start,
        vehicle__is_monthly_pass_holder=False
    ).values('vehicle__vehicle_type').annotate(
        total_revenue=models.Sum('parking_fee'),
        vehicle_count=models.Count('id')
    )
    
    # Daily revenue for the last 30 days (for chart)
    daily_data = []
    for i in range(30):
        date = today - timezone.timedelta(days=i)
        revenue = ParkingRecord.objects.filter(
            parking_name=profile.parking_name,
            exit_time__date=date,
            status='exited',
            vehicle__is_monthly_pass_holder=False
        ).aggregate(total=models.Sum('parking_fee'))['total'] or 0
        daily_data.append({
            'date': date.strftime('%Y-%m-%d'),
            'revenue': float(revenue)
        })
    
    context = {
        'daily_revenue': float(daily_revenue),
        'weekly_revenue': float(weekly_revenue),
        'monthly_revenue': float(monthly_revenue),
        'revenue_by_type': list(revenue_by_type),
        'daily_data': list(reversed(daily_data)),  # Reverse to show oldest first
    }
    
    return JsonResponse(context)


@login_required
def analytics_dashboard(request):
    """Analytics dashboard page"""
    context = get_navbar_context(request.user)
    return render(request, 'parking/analytics.html', context)



@login_required
def recent_exits_api(request):
    """API endpoint for recent exits data"""
    user = request.user
    profile = user.profile
    
    # Get last 5 exited vehicles
    recent_exits = ParkingRecord.objects.filter(
        parking_name=profile.parking_name,
        status='exited'
    ).order_by('-exit_time')[:5]
    
    exits_data = []
    for record in recent_exits:
        exits_data.append({
            'license_plate': record.vehicle.license_plate,
            'vehicle_type': record.vehicle.vehicle_type,
            'exit_time': record.exit_time.strftime('%Y-%m-%d %H:%M') if record.exit_time else '',
            'duration': record.get_parking_duration(),
            'parking_fee': float(record.parking_fee)
        })
    
    return JsonResponse({'recent_exits': exits_data})


@login_required
def parking_prediction_api(request):
    """API endpoint for parking usage prediction"""
    user = request.user
    profile = user.profile
    today = timezone.now().date()
    
    # Simple prediction based on historical data
    # Get average vehicles per day for the last 7 days
    week_start = today - timezone.timedelta(days=7)
    daily_counts = []
    
    for i in range(7):
        date = week_start + timezone.timedelta(days=i)
        count = ParkingRecord.objects.filter(
            parking_name=profile.parking_name,
            entry_time__date=date
        ).count()
        daily_counts.append(count)
    
    # Calculate prediction (simple average with slight trend adjustment)
    if daily_counts:
        avg_vehicles = sum(daily_counts) / len(daily_counts)
        # Add slight upward trend for weekdays
        tomorrow = today + timezone.timedelta(days=1)
        if tomorrow.weekday() < 5:  # Monday to Friday
            predicted_vehicles = int(avg_vehicles * 1.1)  # 10% increase for weekdays
        else:
            predicted_vehicles = int(avg_vehicles * 0.8)  # 20% decrease for weekends
    else:
        predicted_vehicles = 15  # Default prediction
    
    # Calculate expected occupancy (assuming max capacity of 50)
    max_capacity = 50
    expected_occupancy = min(int((predicted_vehicles / max_capacity) * 100), 100)
    
    return JsonResponse({
        'predicted_vehicles': predicted_vehicles,
        'expected_occupancy': expected_occupancy,
        'peak_hours': {
            'morning': '8:00 AM - 10:00 AM',
            'evening': '5:00 PM - 7:00 PM'
        }
    })


@login_required
def vehicle_count_today_api(request):
    """API endpoint for today's vehicle count"""
    user = request.user
    profile = user.profile
    today = timezone.now().date()
    
    # Count vehicles that entered today
    vehicles_today = ParkingRecord.objects.filter(
        parking_name=profile.parking_name,
        entry_time__date=today
    ).count()
    
    # Count currently parked vehicles
    currently_parked = ParkingRecord.objects.filter(
        parking_name=profile.parking_name,
        status='parked'
    ).count()
    
    # Calculate average duration for exited vehicles today
    exited_today = ParkingRecord.objects.filter(
        parking_name=profile.parking_name,
        exit_time__date=today,
        status='exited'
    )
    
    if exited_today.exists():
        total_duration = sum(record.get_parking_duration() for record in exited_today)
        avg_duration = int(total_duration / exited_today.count())
    else:
        avg_duration = 0
    
    return JsonResponse({
        'vehicles_today': vehicles_today,
        'currently_parked': currently_parked,
        'avg_duration': avg_duration
    })



@login_required
def pricing_settings(request):
    """Pricing settings page"""
    user = request.user
    pricing = PricingConfig.get_pricing_for_user(user)
    
    context = {
        'pricing': pricing,
        **get_navbar_context(request.user)
    }
    return render(request, 'parking/pricing_settings.html', context)




@csrf_exempt
@login_required
def update_pricing_api(request):
    if request.method == 'POST':
        user = request.user
        pricing = PricingConfig.get_pricing_for_user(user)

        car_price = request.POST.get('car_price')
        motorcycle_price = request.POST.get('motorcycle_price')
        others_price = request.POST.get('others_price')

        if car_price:
            pricing.car_price = float(car_price)
        if motorcycle_price:
            pricing.motorcycle_price = float(motorcycle_price)
        if others_price:
            pricing.others_price = float(others_price)

        pricing.save()

        return JsonResponse({
            'success': True,
            'pricing': {
                'car_price': pricing.car_price,
                'motorcycle_price': pricing.motorcycle_price,
                'others_price': pricing.others_price
            }
        })

    return JsonResponse({'success': False, 'error': 'Invalid request'}, status=405)



@login_required
def current_pricing_api(request):
    """API endpoint to get current pricing for receipts"""
    user = request.user
    pricing = PricingConfig.get_pricing_for_user(user)
    
    return JsonResponse({
        'car_price': float(pricing.car_price_per_hour),
        'motorcycle_price': float(pricing.motorcycle_price_per_hour),
        'others_price': float(pricing.others_price_per_hour)
    })


@login_required
def get_current_pricing_api(request):
    """API to fetch current pricing for the user"""
    user = request.user
    pricing = PricingConfig.get_pricing_for_user(user)

    return JsonResponse({
        'car_price': float(pricing.car_price_per_hour),
        'motorcycle_price': float(pricing.motorcycle_price_per_hour),
        'others_price': float(pricing.others_price_per_hour)
    })




# Authentication and Profile Management Views
from django.contrib.auth import login
from django.contrib.auth.models import User
from .forms import CustomUserCreationForm, ProfileForm

def register(request):
    """User registration view"""
    if request.method == 'POST':
        form = CustomUserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            messages.success(request, 'Registration successful!')
            return redirect('parking:dashboard')
    else:
        form = CustomUserCreationForm()
    
    return render(request, 'registration/register.html', {'form': form})

@login_required
def profile_view(request):
    """View user profile"""
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    context = {
        'user': request.user,
        'profile': profile,
    }
    context.update(get_navbar_context(request.user))
    return render(request, 'users/profile.html', context)

@login_required
def edit_profile(request):
    """Edit user profile"""
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)

    if request.method == 'POST':
        form = ProfileForm(request.POST, instance=profile)
        if form.is_valid():
            form.save()
            messages.success(request, 'Your profile was successfully updated!')
            return redirect('parking:profile_view')
    else:
        form = ProfileForm(instance=profile)

    context = {
        'form': form,
    }
    context.update(get_navbar_context(request.user))
    return render(request, 'users/edit_profile.html', context)

def custom_login_view(request):
    """Custom login view with redirect to dashboard"""
    if request.user.is_authenticated:
        return redirect('parking:dashboard')
    
    from django.contrib.auth.views import LoginView
    return LoginView.as_view(template_name='registration/login.html', 
                           redirect_authenticated_user=True,
                           next_page='parking:dashboard')(request)



# New reporting views for enhanced functionality
from .reports import ReportGenerator, detect_and_update_long_term_parking
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_http_methods
import json
from django.core.paginator import Paginator

@login_required
def reports_dashboard(request):
    """Main reports dashboard"""
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    # Get recent report generations (simplified without ReportGeneration model)
    recent_reports = []
    
    # Get current statistics
    today = timezone.now().date()
    currently_parked = ParkingRecord.objects.filter(
        status='parked', 
        parking_name=profile.parking_name
    ).count()
    
    # Long-term parking alerts
    cutoff_time = timezone.now() - timezone.timedelta(days=1)
    long_term_alerts = ParkingRecord.objects.filter(
        parking_name=profile.parking_name,
        entry_time__lt=cutoff_time,
        status='parked'
    ).count()
    
    context = {
        'recent_reports': recent_reports,
        'currently_parked': currently_parked,
        'long_term_alerts': long_term_alerts,
        'parking_name': profile.parking_name
    }
    context.update(get_navbar_context(request.user))
    
    return render(request, 'parking/reports_dashboard.html', context)


@login_required
@require_http_methods(["GET", "POST"])
def entry_exit_discrepancy_report(request):
    """Entry & Exit Discrepancy Report"""
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    if request.method == 'POST':
        data = json.loads(request.body)
        period = data.get('period', 'daily')
        export_format = data.get('export_format', 'json')
        
        # Generate report
        generator = ReportGenerator(request.user, profile.parking_name)
        report_data = generator.generate_entry_exit_discrepancy_report(period)
        
        if export_format == 'csv':
            csv_data = generator.export_report_to_csv(report_data, 'entry_exit_discrepancy')
            response = HttpResponse(csv_data, content_type='text/csv')
            response['Content-Disposition'] = f'attachment; filename="entry_exit_discrepancy_{period}.csv"'
            return response
        
        # Save report record
        generator.save_report_record(
            'entry_exit_discrepancy',
            report_data['start_date'],
            report_data['end_date']
        )
        
        return JsonResponse({
            'success': True,
            'data': {
                'period': report_data['period'],
                'total_discrepancies': report_data['total_discrepancies'],
                'entry_only_count': report_data['entry_only_count'],
                'summary': report_data['summary'],
                'discrepancies': [
                    {
                        'license_plate': d.vehicle.license_plate,
                        'token_number': d.parking_record.token_number if d.parking_record else 'N/A',
                        'entry_time': d.parking_record.entry_time.isoformat() if d.parking_record else None,
                        'discrepancy_type': d.get_discrepancy_type_display(),
                        'detected_date': d.detected_date.isoformat(),
                        'resolved': d.resolved
                    } for d in report_data['discrepancies'][:50]  # Limit for performance
                ]
            }
        })
    
    context = get_navbar_context(request.user)
    return render(request, 'parking/entry_exit_discrepancy_report.html', context)


@login_required
@require_http_methods(["GET", "POST"])
def category_wise_vehicle_report(request):
    """Category-wise Vehicle Reports"""
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    if request.method == 'POST':
        data = json.loads(request.body)
        period = data.get('period', 'daily')
        export_format = data.get('export_format', 'json')
        
        # Generate report
        generator = ReportGenerator(request.user, profile.parking_name)
        report_data = generator.generate_category_wise_vehicle_report(period)
        
        if export_format == 'csv':
            csv_data = generator.export_report_to_csv(report_data, 'category_wise_vehicle')
            response = HttpResponse(csv_data, content_type='text/csv')
            response['Content-Disposition'] = f'attachment; filename="category_wise_vehicle_{period}.csv"'
            return response
        
        # Save report record
        generator.save_report_record(
            'category_wise_vehicle',
            report_data['start_date'],
            report_data['end_date']
        )
        
        return JsonResponse({
            'success': True,
            'data': report_data
        })
    
    context = get_navbar_context(request.user)
    return render(request, 'parking/category_wise_vehicle_report.html', context)


@login_required
@require_http_methods(["GET", "POST"])
def exit_receipts_report(request):
    """Exit Vehicles Receipts Report"""
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    if request.method == 'POST':
        data = json.loads(request.body)
        period = data.get('period', 'daily')
        export_format = data.get('export_format', 'json')
        
        # Generate report
        generator = ReportGenerator(request.user, profile.parking_name)
        report_data = generator.generate_exit_receipts_report(period)
        
        if export_format == 'csv':
            csv_data = generator.export_report_to_csv(report_data, 'exit_receipts')
            response = HttpResponse(csv_data, content_type='text/csv')
            response['Content-Disposition'] = f'attachment; filename="exit_receipts_{period}.csv"'
            return response
        
        # Save report record
        generator.save_report_record(
            'exit_receipts',
            report_data['start_date'],
            report_data['end_date']
        )
        
        return JsonResponse({
            'success': True,
            'data': {
                'period': report_data['period'],
                'total_receipts': report_data['total_receipts'],
                'total_amount': report_data['total_amount'],
                'average_amount': report_data['average_amount'],
                'payment_methods': report_data['payment_methods'],
                'vehicle_types': report_data['vehicle_types'],
                'receipts': [
                    {
                        'receipt_number': r.receipt_number,
                        'license_plate': r.parking_record.vehicle.license_plate,
                        'exit_time': r.parking_record.exit_time.isoformat() if r.parking_record.exit_time else None,
                        'amount': float(r.amount),
                        'payment_method': r.get_payment_method_display()
                    } for r in report_data['receipts'][:50]  # Limit for performance
                ]
            }
        })
    
    context = get_navbar_context(request.user)
    return render(request, 'parking/exit_receipts_report.html', context)


@login_required
@require_http_methods(["GET", "POST"])
def old_parked_receipts_report(request):
    """Old Parked Receipts Reports"""
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    if request.method == 'POST':
        data = json.loads(request.body)
        period = data.get('period', 'daily')
        export_format = data.get('export_format', 'json')
        
        # Generate report
        generator = ReportGenerator(request.user, profile.parking_name)
        report_data = generator.generate_old_parked_receipts_report(period)
        
        if export_format == 'csv':
            csv_data = generator.export_report_to_csv(report_data, 'old_parked_receipts')
            response = HttpResponse(csv_data, content_type='text/csv')
            response['Content-Disposition'] = f'attachment; filename="old_parked_receipts_{period}.csv"'
            return response
        
        # Save report record
        generator.save_report_record(
            'old_parked_receipts',
            report_data['start_date'],
            report_data['end_date']
        )
        
        return JsonResponse({
            'success': True,
            'data': {
                'period': report_data['period'],
                'total_vehicles': report_data['total_vehicles'],
                'total_additional_charges': report_data['total_additional_charges'],
                'average_additional_charge': report_data['average_additional_charge'],
                'days_breakdown': report_data['days_breakdown'],
                'payment_status_breakdown': report_data['payment_status_breakdown'],
                'long_term_records': [
                    {
                        'license_plate': lt.parking_record.vehicle.license_plate,
                        'entry_time': lt.parking_record.entry_time.isoformat(),
                        'days_parked': lt.days_parked,
                        'additional_charges': float(lt.additional_charges),
                        'payment_status': lt.get_payment_status_display(),
                        'alert_date': lt.alert_date.isoformat() if lt.alert_date else None
                    } for lt in report_data['long_term_records'][:50]  # Limit for performance
                ]
            }
        })
    
    context = get_navbar_context(request.user)
    return render(request, 'parking/old_parked_receipts_report.html', context)


@login_required
def long_term_parking_alerts(request):
    """Get long-term parking alerts for popup notifications"""
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    # Update long-term parking records
    detect_and_update_long_term_parking()
    
    # Get vehicles parked for more than 1 day
    cutoff_time = timezone.now() - timezone.timedelta(days=1)
    long_term_vehicles = ParkingRecord.objects.filter(
        parking_name=profile.parking_name,
        entry_time__lt=cutoff_time,
        status='parked'
    ).select_related('vehicle')
    
    alerts = []
    for record in long_term_vehicles:
        days_parked = (timezone.now() - record.entry_time).days
        
        # Get or create long-term parking record
        long_term, created = LongTermParking.objects.get_or_create(
            parking_record=record,
            defaults={
                'days_parked': days_parked,
                'additional_charges': 0
            }
        )
        
        alerts.append({
            'license_plate': record.vehicle.license_plate,
            'token_number': record.token_number,
            'entry_time': record.entry_time.isoformat(),
            'days_parked': days_parked,
            'additional_charges': float(long_term.calculate_additional_charges()),
            'vehicle_type': record.vehicle.get_vehicle_type_display()
        })
    
    return JsonResponse({
        'success': True,
        'alerts': alerts,
        'total_alerts': len(alerts)
    })


@login_required
@csrf_exempt
def update_long_term_charges(request):
    """Update charges for long-term parked vehicles"""
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            token_number = data.get('token_number')
            
            if not token_number:
                return JsonResponse({'error': 'Token number is required'}, status=400)
            
            # Find parking record
            parking_record = ParkingRecord.objects.filter(
                token_number=token_number,
                status='parked',
                parking_name=request.user.profile.parking_name
            ).first()
            
            if not parking_record:
                return JsonResponse({'error': 'Parking record not found'}, status=404)
            
            # Get or create long-term parking record
            long_term, created = LongTermParking.objects.get_or_create(
                parking_record=parking_record,
                defaults={
                    'days_parked': (timezone.now() - parking_record.entry_time).days,
                    'additional_charges': 0
                }
            )
            
            # Update charges
            long_term.days_parked = (timezone.now() - parking_record.entry_time).days
            long_term.additional_charges = long_term.calculate_additional_charges()
            long_term.charge_applied_date = timezone.now()
            long_term.save()
            
            # Update parking record fee
            parking_record.parking_fee += long_term.additional_charges
            parking_record.save()
            
            return JsonResponse({
                'success': True,
                'message': 'Charges updated successfully',
                'additional_charges': float(long_term.additional_charges),
                'total_fee': float(parking_record.parking_fee)
            })
            
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
    
    return JsonResponse({'error': 'Invalid request method'}, status=405)



# Additional views for popup notifications and vehicle tracking

@login_required
def long_term_parking_popup(request):
    """Get popup data for vehicles parked more than 1 day"""
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    # Get vehicles parked for more than 1 day
    cutoff_time = timezone.now() - timezone.timedelta(days=1)
    long_term_vehicles = ParkingRecord.objects.filter(
        parking_name=profile.parking_name,
        entry_time__lt=cutoff_time,
        status='parked'
    ).select_related('vehicle')
    
    popup_data = []
    for record in long_term_vehicles:
        days_parked = (timezone.now() - record.entry_time).days
        hours_parked = (timezone.now() - record.entry_time).total_seconds() / 3600
        
        # Get long-term parking record if exists
        try:
            long_term = LongTermParking.objects.get(parking_record=record)
            additional_charges = float(long_term.additional_charges)
        except LongTermParking.DoesNotExist:
            additional_charges = 0
            if days_parked > 1:
                additional_charges = (days_parked - 1) * 10.00  # $10 per day after first day
        
        popup_data.append({
            'license_plate': record.vehicle.license_plate,
            'token_number': record.token_number,
            'entry_time': record.entry_time.isoformat(),
            'days_parked': days_parked,
            'hours_parked': round(hours_parked, 1),
            'vehicle_type': record.vehicle.get_vehicle_type_display(),
            'is_monthly_pass': record.vehicle.is_monthly_pass_holder,
            'current_fee': float(record.parking_fee),
            'additional_charges': additional_charges,
            'total_estimated_fee': float(record.parking_fee) + additional_charges
        })
    
    return JsonResponse({
        'success': True,
        'vehicles': popup_data,
        'total_count': len(popup_data),
        'show_popup': len(popup_data) > 0
    })


@login_required
@csrf_exempt
def apply_long_term_charges(request):
    """Apply charges to a specific long-term parked vehicle"""
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            token_number = data.get('token_number')
            
            if not token_number:
                return JsonResponse({'error': 'Token number is required'}, status=400)
            
            # Find parking record
            parking_record = ParkingRecord.objects.filter(
                token_number=token_number,
                status='parked',
                parking_name=request.user.profile.parking_name
            ).first()
            
            if not parking_record:
                return JsonResponse({'error': 'Parking record not found'}, status=404)
            
            days_parked = (timezone.now() - parking_record.entry_time).days
            
            if days_parked <= 1:
                return JsonResponse({'error': 'Vehicle has not been parked long enough for additional charges'}, status=400)
            
            # Get or create long-term parking record
            long_term, created = LongTermParking.objects.get_or_create(
                parking_record=parking_record,
                defaults={
                    'days_parked': days_parked,
                    'additional_charges': 0
                }
            )
            
            # Calculate and apply charges
            old_charges = float(long_term.additional_charges)
            long_term.days_parked = days_parked
            new_charges = long_term.calculate_additional_charges()
            charge_difference = new_charges - old_charges
            
            # Update records
            long_term.additional_charges = new_charges
            long_term.charge_applied_date = timezone.now()
            long_term.save()
            
            # Apply charges to parking record
            parking_record.parking_fee += charge_difference
            parking_record.save()
            
            return JsonResponse({
                'success': True,
                'message': f'Additional charges of ${charge_difference:.2f} applied successfully',
                'days_parked': days_parked,
                'additional_charges': float(new_charges),
                'total_fee': float(parking_record.parking_fee)
            })
            
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
    
    return JsonResponse({'error': 'Invalid request method'}, status=405)


@login_required
def vehicle_tracking_dashboard(request):
    """Dashboard for vehicle tracking and monitoring"""
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    # Current statistics
    currently_parked = ParkingRecord.objects.filter(
        status='parked',
        parking_name=profile.parking_name
    ).count()
    
    # Long-term parking statistics
    cutoff_time = timezone.now() - timezone.timedelta(days=1)
    long_term_count = ParkingRecord.objects.filter(
        parking_name=profile.parking_name,
        entry_time__lt=cutoff_time,
        status='parked'
    ).count()
    
    # Recent alerts
    recent_alerts = LongTermParking.objects.filter(
        parking_record__parking_name=profile.parking_name,
        alert_generated=True
    ).select_related('parking_record__vehicle').order_by('-alert_date')[:10]
    
    # Discrepancy statistics
    unresolved_discrepancies = EntryExitDiscrepancy.objects.filter(
        parking_name=profile.parking_name,
        resolved=False
    ).count()
    
    context = {
        'currently_parked': currently_parked,
        'long_term_count': long_term_count,
        'recent_alerts': recent_alerts,
        'unresolved_discrepancies': unresolved_discrepancies,
        'parking_name': profile.parking_name
    }
    context.update(get_navbar_context(request.user))
    
    return render(request, 'parking/vehicle_tracking_dashboard.html', context)


@login_required
@csrf_exempt
def resolve_discrepancy(request):
    """Resolve an entry/exit discrepancy"""
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            discrepancy_id = data.get('discrepancy_id')
            resolution_notes = data.get('resolution_notes', '')
            
            if not discrepancy_id:
                return JsonResponse({'error': 'Discrepancy ID is required'}, status=400)
            
            # Find discrepancy
            discrepancy = EntryExitDiscrepancy.objects.filter(
                id=discrepancy_id,
                parking_name=request.user.profile.parking_name
            ).first()
            
            if not discrepancy:
                return JsonResponse({'error': 'Discrepancy not found'}, status=404)
            
            # Mark as resolved
            discrepancy.resolved = True
            discrepancy.resolution_notes = resolution_notes
            discrepancy.save()
            
            return JsonResponse({
                'success': True,
                'message': 'Discrepancy resolved successfully'
            })
            
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
    
    return JsonResponse({'error': 'Invalid request method'}, status=405)


@login_required
def get_parking_statistics(request):
    """Get real-time parking statistics for dashboard"""
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    # Current statistics
    currently_parked = ParkingRecord.objects.filter(
        status='parked',
        parking_name=profile.parking_name
    ).count()
    
    # Today's statistics
    today = timezone.now().date()
    today_entries = ParkingRecord.objects.filter(
        entry_time__date=today,
        parking_name=profile.parking_name
    ).count()
    
    today_exits = ParkingRecord.objects.filter(
        exit_time__date=today,
        parking_name=profile.parking_name,
        status='exited'
    ).count()
    
    # Long-term parking
    cutoff_time = timezone.now() - timezone.timedelta(days=1)
    long_term_count = ParkingRecord.objects.filter(
        parking_name=profile.parking_name,
        entry_time__lt=cutoff_time,
        status='parked'
    ).count()
    
    # Revenue statistics
    today_revenue = ParkingRecord.objects.filter(
        exit_time__date=today,
        parking_name=profile.parking_name,
        status='exited'
    ).aggregate(total=Sum('parking_fee'))['total'] or 0
    
    # Vehicle type breakdown
    vehicle_breakdown = {}
    for vehicle_type in ['car', 'motorcycle', 'others']:
        count = ParkingRecord.objects.filter(
            status='parked',
            parking_name=profile.parking_name,
            vehicle__vehicle_type=vehicle_type
        ).count()
        vehicle_breakdown[vehicle_type] = count
    
    return JsonResponse({
        'success': True,
        'statistics': {
            'currently_parked': currently_parked,
            'today_entries': today_entries,
            'today_exits': today_exits,
            'long_term_count': long_term_count,
            'today_revenue': float(today_revenue),
            'vehicle_breakdown': vehicle_breakdown
        }
    })



# Monthly Cards Financial Treatment Views

@login_required
def monthly_cards_dashboard(request):
    """Dashboard for monthly cards management"""
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    # Get monthly cards statistics
    active_cards = MonthlyCard.objects.filter(
        parking_name=profile.parking_name,
        status='active'
    ).count()
    
    expired_cards = MonthlyCard.objects.filter(
        parking_name=profile.parking_name,
        status='expired'
    ).count()
    
    # Cards expiring soon (within 7 days)
    expiring_soon = MonthlyCard.objects.filter(
        parking_name=profile.parking_name,
        status='active',
        expiry_date__lte=timezone.now() + timezone.timedelta(days=7)
    ).count()
    
    # Monthly revenue from cards
    current_month_start = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    monthly_revenue = MonthlyCard.objects.filter(
        parking_name=profile.parking_name,
        issue_date__gte=current_month_start
    ).aggregate(total=Sum('amount_paid'))['total'] or 0
    
    # Recent cards
    recent_cards = MonthlyCard.objects.filter(
        parking_name=profile.parking_name
    ).select_related('vehicle').order_by('-issue_date')[:10]
    
    context = {
        'active_cards': active_cards,
        'expired_cards': expired_cards,
        'expiring_soon': expiring_soon,
        'monthly_revenue': float(monthly_revenue),
        'recent_cards': recent_cards,
        'parking_name': profile.parking_name
    }
    context.update(get_navbar_context(request.user))
    
    return render(request, 'parking/monthly_cards_dashboard.html', context)


@login_required
@csrf_exempt
def issue_monthly_card(request):
    """Issue a new monthly card"""
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            license_plate = data.get('license_plate', '').upper().strip()
            amount_paid = data.get('amount_paid', 0)
            duration_months = data.get('duration_months', 1)
            
            if not license_plate:
                return JsonResponse({'error': 'License plate is required'}, status=400)
            
            if amount_paid <= 0:
                return JsonResponse({'error': 'Amount paid must be greater than 0'}, status=400)
            
            # Get or create vehicle
            vehicle, created = Vehicle.objects.get_or_create(
                license_plate=license_plate,
                defaults={'is_monthly_pass_holder': True}
            )
            
            # Update vehicle to monthly pass holder
            vehicle.is_monthly_pass_holder = True
            vehicle.save()
            
            # Check if vehicle already has an active card
            existing_card = MonthlyCard.objects.filter(
                vehicle=vehicle,
                parking_name=request.user.profile.parking_name,
                status='active'
            ).first()
            
            if existing_card:
                return JsonResponse({'error': 'Vehicle already has an active monthly card'}, status=400)
            
            # Calculate expiry date
            expiry_date = timezone.now() + timezone.timedelta(days=30 * duration_months)
            
            # Generate card number
            card_number = f"MC{timezone.now().strftime('%Y%m%d')}{random.randint(1000, 9999)}"
            while MonthlyCard.objects.filter(card_number=card_number).exists():
                card_number = f"MC{timezone.now().strftime('%Y%m%d')}{random.randint(1000, 9999)}"
            
            # Create monthly card
            monthly_card = MonthlyCard.objects.create(
                vehicle=vehicle,
                card_number=card_number,
                expiry_date=expiry_date,
                amount_paid=amount_paid,
                parking_name=request.user.profile.parking_name
            )
            
            return JsonResponse({
                'success': True,
                'message': 'Monthly card issued successfully',
                'card_number': monthly_card.card_number,
                'expiry_date': monthly_card.expiry_date.isoformat(),
                'amount_paid': float(monthly_card.amount_paid)
            })
            
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
    
    return JsonResponse({'error': 'Invalid request method'}, status=405)


@login_required
@csrf_exempt
def renew_monthly_card(request):
    """Renew an existing monthly card"""
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            card_id = data.get('card_id')
            amount_paid = data.get('amount_paid', 0)
            duration_months = data.get('duration_months', 1)
            
            if not card_id:
                return JsonResponse({'error': 'Card ID is required'}, status=400)
            
            if amount_paid <= 0:
                return JsonResponse({'error': 'Amount paid must be greater than 0'}, status=400)
            
            # Find the monthly card
            monthly_card = MonthlyCard.objects.filter(
                id=card_id,
                parking_name=request.user.profile.parking_name
            ).first()
            
            if not monthly_card:
                return JsonResponse({'error': 'Monthly card not found'}, status=404)
            
            # Calculate new expiry date (from current expiry or now, whichever is later)
            base_date = max(monthly_card.expiry_date, timezone.now())
            new_expiry_date = base_date + timezone.timedelta(days=30 * duration_months)
            
            # Update card
            monthly_card.expiry_date = new_expiry_date
            monthly_card.amount_paid += amount_paid
            monthly_card.renewal_count += 1
            monthly_card.status = 'active'
            monthly_card.save()
            
            # Ensure vehicle is marked as monthly pass holder
            monthly_card.vehicle.is_monthly_pass_holder = True
            monthly_card.vehicle.save()
            
            return JsonResponse({
                'success': True,
                'message': 'Monthly card renewed successfully',
                'new_expiry_date': monthly_card.expiry_date.isoformat(),
                'total_amount_paid': float(monthly_card.amount_paid),
                'renewal_count': monthly_card.renewal_count
            })
            
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
    
    return JsonResponse({'error': 'Invalid request method'}, status=405)


@login_required
@csrf_exempt
def suspend_monthly_card(request):
    """Suspend a monthly card"""
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            card_id = data.get('card_id')
            
            if not card_id:
                return JsonResponse({'error': 'Card ID is required'}, status=400)
            
            # Find the monthly card
            monthly_card = MonthlyCard.objects.filter(
                id=card_id,
                parking_name=request.user.profile.parking_name
            ).first()
            
            if not monthly_card:
                return JsonResponse({'error': 'Monthly card not found'}, status=404)
            
            # Suspend card
            monthly_card.status = 'suspended'
            monthly_card.save()
            
            # Update vehicle status
            monthly_card.vehicle.is_monthly_pass_holder = False
            monthly_card.vehicle.save()
            
            return JsonResponse({
                'success': True,
                'message': 'Monthly card suspended successfully'
            })
            
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
    
    return JsonResponse({'error': 'Invalid request method'}, status=405)


@login_required
def monthly_cards_list(request):
    """Get list of monthly cards with filtering"""
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    # Get filter parameters
    status_filter = request.GET.get('status', 'all')
    search_query = request.GET.get('search', '')
    
    # Base query
    cards = MonthlyCard.objects.filter(
        parking_name=profile.parking_name
    ).select_related('vehicle')
    
    # Apply filters
    if status_filter != 'all':
        cards = cards.filter(status=status_filter)
    
    if search_query:
        cards = cards.filter(
            Q(vehicle__license_plate__icontains=search_query) |
            Q(card_number__icontains=search_query)
        )
    
    # Order by issue date
    cards = cards.order_by('-issue_date')
    
    # Paginate
    from django.core.paginator import Paginator
    paginator = Paginator(cards, 20)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    
    cards_data = []
    for card in page_obj:
        cards_data.append({
            'id': card.id,
            'card_number': card.card_number,
            'license_plate': card.vehicle.license_plate,
            'vehicle_type': card.vehicle.get_vehicle_type_display(),
            'issue_date': card.issue_date.isoformat(),
            'expiry_date': card.expiry_date.isoformat(),
            'amount_paid': float(card.amount_paid),
            'status': card.get_status_display(),
            'renewal_count': card.renewal_count,
            'days_until_expiry': card.days_until_expiry(),
            'is_expired': card.is_expired()
        })
    
    return JsonResponse({
        'success': True,
        'cards': cards_data,
        'pagination': {
            'current_page': page_obj.number,
            'total_pages': paginator.num_pages,
            'has_next': page_obj.has_next(),
            'has_previous': page_obj.has_previous(),
            'total_count': paginator.count
        }
    })


@login_required
@require_http_methods(["GET", "POST"])


def monthly_cards_financial_report(request):
    if request.method == 'GET':
        return render(request, 'parking/monthly_cards_financial_report.html')

    if request.method == 'POST':
        import json
        data = json.loads(request.body)
        period = data.get('period')
        export_format = data.get('export_format')

        today = datetime.today()
        if period == 'daily':
            start_date = today - timedelta(days=1)
        elif period == 'weekly':
            start_date = today - timedelta(days=7)
        else:  # monthly
            start_date = today - timedelta(days=30)
        end_date = today

        records = MonthlyCard.objects.filter(created_at__range=(start_date, end_date))
        total_revenue = sum(card.amount_paid for card in records)
        total_cards = records.count()

        breakdown = {}
        for card in records:
            date_str = card.created_at.strftime('%Y-%m-%d')
            if date_str not in breakdown:
                breakdown[date_str] = {'revenue': 0, 'cards_issued': 0}
            breakdown[date_str]['revenue'] += card.amount_paid
            breakdown[date_str]['cards_issued'] += 1

        sorted_breakdown = sorted(breakdown.items())
        response_data = {
            'success': True,
            'data': {
                'total_revenue': total_revenue,
                'total_cards': total_cards,
                'start_date': start_date.strftime('%Y-%m-%d'),
                'end_date': end_date.strftime('%Y-%m-%d'),
                'breakdown': [{'date': d, **v} for d, v in sorted_breakdown]
            }
        }

        if export_format == 'csv':
            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(['Date', 'Revenue', 'Cards Issued'])
            for d, v in sorted_breakdown:
                writer.writerow([d, v['revenue'], v['cards_issued']])
            response = HttpResponse(output.getvalue(), content_type='text/csv')
            response['Content-Disposition'] = f'attachment; filename="monthly_cards_{period}.csv"'
            return response

        return JsonResponse(response_data)

    return JsonResponse({'success': False, 'error': 'Invalid method'})


@login_required
def expiring_cards_notification(request):
    """Get cards that are expiring soon for notifications"""
    try:
        profile = request.user.profile
    except Profile.DoesNotExist:
        profile = Profile.objects.create(user=request.user)
    
    # Get cards expiring within 7 days
    expiring_soon = MonthlyCard.objects.filter(
        parking_name=profile.parking_name,
        status='active',
        expiry_date__lte=timezone.now() + timezone.timedelta(days=7),
        expiry_date__gt=timezone.now()
    ).select_related('vehicle')
    
    # Get expired cards
    expired_cards = MonthlyCard.objects.filter(
        parking_name=profile.parking_name,
        status='active',
        expiry_date__lt=timezone.now()
    ).select_related('vehicle')
    
    # Update expired cards status
    for card in expired_cards:
        card.status = 'expired'
        card.vehicle.is_monthly_pass_holder = False
        card.save()
        card.vehicle.save()
    
    notifications = []
    
    # Add expiring soon notifications
    for card in expiring_soon:
        notifications.append({
            'type': 'expiring_soon',
            'card_number': card.card_number,
            'license_plate': card.vehicle.license_plate,
            'expiry_date': card.expiry_date.isoformat(),
            'days_until_expiry': card.days_until_expiry(),
            'message': f'Card {card.card_number} for vehicle {card.vehicle.license_plate} expires in {card.days_until_expiry()} days'
        })
    
    # Add expired notifications
    for card in expired_cards:
        notifications.append({
            'type': 'expired',
            'card_number': card.card_number,
            'license_plate': card.vehicle.license_plate,
            'expiry_date': card.expiry_date.isoformat(),
            'message': f'Card {card.card_number} for vehicle {card.vehicle.license_plate} has expired'
        })
    
    return JsonResponse({
        'success': True,
        'notifications': notifications,
        'total_count': len(notifications),
        'expiring_soon_count': len(expiring_soon),
        'expired_count': len(expired_cards)
    })


def entry_exit_discrepancy_list(request):
    """Show list of all entry/exit discrepancies"""
    discrepancies = EntryExitDiscrepancy.objects.all().order_by('-detected_date')

    # Optional filter by unresolved
    show_unresolved = request.GET.get('unresolved')
    if show_unresolved:
        discrepancies = discrepancies.filter(resolved=False)

    return render(request, 'parking/entry_exit_discrepancy_list.html', {
        'discrepancies': discrepancies
    })
 

# @login_required
# def download_backup(request):
#     return HttpResponse("Backup functionality not yet implemented.")




# @login_required
# @csrf_exempt
# def upload_backup(request):
#     return HttpResponse("Upload backup functionality not yet implemented.")


