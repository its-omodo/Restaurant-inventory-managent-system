# Restaurant Management System

Django-based multi-branch restaurant management system with Chicken and Pizza sections.

## Dashboard
- Current sales: transactions in the current business-day window, 08:00 through 04:00 the following day.
- Month-to-date sales and the sales graph: completed business days in the month, excluding the current business day.
- Monthly sales budget and cumulative actual-vs-budget line graph.
- Stock gauges: Critical, Healthy, and Above Stockhold.
- Staff currently present with section and assigned station.
- Successful application logins redirect to the dashboard.

## Operational workflows
- Receive Stock
- Issue Stock
- Adjust Stock
- Stock Transfer
- Submit physical counts with variances applied at the next 08:00 business-day opening
- Download Opening Stock, Stock at Hand, and printable Physical Count Sheet reports
- Record Sale
- Set Sales Budget
- Create Employee with National ID Number, including the Marketing position
- Clock staff in and out by branch, shift, section, and station without admin approval
- Create Purchase Request
- Approve / Reject Purchase Request
- Today's shift roster with clock-in/out times and hours worked
- Monthly Employee Hours report comparing scheduled hours with worked hours
- Audit Log

## User access

Create login accounts in Django administration under **Users**. Assign users to
**RGM** or **SS (Shift Supervisor)** and select one or more branches; their
dashboard data is limited to those branches. **Above Store** accounts can view
all branches. Only administrator accounts see the Audit Log and System
Administration links.

## Setup

```bash
cd restaurant_management_ui
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py makemigrations
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver 0.0.0.0:8000
```

Open `http://YOUR_VM_IP:8000/`.

Application login: `/login/`
Django administration: `/admin/`

## Account recovery

The login page provides a username and password recovery link. Users submit the email address saved on their account; the recovery email contains their username and a single-use link to choose a new password. For recovery to work, every account must have a valid email address saved in Django administration.

For Gmail or Google Workspace, the Render blueprint sets `EMAIL_HOST=smtp.gmail.com`, port `587`, and TLS. Set `EMAIL_HOST_USER` to the sending Gmail address and `EMAIL_HOST_PASSWORD` to a Google App Password (not the normal account password); App Passwords require 2-Step Verification and may be restricted by Workspace policy. The sender address defaults to `EMAIL_HOST_USER`; set `DEFAULT_FROM_EMAIL` only if you need a different sender. Set `BOOTSTRAP_ADMIN_EMAIL` to the initial administrator's recovery address. Never commit mail credentials.

## Deploy to Render

1. Push this repository to GitHub.
2. In Render, choose **New → Blueprint** and select this repository.
3. Configure `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `BOOTSTRAP_ADMIN_EMAIL`, and the bootstrap administrator credentials in Render. Render will read `render.yaml`, create the web service and PostgreSQL database, and run migrations during deployment.

The deployment uses environment variables for `SECRET_KEY` and the database connection. Do not commit the local SQLite database or secrets.

To create the first administrator, set `BOOTSTRAP_ADMIN_USERNAME` and `BOOTSTRAP_ADMIN_PASSWORD` in the Render service environment and trigger a deploy. Use a password of at least 14 characters. The build creates a superuser with global administrator access only if that username does not already exist; it never resets an existing account. After the deploy succeeds, remove both bootstrap variables from Render.

For other production hosts, configure PostgreSQL through `DATABASE_URL` or `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT`; set a secure `SECRET_KEY`, set `DEBUG=False`, and configure `ALLOWED_HOSTS`.
