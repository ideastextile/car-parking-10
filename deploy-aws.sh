#!/bin/bash

# Smart Parking System - AWS Deployment Script
# This script helps deploy the Smart Parking System to AWS EC2

echo "🚀 Smart Parking System - AWS Deployment Script"
echo "================================================"

# Check if running as root
if [ "$EUID" -eq 0 ]; then
    echo "❌ Please don't run this script as root"
    exit 1
fi

# Update system packages
echo "📦 Updating system packages..."
sudo apt update && sudo apt upgrade -y

# Install required system packages
echo "🔧 Installing system dependencies..."
sudo apt install -y python3.11 python3.11-pip python3.11-venv nginx supervisor git

# Create application directory
echo "📁 Setting up application directory..."
sudo mkdir -p /var/www/smart-parking
sudo chown $USER:$USER /var/www/smart-parking

# Copy application files
echo "📋 Copying application files..."
cp -r . /var/www/smart-parking/
cd /var/www/smart-parking

# Create virtual environment
echo "🐍 Setting up Python virtual environment..."
python3.11 -m venv venv
source venv/bin/activate

# Install Python dependencies
echo "📚 Installing Python dependencies..."
pip install --upgrade pip
pip install -r requirements-aws.txt

# Set environment variables
echo "🔐 Setting up environment variables..."
export TZ=Asia/Karachi
export DJANGO_SETTINGS_MODULE=smartpark.settings

# Run Django setup
echo "🗄️ Setting up Django application..."
python manage.py collectstatic --noinput
python manage.py migrate

# Create superuser (optional)
echo "👤 Creating superuser (optional)..."
read -p "Do you want to create a superuser? (y/n): " create_superuser
if [ "$create_superuser" = "y" ]; then
    python manage.py createsuperuser
fi

# Configure Gunicorn
echo "⚙️ Configuring Gunicorn..."
sudo tee /etc/supervisor/conf.d/smart-parking.conf > /dev/null <<EOF
[program:smart-parking]
command=/var/www/smart-parking/venv/bin/gunicorn --workers 3 --bind 0.0.0.0:8000 smartpark.wsgi:application
directory=/var/www/smart-parking
user=$USER
autostart=true
autorestart=true
redirect_stderr=true
stdout_logfile=/var/log/smart-parking.log
environment=TZ=Asia/Karachi,DJANGO_SETTINGS_MODULE=smartpark.settings
EOF

# Configure Nginx
echo "🌐 Configuring Nginx..."
sudo tee /etc/nginx/sites-available/smart-parking > /dev/null <<EOF
server {
    listen 80;
    server_name _;

    client_max_body_size 100M;

    location /static/ {
        alias /var/www/smart-parking/staticfiles/;
        expires 1y;
        add_header Cache-Control "public, immutable";
    }

    location /media/ {
        alias /var/www/smart-parking/media/;
        expires 1y;
        add_header Cache-Control "public, immutable";
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_connect_timeout 60s;
        proxy_send_timeout 60s;
        proxy_read_timeout 60s;
    }
}
EOF

# Enable Nginx site
echo "🔗 Enabling Nginx site..."
sudo ln -sf /etc/nginx/sites-available/smart-parking /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default

# Test Nginx configuration
echo "🧪 Testing Nginx configuration..."
sudo nginx -t

if [ $? -eq 0 ]; then
    echo "✅ Nginx configuration is valid"
else
    echo "❌ Nginx configuration has errors"
    exit 1
fi

# Start services
echo "🚀 Starting services..."
sudo systemctl restart nginx
sudo supervisorctl reread
sudo supervisorctl update
sudo supervisorctl start smart-parking

# Check service status
echo "📊 Checking service status..."
sudo supervisorctl status smart-parking
sudo systemctl status nginx --no-pager -l

# Get server IP
SERVER_IP=$(curl -s http://checkip.amazonaws.com/)

echo ""
echo "🎉 Deployment completed successfully!"
echo "================================================"
echo "📍 Your Smart Parking System is now running at:"
echo "   http://$SERVER_IP"
echo ""
echo "📋 Useful commands:"
echo "   - Check application logs: sudo tail -f /var/log/smart-parking.log"
echo "   - Restart application: sudo supervisorctl restart smart-parking"
echo "   - Restart Nginx: sudo systemctl restart nginx"
echo "   - Update application: cd /var/www/smart-parking && git pull && sudo supervisorctl restart smart-parking"
echo ""
echo "🔧 Next steps:"
echo "   1. Configure your domain name in AWS Route 53"
echo "   2. Set up SSL certificate with Let's Encrypt"
echo "   3. Configure backup strategy"
echo "   4. Set up monitoring and alerts"
echo ""
echo "✅ Happy parking! 🚗"

