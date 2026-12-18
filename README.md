# CaptureMoments – Complete Flask + AWS Photography Booking Project

This project provides the website frontend and a Flask backend. It supports:
- Client booking form with server-side validation
- Photographer/date/time conflict checking
- Local SQLite mode for easy development
- AWS DynamoDB storage mode
- Amazon SNS notification publishing
- Password-protected admin page to view and update booking status
- Responsive UI for desktop and mobile

> The default configuration uses SQLite so you can run and demonstrate the project locally first. Switch to DynamoDB and configure SNS when deploying to AWS.

## 1. Project structure

```text
CaptureMoments_Full_Flask_Project/
├── app.py
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
├── templates/
│   ├── index.html
│   ├── photographers.html
│   ├── booking.html
│   ├── admin.html
│   ├── admin_login.html
│   └── error.html
└── static/
    ├── css/style.css
    └── js/main.js
```

## 2. Run locally first (recommended)

Install Python 3.10+.

Open a terminal in this project folder:

### Windows
```bash
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

### macOS / Linux
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`:
- Change `FLASK_SECRET_KEY` to a long random value.
- Change `ADMIN_PASSWORD` to a strong password.
- Keep `STORAGE_BACKEND=sqlite` for your first run.

Start the application:
```bash
python app.py
```
Open `http://127.0.0.1:5000`.

Test flow:
1. Open **Photographers** and browse the sample photographer profiles.
2. Open **Book a Session**, fill in all required details and submit.
3. Open **Admin** in the top navigation.
4. Sign in using the `ADMIN_PASSWORD` value from `.env`.
5. View the booking and use Confirm or Cancel.

The local database file `capturemoments.db` is created automatically.

## 3. Create AWS resources

Choose the same AWS Region for EC2, DynamoDB and SNS. This guide uses `ap-south-1` (Mumbai); you may choose another region and use it consistently.

### A. Create DynamoDB table
AWS Console → DynamoDB → Tables → Create table:
- Table name: `CaptureMomentsBookings`
- Partition key: `booking_id`
- Key type: String
- Sort key: none
- Leave other settings at defaults for a student demo.

The Flask application writes each booking as an item. The app currently uses a DynamoDB Scan for conflict checking and admin listing, which is simple for a small project demonstration. For production-scale traffic, add a suitable Global Secondary Index and use conditional writes/slot-locking to prevent simultaneous double bookings.

### B. Create SNS topic and email subscription
AWS Console → Amazon SNS → Topics → Create topic:
- Type: Standard
- Name: `CaptureMomentsBookingNotifications`

Open the topic → Create subscription:
- Protocol: Email
- Endpoint: your email address
- Create subscription.
Open your inbox and click **Confirm subscription**. Until confirmed, SNS will not deliver email notifications.

Copy the SNS Topic ARN. It looks like:
`arn:aws:sns:ap-south-1:123456789012:CaptureMomentsBookingNotifications`

### C. Create an IAM role for EC2 (recommended)
IAM → Roles → Create role → AWS service → EC2.
Attach a least-privilege policy allowing only:
- `dynamodb:PutItem`
- `dynamodb:Scan`
- `dynamodb:UpdateItem`
on the `CaptureMomentsBookings` table ARN, and
- `sns:Publish`
on the SNS topic ARN.

Attach the role to your EC2 instance. Do not put AWS access keys directly in Python files or commit them to GitHub. The EC2 instance role lets boto3 obtain temporary credentials automatically.

Example policy template (replace account ID and region):
```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["dynamodb:PutItem", "dynamodb:Scan", "dynamodb:UpdateItem"],
      "Resource": "arn:aws:dynamodb:ap-south-1:ACCOUNT_ID:table/CaptureMomentsBookings"
    },
    {
      "Effect": "Allow",
      "Action": ["sns:Publish"],
      "Resource": "arn:aws:sns:ap-south-1:ACCOUNT_ID:CaptureMomentsBookingNotifications"
    }
  ]
}
```

## 4. Connect Flask to AWS

On your EC2 instance (or local machine with AWS credentials configured), edit `.env`:

```env
STORAGE_BACKEND=dynamodb
AWS_REGION=ap-south-1
DYNAMODB_TABLE=CaptureMomentsBookings
SNS_TOPIC_ARN=arn:aws:sns:ap-south-1:ACCOUNT_ID:CaptureMomentsBookingNotifications
FLASK_SECRET_KEY=your-long-random-secret
ADMIN_PASSWORD=your-strong-admin-password
FLASK_DEBUG=false
```

The EC2 role must be attached and have the permissions listed above. Restart the Flask process after editing `.env`.

## 5. Deploy on Amazon EC2 (Ubuntu example)

1. Launch an Ubuntu EC2 instance.
2. In its Security Group, allow inbound:
   - SSH (22) only from your own IP.
   - HTTP (80) from the internet.
   - Do not expose Flask port 5000 publicly in production.
3. Connect using SSH.
4. Install Python and Nginx:
```bash
sudo apt update
sudo apt install -y python3-venv python3-pip nginx
```
5. Copy the project folder to EC2 (for example using `scp` or Git).
6. In the project directory:
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
nano .env
```
Set AWS mode and secure passwords as shown in section 4.
7. Test with Gunicorn:
```bash
.venv/bin/gunicorn --bind 127.0.0.1:8000 app:app
```
8. Configure Nginx as a reverse proxy:
```bash
sudo nano /etc/nginx/sites-available/capturemoments
```
Paste:
```nginx
server {
    listen 80;
    server_name YOUR_EC2_PUBLIC_DNS_OR_DOMAIN;

    location /static/ {
        alias /home/ubuntu/CaptureMoments_Full_Flask_Project/static/;
        expires 7d;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
```
Adjust the `alias` path to your actual project location. Enable the site:
```bash
sudo ln -s /etc/nginx/sites-available/capturemoments /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl restart nginx
```
For a persistent production deployment, create a systemd service for Gunicorn and configure HTTPS with a domain and TLS certificate.

## 6. How the booking process works

```text
Client opens booking form
        |
        v
Flask validates required fields and date
        |
        v
Check photographer/date/time availability
        |
        v
Save booking in SQLite or DynamoDB
        |
        v
Publish booking message to SNS topic
        |
        v
SNS emails confirmed subscribers
        |
        v
Admin signs in and confirms/cancels booking
```

## 7. Important project notes

- Sample photographer profiles and prices are demonstration content; update them to your actual project data.
- SNS sends a notification to subscribed email addresses after a successful save. Confirm the email subscription first.
- The admin login is a basic student-project gate, not a complete production identity system. For real deployment, use proper authentication, HTTPS, CSRF protection, rate limiting and secure session settings.
- The availability check is appropriate for a small demo but can race if two customers submit the same slot simultaneously. A production system should use a database design with atomic slot reservation.
- Do not commit `.env`, AWS credentials or real customer information.
